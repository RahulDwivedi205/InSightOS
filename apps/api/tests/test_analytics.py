import json
from pathlib import Path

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
FIXTURE_DIR = Path(__file__).resolve().parents[3] / "data" / "fixtures" / "mini_store"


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


def test_kpis_timeseries_rank_and_export(client):
    headers_a = {"Authorization": f"Bearer {make_token('user-a', 'a@example.com')}"}
    headers_b = {"Authorization": f"Bearer {make_token('user-b', 'b@example.com')}"}

    ws_id = client.post("/api/v1/workspaces", json={"name": "WS A"}, headers=headers_a).json()["id"]
    store_id = client.post(
        "/api/v1/stores",
        json={"workspace_id": ws_id, "name": "=SUM(1,1)", "currency": "INR", "timezone": "Asia/Kolkata"},
        headers=headers_a,
    ).json()["id"]

    demo = client.post(f"/api/v1/stores/{store_id}/demo-import", headers=headers_a)
    assert demo.status_code == 201

    expected = json.loads((FIXTURE_DIR / "expected_metrics.json").read_text())

    # 1. KPIs match expected_metrics.json
    kpi_resp = client.get(
        f"/api/v1/stores/{store_id}/kpis?start=2026-12-01&end=2026-12-03",
        headers=headers_a,
    )
    assert kpi_resp.status_code == 200
    kpi_body = kpi_resp.json()
    assert kpi_body["data_version"] == 1
    assert kpi_body["currency"] == "INR"
    assert kpi_body["refunds_available"] is True
    assert kpi_body["coverage"] == "complete"
    for k in ("gross_sales_minor", "discount_minor", "refunded_minor", "net_sales_minor", "orders", "units", "aov_minor"):
        assert kpi_body["metrics"][k] == expected["totals"][k]

    # 2. Timeseries matches by_date
    ts_resp = client.get(
        f"/api/v1/stores/{store_id}/timeseries?start=2026-12-01&end=2026-12-03",
        headers=headers_a,
    )
    assert ts_resp.status_code == 200
    pts = {p["date"]: p for p in ts_resp.json()["points"]}
    assert pts["2026-12-01"]["net_sales_minor"] == expected["by_date"]["2026-12-01"]["net_sales_minor"]
    assert pts["2026-12-02"]["net_sales_minor"] == expected["by_date"]["2026-12-02"]["net_sales_minor"]

    # 3. Product rankings
    rank_resp = client.get(
        f"/api/v1/stores/{store_id}/products/rank?start=2026-12-01&end=2026-12-03",
        headers=headers_a,
    )
    assert rank_resp.status_code == 200
    items = rank_resp.json()["items"]
    assert [it["sku"] for it in items] == ["SKU-A", "SKU-B", "SKU-C"]

    # 4. Empty period handles zero/missing cleanly
    empty_resp = client.get(
        f"/api/v1/stores/{store_id}/kpis?start=2026-12-10&end=2026-12-12",
        headers=headers_a,
    )
    assert empty_resp.status_code == 200
    assert empty_resp.json()["metrics"]["orders"] == 0
    assert empty_resp.json()["metrics"]["aov_minor"] is None
    assert empty_resp.json()["coverage"] == "missing"

    # 5. CSV export escapes formula-like cells
    exp_resp = client.get(
        f"/api/v1/stores/{store_id}/exports?start=2026-12-01&end=2026-12-03",
        headers=headers_a,
    )
    assert exp_resp.status_code == 200
    assert "text/csv" in exp_resp.headers["content-type"]
    assert "'=SUM(1,1)" in exp_resp.text

    # 6. Cross-tenant isolation
    assert (
        client.get(
            f"/api/v1/stores/{store_id}/kpis?start=2026-12-01&end=2026-12-03",
            headers=headers_b,
        ).status_code
        == 404
    )
