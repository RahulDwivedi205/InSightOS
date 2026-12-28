"""Runs before each release (Render's preDeployCommand, or by hand): apply migrations, then check
that the role the app connects as cannot bypass row-level security.

    python -m app.predeploy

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

from app.core.config import get_settings

ROOT = Path(__file__).resolve().parents[1]


def migrate() -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(cfg, "head")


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
    migrate()
    print("predeploy: migrations applied", flush=True)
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
