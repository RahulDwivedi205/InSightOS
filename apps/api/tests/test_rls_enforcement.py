"""Row-level security enforced by PostgreSQL itself, exercised as the least-privilege app role.

These bypass the API entirely: they prove isolation holds even for SQL that application code
never checked. Postgres mode only (see conftest)."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from app.db.session import bind_user_context, set_tenant_context
from app.models import Store
from tests.conftest import POSTGRES_MODE

pytestmark = pytest.mark.skipif(not POSTGRES_MODE, reason="needs TEST_DATABASE_URL/ADMIN_URL")


@pytest.fixture()
def tenants(db_engines):
    app_engine, admin = db_engines
    ws_a, ws_b = uuid.uuid4(), uuid.uuid4()
    store_a, store_b = uuid.uuid4(), uuid.uuid4()
    with admin.begin() as conn:
        conn.execute(text("INSERT INTO users (id, created_at) VALUES ('user-a', now()), ('user-b', now())"))
        conn.execute(
            text("INSERT INTO workspaces (id, name, created_at) VALUES (:a, 'A', now()), (:b, 'B', now())"),
            {"a": ws_a, "b": ws_b},
        )
        conn.execute(
            text(
                "INSERT INTO memberships (workspace_id, user_id, role, created_at) "
                "VALUES (:a, 'user-a', 'owner', now()), (:b, 'user-b', 'owner', now())"
            ),
            {"a": ws_a, "b": ws_b},
        )
        conn.execute(
            text(
                "INSERT INTO stores (id, workspace_id, name, currency, timezone, data_version, created_at) "
                "VALUES (:sa, :a, 'Store A', 'INR', 'UTC', 0, now()), (:sb, :b, 'Store B', 'INR', 'UTC', 0, now())"
            ),
            {"sa": store_a, "a": ws_a, "sb": store_b, "b": ws_b},
        )
    return app_engine, admin, ws_a, ws_b, store_a, store_b


def _visible_store_ids(conn, user_id: str = "", workspace_id: str = "") -> set:
    conn.execute(
        text(
            "SELECT set_config('app.current_user_id', :u, true), "
            "set_config('app.current_workspace_id', :w, true)"
        ),
        {"u": user_id, "w": workspace_id},
    )
    return {r[0] for r in conn.execute(text("SELECT id FROM stores"))}


def test_no_context_sees_nothing(tenants):
    app_engine, *_ = tenants
    with app_engine.begin() as conn:
        assert _visible_store_ids(conn) == set()


def test_user_sees_only_own_workspace(tenants):
    app_engine, _, _, _, store_a, store_b = tenants
    with app_engine.begin() as conn:
        assert _visible_store_ids(conn, user_id="user-a") == {store_a}
    with app_engine.begin() as conn:
        assert _visible_store_ids(conn, user_id="user-b") == {store_b}
    with app_engine.begin() as conn:
        assert _visible_store_ids(conn, user_id="user-unknown") == set()


def test_worker_workspace_context_sees_only_that_workspace(tenants):
    app_engine, _, ws_a, _, store_a, _ = tenants
    with app_engine.begin() as conn:
        assert _visible_store_ids(conn, workspace_id=str(ws_a)) == {store_a}


def test_cannot_write_into_another_workspace(tenants):
    app_engine, _, _, ws_b, _, store_b = tenants
    with pytest.raises(DBAPIError, match="row-level security"), app_engine.begin() as conn:
        _visible_store_ids(conn, user_id="user-a")
        conn.execute(
            text(
                "INSERT INTO products (id, workspace_id, store_id, sku, name, category, active) "
                "VALUES (:id, :w, :s, 'X', 'X', 'Unknown', true)"
            ),
            {"id": uuid.uuid4(), "w": ws_b, "s": store_b},
        )
    # Updates and deletes against another tenant's rows silently match nothing.
    with app_engine.begin() as conn:
        _visible_store_ids(conn, user_id="user-a")
        assert conn.execute(text("UPDATE stores SET name = 'pwned' WHERE id = :s"), {"s": store_b}).rowcount == 0
        assert conn.execute(text("DELETE FROM stores WHERE id = :s"), {"s": store_b}).rowcount == 0


def test_deleted_workspace_hidden_from_members(tenants):
    app_engine, admin, ws_a, *_ = tenants
    with admin.begin() as conn:
        conn.execute(text("UPDATE workspaces SET deleted_at = now() WHERE id = :a"), {"a": ws_a})
    with app_engine.begin() as conn:
        assert _visible_store_ids(conn, user_id="user-a") == set()


def test_session_context_survives_commit(tenants):
    """The bug this guards: SET LOCAL context vanished after the first commit in a request."""
    app_engine, _, ws_a, _, store_a, _ = tenants
    sessions = sessionmaker(bind=app_engine)
    with sessions() as db:
        bind_user_context(db, "user-a")
        assert db.get(Store, store_a) is not None
        db.commit()
        db.expire_all()
        assert db.get(Store, store_a) is not None  # new transaction, context reapplied
    with sessions() as db:
        set_tenant_context(db, ws_a)
        db.commit()
        assert db.get(Store, store_a) is not None
