from datetime import date, timedelta
from uuid import UUID

import jwt
import pytest

from app.models import DailyMetric, Store

TEST_JWT_SECRET = "test-super-secret-jwt-key-32bytes"


def make_token(user_id: str, email: str) -> str:
    return jwt.encode(
        {"sub": user_id, "email": email, "aud": "authenticated"},
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


@pytest.fixture()
def client(api, admin_sessions):
    return api, admin_sessions


def test_sparse_fallback_and_eligible_forecast_and_anomaly(client):
    test_client, session_factory = client
    headers_a = {"Authorization": f"Bearer {make_token('user-a', 'a@example.com')}"}
    headers_b = {"Authorization": f"Bearer {make_token('user-b', 'b@example.com')}"}

    ws_id = test_client.post("/api/v1/workspaces", json={"name": "WS A"}, headers=headers_a).json()["id"]
    store_id = test_client.post(
        "/api/v1/stores",
        json={"workspace_id": ws_id, "name": "Forecast Store", "currency": "INR", "timezone": "Asia/Kolkata"},
        headers=headers_a,
    ).json()["id"]

    # 1. Sparse history via demo import -> seasonal_naive_fallback
    test_client.post(f"/api/v1/stores/{store_id}/demo-import", headers=headers_a)
    sparse_resp = test_client.post(
        f"/api/v1/stores/{store_id}/forecast-runs",
        json={"horizon_days": 7, "scope_type": "store", "scope_key": "all"},
        headers=headers_a,
    )
    assert sparse_resp.status_code == 202
    sparse_job = sparse_resp.json()
    assert sparse_job["status"] == "succeeded"
    sparse_body = test_client.get(f"/api/v1/stores/{store_id}/forecasts", headers=headers_a).json()
    assert sparse_body["run_id"] == sparse_job["result"]["run_id"]
    # The demo covers 3 days: a cold start shows "insufficient data", not an invented forecast.
    assert sparse_body["algorithm"] == "insufficient_data"
    assert sparse_body["metrics"]["eligible"] is False
    assert sparse_body["metrics"]["calibrated_80_interval"] is False
    assert sparse_body["points"] == []

    # 2. Seed 95 days of daily_metrics at data_version=2 with 1 spike on day 90
    with session_factory() as db:
        store = db.get(Store, UUID(store_id))
        assert store is not None
        store.data_version = 2
        start_d = date(2026, 9, 1)
        for offset in range(95):
            d = start_d + timedelta(days=offset)
            # Weekly pattern: weekends slightly higher, day 90 has a 6x spike
            base_units = 20 + (d.weekday() % 3) * 3
            if offset == 90:
                base_units = 150
            gross = base_units * 50000
            db.add(
                DailyMetric(
                    workspace_id=store.workspace_id,
                    store_id=store.id,
                    date=d,
                    scope_type="store",
                    scope_key="all",
                    gross_minor=gross,
                    discount_minor=0,
                    refunded_minor=0,
                    units=base_units,
                    order_count=max(1, base_units // 2),
                    coverage_status="complete",
                    data_version=2,
                )
            )
        db.commit()

    # Run 14-day forecast on eligible 95-day series
    elig_resp = test_client.post(
        f"/api/v1/stores/{store_id}/forecast-runs",
        json={"horizon_days": 14, "scope_type": "store", "scope_key": "all"},
        headers=headers_a,
    )
    assert elig_resp.status_code == 202
    elig_job = elig_resp.json()
    assert elig_job["status"] == "succeeded"
    elig_body = test_client.get(f"/api/v1/stores/{store_id}/forecasts", headers=headers_a).json()
    assert elig_body["run_id"] == elig_job["result"]["run_id"]
    m = elig_body["metrics"]
    assert m["eligible"] is True
    assert elig_body["version"] == "fc-2.0.0"
    assert m["benchmark"]["strongest_baseline"] in ("last_value", "seasonal_naive", "mean_7")
    assert len(elig_body["points"]) == 14
    # 95 days of one series leaves too few validation residuals to calibrate: no band is claimed
    # (PRD 7.1). The calibrated path is covered in test_ml.py on a longer, noisier series.
    assert m["calibrated_80_interval"] is False
    for pt in elig_body["points"]:
        assert pt["point_units"] >= 0
        assert pt["lower_units"] is None and pt["upper_units"] is None

    # GET latest forecast
    latest = test_client.get(f"/api/v1/stores/{store_id}/forecasts", headers=headers_a)
    assert latest.status_code == 200
    assert latest.json()["run_id"] == elig_body["run_id"]

    # 3. Run anomaly detection -> catches the day-90 spike
    detect_resp = test_client.post(f"/api/v1/stores/{store_id}/anomalies/detect", headers=headers_a)
    assert detect_resp.status_code == 202
    assert detect_resp.json()["status"] == "succeeded"
    assert detect_resp.json()["result"]["detected_count"] >= 1
    spike_day = (date(2026, 9, 1) + timedelta(days=90)).isoformat()
    listed = test_client.get(f"/api/v1/stores/{store_id}/anomalies", headers=headers_a).json()["items"]
    spike_alerts = [a for a in listed if a["event_date"] == spike_day]
    assert len(spike_alerts) >= 1
    alert_id = spike_alerts[0]["id"]

    # Re-running does not create duplicate alerts
    detect_again = test_client.post(f"/api/v1/stores/{store_id}/anomalies/detect", headers=headers_a)
    assert detect_again.json()["result"]["detected_count"] == 0

    # Acknowledge alert
    patch_resp = test_client.patch(
        f"/api/v1/anomalies/{alert_id}",
        json={"status": "acknowledged"},
        headers=headers_a,
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["status"] == "acknowledged"

    # Cross-tenant isolation
    assert (
        test_client.patch(
            f"/api/v1/anomalies/{alert_id}",
            json={"status": "dismissed"},
            headers=headers_b,
        ).status_code
        == 404
    )
