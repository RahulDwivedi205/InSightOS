"""Runs before each release (Render's preDeployCommand, or by hand): apply migrations, then check
that the role the app connects as cannot bypass row-level security.

    python -m app.predeploy

With DATABASE_ADMIN_URL set (the database owner, e.g. Neon's default role) it migrates as that
owner and, if the role in DATABASE_URL does not exist yet, creates it with the password from
DATABASE_URL and no BYPASSRLS, then grants it table access. The app then connects with
DATABASE_URL. This is how Vercel deployments, which have no pre-deploy hook, set up and update
the database from a developer's machine.

Tenant tables use FORCE ROW LEVEL SECURITY, so even the tables' owner is bound by the policies,
unless it is a superuser or has BYPASSRLS. Managed Postgres (Render, most hosts) gives neither, so
the owner connection the host provides is safe to use. Where the app connects as a superuser, this
check fails the deploy instead of silently running without tenant isolation.
"""

from __future__ import annotations

import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import get_settings

ROOT = Path(__file__).resolve().parents[1]


def migrate(url: str | None = None) -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    if url:
        cfg.attributes["database_url"] = url
    command.upgrade(cfg, "head")


def ensure_app_role(admin_url: str, app_url: str) -> str:
    """Create the app's login role if missing (no superuser, no BYPASSRLS) and grant it what
    the app needs on the current and future tables. Returns what was done."""
    import psycopg
    from psycopg import sql

    app = make_url(app_url)
    if not app.username or not app.password:
        raise SystemExit("predeploy: DATABASE_URL must include the app role's user name and password.")
    conninfo = make_url(admin_url).set(drivername="postgresql").render_as_string(hide_password=False)
    role = sql.Identifier(app.username)
    with psycopg.connect(conninfo, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (app.username,)).fetchone()
        if not exists:
            conn.execute(sql.SQL(
                "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
            ).format(role, sql.Literal(app.password)))
        for statement in (
            "GRANT USAGE ON SCHEMA public TO {}",
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}",
            "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {}",
        ):
            conn.execute(sql.SQL(statement).format(role))
    return f"created role {app.username!r}" if not exists else f"role {app.username!r} exists; grants refreshed"


def role_bypasses_rls(url: str) -> tuple[str, bool]:
    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            name, bypass = conn.execute(
                text(
                    "SELECT current_user, rolsuper OR rolbypassrls "
                    "FROM pg_roles WHERE rolname = current_user"
                )
            ).one()
    finally:
        engine.dispose()
    return name, bool(bypass)


def main() -> int:
    settings = get_settings()
    admin = settings.database_admin_url
    separate_admin = bool(admin) and make_url(admin) != make_url(settings.database_url)
    migrate(admin or None)
    print("predeploy: migrations applied" + (" as the admin role" if separate_admin else ""), flush=True)
    if separate_admin and settings.database_url.startswith("postgresql"):
        print(f"predeploy: {ensure_app_role(admin, settings.database_url)}", flush=True)
    if not settings.database_url.startswith("postgresql"):
        return 0
    role, bypass = role_bypasses_rls(settings.database_url)
    if not bypass:
        print(f"predeploy: role {role!r} is bound by row-level security", flush=True)
        return 0
    message = (
        f"predeploy: role {role!r} is a superuser or has BYPASSRLS, so row-level security does "
        "not isolate tenants. Connect the app as a role without them "
        "(see infra/docker/init-app-role.sql)."
    )
    print(message, file=sys.stderr, flush=True)
    return 1 if settings.api_env == "production" else 0


if __name__ == "__main__":
    sys.exit(main())
