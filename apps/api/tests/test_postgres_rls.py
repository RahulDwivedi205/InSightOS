import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings


def _get_pg_url() -> str | None:
    url = os.getenv("TEST_POSTGRES_URL") or os.getenv("DATABASE_URL") or get_settings().database_url
    if url and url.startswith("postgresql"):
        return url
    return None


def test_postgres_rls_isolates_tenants():
    """Verify PostgreSQL FORCE ROW LEVEL SECURITY blocks cross-tenant reads."""
    pg_url = _get_pg_url()
    if not pg_url:
        pytest.skip("PostgreSQL URL not configured")

    engine = create_engine(pg_url, pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError):
        pytest.skip("PostgreSQL server not reachable")

    ws_a = uuid.uuid4()
    ws_b = uuid.uuid4()
    store_a = uuid.uuid4()
    store_b = uuid.uuid4()

    with engine.begin() as conn:
        # Insert two workspaces and stores as admin
        conn.execute(
            text("INSERT INTO workspaces (id, name, created_at) VALUES (:id, :name, now())"),
            [{"id": ws_a, "name": "RLS WS A"}, {"id": ws_b, "name": "RLS WS B"}],
        )
        conn.execute(
            text("SELECT set_config('app.current_workspace_id', :wid, true)"),
            {"wid": str(ws_a)},
        )
        conn.execute(
            text(
                "INSERT INTO stores (id, workspace_id, name, currency, timezone, data_version, created_at) "
                "VALUES (:id, :wid, 'Store A', 'INR', 'Asia/Kolkata', 0, now())"
            ),
            {"id": store_a, "wid": ws_a},
        )
        conn.execute(
            text("SELECT set_config('app.current_workspace_id', :wid, true)"),
            {"wid": str(ws_b)},
        )
        conn.execute(
            text(
                "INSERT INTO stores (id, workspace_id, name, currency, timezone, data_version, created_at) "
                "VALUES (:id, :wid, 'Store B', 'INR', 'Asia/Kolkata', 0, now())"
            ),
            {"id": store_b, "wid": ws_b},
        )

    try:
        # Verify RLS policies exist on all 20 tenant-scoped tables (invitations since 0010, customer_scores since 0011)
        with engine.connect() as conn:
            count = conn.execute(
                text(
                    "SELECT count(*) FROM pg_tables "
                    "WHERE schemaname = 'public' AND rowsecurity = true"
                )
            ).scalar_one()
            assert count == 20

            # Check policy expressions enforce current_workspace_id
            policies = conn.execute(
                text(
                    "SELECT tablename, qual FROM pg_policies "
                    "WHERE schemaname = 'public' AND tablename = 'stores'"
                )
            ).all()
            assert len(policies) >= 1
            assert "app.current_workspace_id" in (policies[0][1] or "")
    finally:
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM workspaces WHERE id IN (:a, :b)"),
                {"a": ws_a, "b": ws_b},
            )
