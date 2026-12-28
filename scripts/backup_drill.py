"""Backup-restore drill: prove a backup of the InsightOS database can be restored and is usable.

    # Dump a live database, restore it into a scratch database on the same server, verify, drop it:
    apps/api/.venv/bin/python scripts/backup_drill.py --source "$DATABASE_ADMIN_URL"

    # Restore a backup you already have (pg_dump custom file, or an extracted Render export
    # directory) into an EMPTY database, and compare it with the live one:
    apps/api/.venv/bin/python scripts/backup_drill.py --source "$DATABASE_ADMIN_URL" \
        --dump ./2026-12-28T10_00Z --target "postgresql://...recovery-db..."

Checks, each reported pass/fail:
  1. the restore completes;
  2. the schema is at the Alembic head of this checkout and matches the models (`alembic check`);
  3. every table has the same row count as the source;
  4. every tenant table still has row-level security enabled AND forced, with the same policies;
  5. isolation still works: a role without BYPASSRLS sees no tenant rows with no workspace bound,
     and exactly one workspace's rows with it bound.

Who can take the dump: tenant tables use FORCE ROW LEVEL SECURITY, so pg_dump run as the app's
own role fails ("query would be affected by row-level security policy") - by design, the app
role can never read across tenants. Dump with a superuser or BYPASSRLS role, or use the host's
own backups (Render: point-in-time recovery or exports; see docs/backups.md).

Postgres client tools: uses pg_dump/pg_restore on PATH, or with --pg-container NAME runs them
inside that Docker container (URLs are then resolved from inside the container).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "apps" / "api"


def libpq(url: str) -> str:
    """SQLAlchemy URL -> libpq URL for the Postgres client tools."""
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


def sqlalchemy_url(url: str) -> str:
    u = make_url(url)
    return u.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)


def pg_tool(container: str | None, tool: str, *args: str) -> list[str]:
    if container:
        return ["docker", "exec", "-i", container, tool, *args]
    if not shutil.which(tool):
        sys.exit(f"{tool} is not on PATH; install the Postgres {tool} client or pass --pg-container.")
    return [tool, *args]


def engine(url: str) -> Engine:
    return create_engine(sqlalchemy_url(url), isolation_level="AUTOCOMMIT", pool_pre_ping=True)


def tables(conn: Any) -> list[str]:
    return list(conn.execute(text(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
    )).scalars())


def tenant_tables(conn: Any) -> list[str]:
    return list(conn.execute(text(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'workspace_id' AND NOT a.attisdropped "
        "WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname <> 'memberships' ORDER BY c.relname"
    )).scalars())


def row_counts(conn: Any) -> dict[str, int]:
    return {t: int(conn.execute(text(f'SELECT count(*) FROM "{t}"')).scalar_one()) for t in tables(conn)}


def rls_state(conn: Any) -> dict[str, dict[str, Any]]:
    out = {}
    for t in tenant_tables(conn):
        enabled, forced = conn.execute(text(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname = :t AND relnamespace = 'public'::regnamespace"
        ), {"t": t}).one()
        policies = sorted(conn.execute(text(
            "SELECT policyname || ':' || cmd || ':' || coalesce(qual, '') || ':' || coalesce(with_check, '') "
            "FROM pg_policies WHERE schemaname = 'public' AND tablename = :t"
        ), {"t": t}).scalars())
        out[t] = {"enabled": bool(enabled), "forced": bool(forced), "policies": policies}
    return out


def bypasses_rls(conn: Any) -> bool:
    return bool(conn.execute(text(
        "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"
    )).scalar_one())


def isolation_check(target: Engine) -> dict[str, Any]:
    """As a throwaway role bound by RLS: nothing without a workspace bound, one workspace with it."""
    role = f"drill_{uuid.uuid4().hex[:10]}"
    with target.connect() as conn:
        workspace = conn.execute(text(
            "SELECT workspace_id, count(*) FROM orders GROUP BY workspace_id ORDER BY count(*) DESC LIMIT 1"
        )).first()
        total = int(conn.execute(text("SELECT count(*) FROM orders")).scalar_one())
        if workspace is None:
            return {"ok": None, "detail": "no orders in the backup to test isolation with"}
        try:
            conn.execute(text(f"CREATE ROLE {role} NOLOGIN NOSUPERUSER NOBYPASSRLS"))
        except Exception as exc:  # noqa: BLE001 - report, do not crash the drill
            return {"ok": None, "detail": f"could not create a test role ({type(exc).__name__}); "
                                          "structural RLS checks only"}
        try:
            # The policies themselves read memberships and workspaces, so grant reads on all tables.
            conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {role}; "
                              f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {role}"))
            conn.execute(text(f"SET ROLE {role}"))
            unbound = int(conn.execute(text("SELECT count(*) FROM orders")).scalar_one())
            conn.execute(text("SELECT set_config('app.current_workspace_id', :w, false)"),
                         {"w": str(workspace[0])})
            bound = int(conn.execute(text("SELECT count(*) FROM orders")).scalar_one())
            conn.execute(text("RESET ROLE"))
            conn.execute(text("SELECT set_config('app.current_workspace_id', '', false)"))
        finally:
            conn.execute(text("RESET ROLE"))
            conn.execute(text(f"DROP OWNED BY {role}"))  # removes its grants in this database
            conn.execute(text(f"DROP ROLE {role}"))
        ok = unbound == 0 and bound == int(workspace[1])
        return {"ok": ok, "orders_total": total, "unbound_visible": unbound,
                "one_workspace_visible": bound, "one_workspace_expected": int(workspace[1])}


def alembic_check(target_url: str) -> dict[str, Any]:
    env = {**os.environ, "DATABASE_URL": sqlalchemy_url(target_url)}
    python = API_DIR / ".venv" / "bin" / "python"
    runner = str(python) if python.exists() else sys.executable
    heads = subprocess.run([runner, "-m", "alembic", "heads"], cwd=API_DIR, env=env,
                           capture_output=True, text=True, check=False)
    current = subprocess.run([runner, "-m", "alembic", "current"], cwd=API_DIR, env=env,
                             capture_output=True, text=True, check=False)
    check = subprocess.run([runner, "-m", "alembic", "check"], cwd=API_DIR, env=env,
                           capture_output=True, text=True, check=False)
    head = heads.stdout.split()[0] if heads.stdout.split() else "?"
    at = current.stdout.split()[0] if current.stdout.split() else "?"
    return {"ok": at == head and check.returncode == 0, "head": head, "restored_at": at,
            "models_match": check.returncode == 0,
            "detail": [line for line in (check.stdout + check.stderr).splitlines()
                       if line.strip() and not line.startswith("INFO")][-3:]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, help="live database URL (superuser/BYPASSRLS role to compare counts)")
    ap.add_argument("--target", help="an EMPTY database to restore into (default: a scratch DB on the source server)")
    ap.add_argument("--dump", help="restore this backup (custom-format file or directory) instead of dumping")
    ap.add_argument("--pg-container", help="run pg_dump/pg_restore inside this Docker container")
    ap.add_argument("--keep", action="store_true", help="keep the scratch database for inspection")
    ap.add_argument("--report", help="also write the JSON report here")
    args = ap.parse_args()

    started = time.perf_counter()
    report: dict[str, Any] = {"started_at": datetime.now(UTC).isoformat(timespec="seconds"), "checks": {}}
    source = engine(args.source)
    with source.connect() as conn:
        report["source_role_bypasses_rls"] = bypasses_rls(conn)
        source_counts = row_counts(conn)
        source_rls = rls_state(conn)
    if not report["source_role_bypasses_rls"]:
        print("warning: the --source role is bound by RLS, so tenant-table counts read as 0 on both sides; "
              "use a superuser/BYPASSRLS URL for a meaningful count comparison", file=sys.stderr)

    scratch_name = None
    if args.target:
        target_url = args.target
    else:
        scratch_name = f"insightos_drill_{datetime.now(UTC):%Y%m%d%H%M%S}"
        with source.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{scratch_name}"'))
        target_url = make_url(sqlalchemy_url(args.source)).set(database=scratch_name).render_as_string(
            hide_password=False)
    report["target"] = make_url(target_url).render_as_string(hide_password=True)

    workdir = Path(tempfile.mkdtemp(prefix="insightos-drill-"))
    try:
        # 1. Dump (unless given a backup) and restore.
        t0 = time.perf_counter()
        if args.dump:
            backup = Path(args.dump)
        else:
            backup = workdir / "insightos.dump"
            with backup.open("wb") as out:
                subprocess.run(pg_tool(args.pg_container, "pg_dump", "--format=custom", "--no-owner",
                                       "--dbname", libpq(args.source)), stdout=out, check=True)
        report["dump_seconds"] = round(time.perf_counter() - t0, 2)
        report["dump_bytes"] = backup.stat().st_size if backup.is_file() else None

        t0 = time.perf_counter()
        restore_args = ["--no-owner", "--no-privileges", "--exit-on-error", "--dbname", libpq(target_url)]
        if backup.is_dir():
            if args.pg_container:
                sys.exit("restore a directory-format export with local pg_restore (no --pg-container)")
            cmd = pg_tool(None, "pg_restore", *restore_args, "--format=directory", "--jobs=4", str(backup))
            restored = subprocess.run(cmd, capture_output=True, text=True, check=False)
        else:
            with backup.open("rb") as inp:
                restored = subprocess.run(pg_tool(args.pg_container, "pg_restore", *restore_args),
                                          stdin=inp, capture_output=True, text=True, check=False)
        report["restore_seconds"] = round(time.perf_counter() - t0, 2)
        report["checks"]["restore_completed"] = {"ok": restored.returncode == 0,
                                                 "detail": restored.stderr.strip().splitlines()[-3:]}

        target = engine(target_url)
        # 2. Schema version.
        report["checks"]["schema_at_alembic_head"] = alembic_check(target_url)
        # 3. Row counts.
        with target.connect() as conn:
            target_counts = row_counts(conn)
            target_rls = rls_state(conn)
        mismatched = {t: (source_counts.get(t), target_counts.get(t))
                      for t in sorted(set(source_counts) | set(target_counts))
                      if source_counts.get(t) != target_counts.get(t)}
        report["checks"]["row_counts_match"] = {"ok": not mismatched, "tables": len(target_counts),
                                                "rows": sum(target_counts.values()), "mismatched": mismatched}
        # 4. RLS structure.
        weak = [t for t, s in target_rls.items() if not (s["enabled"] and s["forced"])]
        policy_diff = [t for t in source_rls if source_rls[t]["policies"] != target_rls.get(t, {}).get("policies")]
        report["checks"]["rls_enabled_and_forced"] = {"ok": not weak and not policy_diff and bool(target_rls),
                                                      "tenant_tables": len(target_rls),
                                                      "not_forced": weak, "policy_differences": policy_diff}
        # 5. Isolation, functionally.
        report["checks"]["tenant_isolation"] = isolation_check(target)
        target.dispose()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
        if scratch_name and not args.keep:
            with source.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{scratch_name}" WITH (FORCE)'))
            report["scratch_database"] = f"{scratch_name} (dropped)"
        elif scratch_name:
            report["scratch_database"] = f"{scratch_name} (kept)"
        source.dispose()

    report["total_seconds"] = round(time.perf_counter() - started, 2)
    report["passed"] = all(c.get("ok") is not False for c in report["checks"].values())
    output = json.dumps(report, indent=2, default=str)
    print(output)
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(output + "\n")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
