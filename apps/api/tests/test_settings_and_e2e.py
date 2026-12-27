import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.main import app
from app.models import Base

TEST_JWT_SECRET = "test-super-secret-jwt-key-32bytes"


def make_token(user_id: str, email: str) -> str:
    return jwt.encode(
        {"sub": user_id, "email": email, "aud": "authenticated"},
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


@pytest.fixture()
def client(tmp_path):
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
        return Settings(
            supabase_jwt_secret=TEST_JWT_SECRET,
            supabase_jwt_audience="authenticated",
            storage_local_root=str(tmp_path / "quarantine"),
        )

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = override_get_settings

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_end_to_end_journey_and_audited_deletion(client):
    headers = {"Authorization": f"Bearer {make_token('owner-1', 'owner@example.com')}"}

    # 1. Workspace & Store
    ws_id = client.post("/api/v1/workspaces", json={"name": "E2E Workspace"}, headers=headers).json()["id"]
    store_id = client.post(
        "/api/v1/stores",
        json={"workspace_id": ws_id, "name": "E2E Store", "currency": "INR", "timezone": "Asia/Kolkata"},
        headers=headers,
    ).json()["id"]

    # 2. Demo Import
    imp_resp = client.post(f"/api/v1/stores/{store_id}/demo-import", headers=headers)
    assert imp_resp.status_code == 201
    import_id = imp_resp.json()["id"]

    # 3. Dashboard KPIs
    kpi = client.get(f"/api/v1/stores/{store_id}/kpis?start=2026-12-01&end=2026-12-03", headers=headers)
    assert kpi.status_code == 200
    assert kpi.json()["metrics"]["net_sales_minor"] == 299000

    # 4. Forecast
    fc = client.post(
        f"/api/v1/stores/{store_id}/forecast-runs",
        json={"horizon_days": 7, "scope_type": "store", "scope_key": "all"},
        headers=headers,
    )
    assert fc.status_code == 201

    # 5. Analyst
    sess_id = client.post(
        f"/api/v1/stores/{store_id}/chat/sessions",
        json={"title": "E2E Chat"},
        headers=headers,
    ).json()["id"]
    ans = client.post(
        f"/api/v1/chat/sessions/{sess_id}/messages",
        json={"question": "What were net sales?"},
        headers=headers,
    )
    assert ans.status_code == 200
    assert "2,990.00" in ans.json()["answer"]

    # 6. Export
    exp = client.get(f"/api/v1/stores/{store_id}/exports?start=2026-12-01&end=2026-12-03", headers=headers)
    assert exp.status_code == 200

    # 7. Update store timezone
    patch_st = client.patch(
        f"/api/v1/stores/{store_id}",
        json={"timezone": "UTC"},
        headers=headers,
    )
    assert patch_st.status_code == 200
    assert patch_st.json()["timezone"] == "UTC"

    # 8. Delete import
    del_imp = client.delete(f"/api/v1/imports/{import_id}", headers=headers)
    assert del_imp.status_code == 200
    assert del_imp.json()["status"] == "deleted"

    # 9. Delete workspace -> store becomes inaccessible (404)
    del_ws = client.delete(f"/api/v1/workspaces/{ws_id}", headers=headers)
    assert del_ws.status_code == 200
    assert client.get(f"/api/v1/stores/{store_id}", headers=headers).status_code == 404
