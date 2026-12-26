import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.main import app
from app.models import Base, Membership, User

TEST_JWT_SECRET = "test-super-secret-jwt-key-32bytes"


def make_token(user_id: str, email: str) -> str:
    return jwt.encode(
        {"sub": user_id, "email": email, "aud": "authenticated"},
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    testing_session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        db = testing_session_local()
        try:
            yield db
        finally:
            db.close()

    def override_get_settings():
        return Settings(supabase_jwt_secret=TEST_JWT_SECRET, supabase_jwt_audience="authenticated")

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = override_get_settings

    with TestClient(app) as test_client:
        yield test_client, testing_session_local

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_unauthenticated_requests_rejected(client):
    test_client, _ = client
    assert test_client.get("/api/v1/workspaces").status_code == 401
    assert test_client.post("/api/v1/workspaces", json={"name": "Acme"}).status_code == 401


def test_cross_tenant_isolation_and_role_enforcement(client):
    test_client, session_factory = client
    token_a = make_token("user-a", "a@merchant.com")
    token_b = make_token("user-b", "b@merchant.com")
    token_viewer = make_token("user-viewer", "viewer@merchant.com")

    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}
    headers_viewer = {"Authorization": f"Bearer {token_viewer}"}

    # User A creates workspace
    ws_resp = test_client.post("/api/v1/workspaces", json={"name": "Store A Co"}, headers=headers_a)
    assert ws_resp.status_code == 201
    ws_id = ws_resp.json()["id"]
    assert ws_resp.json()["role"] == "owner"

    # User A creates store
    store_resp = test_client.post(
        "/api/v1/stores",
        json={
            "workspace_id": ws_id,
            "name": "Main Store",
            "currency": "inr",
            "timezone": "Asia/Kolkata",
        },
        headers=headers_a,
    )
    assert store_resp.status_code == 201
    store_id = store_resp.json()["id"]
    assert store_resp.json()["currency"] == "INR"

    # User B cannot see User A's workspace or store (404 avoids existence leakage)
    assert test_client.get("/api/v1/workspaces", headers=headers_b).json() == []
    assert test_client.get(f"/api/v1/stores/{store_id}", headers=headers_b).status_code == 404
    assert (
        test_client.post(
            "/api/v1/stores",
            json={
                "workspace_id": ws_id,
                "name": "Hijack Store",
                "currency": "INR",
                "timezone": "Asia/Kolkata",
            },
            headers=headers_b,
        ).status_code
        == 404
    )

    # Add a viewer to User A's workspace
    with session_factory() as db:
        db.add(User(id="user-viewer", display_name="viewer@merchant.com"))
        db.flush()
        import uuid

        db.add(Membership(workspace_id=uuid.UUID(ws_id), user_id="user-viewer", role="viewer"))
        db.commit()

    # Viewer can read the store, but cannot create a store (403 forbidden)
    assert test_client.get(f"/api/v1/stores/{store_id}", headers=headers_viewer).status_code == 200
    assert (
        test_client.post(
            "/api/v1/stores",
            json={
                "workspace_id": ws_id,
                "name": "Viewer Store",
                "currency": "INR",
                "timezone": "Asia/Kolkata",
            },
            headers=headers_viewer,
        ).status_code
        == 403
    )


def test_store_validation_rejects_bad_currency_or_timezone(client):
    test_client, _ = client
    headers_a = {"Authorization": f"Bearer {make_token('user-a', 'a@merchant.com')}"}
    ws_id = test_client.post("/api/v1/workspaces", json={"name": "Store A"}, headers=headers_a).json()["id"]

    bad_tz = test_client.post(
        "/api/v1/stores",
        json={"workspace_id": ws_id, "name": "S1", "currency": "INR", "timezone": "Mars/Olympus"},
        headers=headers_a,
    )
    assert bad_tz.status_code == 422

    bad_curr = test_client.post(
        "/api/v1/stores",
        json={"workspace_id": ws_id, "name": "S2", "currency": "12A", "timezone": "UTC"},
        headers=headers_a,
    )
    assert bad_curr.status_code == 422
