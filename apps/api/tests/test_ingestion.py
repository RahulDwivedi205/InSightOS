import json
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.main import app
from app.models import Base, DailyMetric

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
        yield test_client, testing_session_local

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def _setup_store(test_client: TestClient, headers: dict[str, str]) -> str:
    ws_id = test_client.post("/api/v1/workspaces", json={"name": "Demo WS"}, headers=headers).json()["id"]
    store_id = test_client.post(
        "/api/v1/stores",
        json={"workspace_id": ws_id, "name": "Demo Store", "currency": "INR", "timezone": "Asia/Kolkata"},
        headers=headers,
    ).json()["id"]
    return store_id


def test_full_import_pipeline_and_idempotency(client):
    test_client, session_factory = client
    headers = {"Authorization": f"Bearer {make_token('user-1', 'u1@example.com')}"}
    store_id = _setup_store(test_client, headers)

    # 1. Create import with Idempotency-Key
    create_resp = test_client.post(
        f"/api/v1/stores/{store_id}/imports",
        json={
            "mode": "upsert",
            "files": [
                {"kind": "orders", "filename": "orders.csv"},
                {"kind": "order_items", "filename": "order_items.csv"},
                {"kind": "products", "filename": "products.csv"},
                {"kind": "refunds", "filename": "refunds.csv"},
            ],
        },
        headers={**headers, "Idempotency-Key": "imp-key-1"},
    )
    assert create_resp.status_code == 201
    imp_id = create_resp.json()["id"]

    # Duplicate Idempotency-Key returns 409
    dup_resp = test_client.post(
        f"/api/v1/stores/{store_id}/imports",
        json={"mode": "upsert", "files": [{"kind": "orders", "filename": "orders.csv"}]},
        headers={**headers, "Idempotency-Key": "imp-key-1"},
    )
    assert dup_resp.status_code == 409

    # 2. Upload all 4 CSVs
    for kind in ("orders", "order_items", "products", "refunds"):
        up = test_client.post(
            f"/api/v1/imports/{imp_id}/files/{kind}",
            files={"file": (f"{kind}.csv", (FIXTURE_DIR / f"{kind}.csv").read_bytes(), "text/csv")},
            headers=headers,
        )
        assert up.status_code == 200

    # 3. Validate
    val = test_client.post(f"/api/v1/imports/{imp_id}/validate", headers=headers)
    assert val.status_code == 200
    assert val.json()["status"] == "awaiting_confirmation"
    assert val.json()["counts"]["errors"] == 0

    # 4. Confirm (twice -> idempotent)
    conf1 = test_client.post(f"/api/v1/imports/{imp_id}/confirm", headers=headers)
    assert conf1.status_code == 200
    assert conf1.json()["status"] == "succeeded"
    assert conf1.json()["data_version"] == 1

    conf2 = test_client.post(f"/api/v1/imports/{imp_id}/confirm", headers=headers)
    assert conf2.status_code == 200
    assert conf2.json()["data_version"] == 1

    # 5. Verify daily_metrics reconcile to expected_metrics.json
    expected = json.loads((FIXTURE_DIR / "expected_metrics.json").read_text())
    with session_factory() as db:
        rows = (
            db.execute(
                select(DailyMetric).where(
                    DailyMetric.scope_type == "store",
                    DailyMetric.scope_key == "all",
                    DailyMetric.data_version == 1,
                )
            )
            .scalars()
            .all()
        )
        by_date = {r.date.isoformat(): r for r in rows}
        for d, exp in expected["by_date"].items():
            assert by_date[d].gross_minor == exp["gross_sales_minor"]
            assert by_date[d].discount_minor == exp["discount_minor"]
            assert by_date[d].refunded_minor == exp["refunded_minor"]
            assert by_date[d].units == exp["units"]
            assert by_date[d].order_count == exp["orders"]


def test_validation_rejects_bad_currency_and_bad_amount(client):
    test_client, _ = client
    headers = {"Authorization": f"Bearer {make_token('user-1', 'u1@example.com')}"}
    store_id = _setup_store(test_client, headers)

    imp_id = test_client.post(
        f"/api/v1/stores/{store_id}/imports",
        json={"mode": "upsert", "files": [{"kind": "orders", "filename": "orders.csv"}]},
        headers=headers,
    ).json()["id"]

    bad_orders = b"external_order_id,ordered_at,status,currency\nO1,2026-12-01T10:00:00Z,paid,USD\n"
    test_client.post(
        f"/api/v1/imports/{imp_id}/files/orders",
        files={"file": ("orders.csv", bad_orders, "text/csv")},
        headers=headers,
    )

    val = test_client.post(f"/api/v1/imports/{imp_id}/validate", headers=headers)
    assert val.status_code == 200
    body = val.json()
    assert body["status"] == "failed"
    assert body["counts"]["errors"] == 1
    assert body["counts"]["validation_errors"][0]["code"] == "currency_mismatch"
