"""The live demo: seeding, guest visitors, their read-only limits, isolation and expiry."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select

from app.models import AuthSession, ChatSession, Membership, Store, User, Workspace
from app.services import demo
from app.services.analyst.service import demo_today
from tests.conftest import bearer, settings_for_tests

SMALL = {"days": 150, "target_orders": 3500, "customers": 700}


@pytest.fixture()
def seeded(admin_sessions):
    with admin_sessions() as db:
        out = demo.seed(db, settings_for_tests(), **SMALL)
    assert out["status"] == "created"
    return out


def _guest(api) -> dict:
    r = api.post("/api/v1/auth/guest")
    assert r.status_code == 201, r.text
    return r.json()


def test_no_demo_means_no_guests(api):
    r = api.post("/api/v1/auth/guest")
    assert r.status_code == 503 and r.json()["code"] == "demo_unavailable"


def test_seed_is_idempotent_and_labelled_synthetic(admin_sessions, seeded):
    with admin_sessions() as db:
        again = demo.seed(db, settings_for_tests(), **SMALL)
        assert again["status"] == "exists" and again["store_id"] == seeded["store_id"]
        assert again["source"]["synthetic"] is True
        ws = db.get(Workspace, UUID(seeded["workspace_id"]))
        assert ws.is_demo
        owner = db.get(User, demo.DEMO_OWNER_ID)
        assert owner.email is None and owner.password_hash is None  # cannot sign in


def test_guest_reads_the_demo_store(api, seeded):
    g = _guest(api)
    h = {"Authorization": f"Bearer {g['access_token']}"}
    assert g["user"]["is_guest"] is True and g["store_id"] == seeded["store_id"]
    expires = datetime.fromisoformat(g["expires_at"])
    assert timedelta(hours=1.9) < expires - datetime.now(UTC) <= timedelta(hours=2)
    workspaces = api.get("/api/v1/workspaces", headers=h).json()["items"]
    assert [(w["role"], w["is_demo"]) for w in workspaces] == [("viewer", True)]
    sid = g["store_id"]
    assert api.get(f"/api/v1/stores/{sid}/analytics/overview?start=2026-12-01&end=2026-12-28",
                   headers=h).status_code == 200
    assert api.get(f"/api/v1/stores/{sid}/anomalies", headers=h).status_code == 200
    assert api.get(f"/api/v1/stores/{sid}/insights", headers=h).json()["available"] is True


def test_guest_cannot_write_anything(api, seeded):
    g = _guest(api)
    h = {"Authorization": f"Bearer {g['access_token']}"}
    sid, wid = g["store_id"], g["workspace_id"]
    attempts = [
        api.post("/api/v1/workspaces", json={"name": "mine"}, headers=h),
        api.post(f"/api/v1/stores/{sid}/demo-import", headers=h),
        api.post(f"/api/v1/stores/{sid}/forecast-runs", json={"horizon_days": 7}, headers=h),
        api.post(f"/api/v1/stores/{sid}/anomalies/detect", headers=h),
        api.post(f"/api/v1/stores/{sid}/customer-model-runs", headers=h),
        api.patch(f"/api/v1/stores/{sid}", json={"name": "x", "version": 1}, headers=h),
        api.delete(f"/api/v1/workspaces/{wid}", headers=h),
        api.post("/api/v1/stores", json={"workspace_id": wid, "name": "x", "currency": "INR",
                                          "timezone": "Asia/Kolkata"}, headers=h),
    ]
    for r in attempts:
        assert r.status_code == 403, (r.request.method, r.request.url.path, r.status_code, r.text)
    assert attempts[0].json()["code"] == "guest_read_only"


def test_guest_analyst_uses_rules_and_demo_dates(api, admin_sessions, seeded, monkeypatch):
    g = _guest(api)
    h = {"Authorization": f"Bearer {g['access_token']}"}
    called = []
    monkeypatch.setattr("app.services.analyst.service.answer_with_claude",
                        lambda *a, **k: called.append(1) or (_ for _ in ()).throw(AssertionError("LLM used")))
    session = api.post(f"/api/v1/stores/{g['store_id']}/chat/sessions", json={}, headers=h).json()
    r = api.post(f"/api/v1/chat/sessions/{session['id']}/messages", json={"question": "What were net sales last week?"},
                 headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    answer = body.get("assistant") or body
    assert answer.get("engine", "rules") == "rules" and not called
    with admin_sessions() as db:
        store = db.get(Store, UUID(g["store_id"]))
        assert demo_today(db, store) == date(2026, 12, 28)  # the day after the synthetic data ends


def test_guests_are_isolated_from_other_tenants(api, seeded):
    owner = bearer("owner-1")
    ws = api.post("/api/v1/workspaces", json={"name": "Private"}, headers=owner).json()["id"]
    private = api.post("/api/v1/stores", json={"workspace_id": ws, "name": "P", "currency": "INR",
                                               "timezone": "Asia/Kolkata"}, headers=owner).json()["id"]
    g = _guest(api)
    h = {"Authorization": f"Bearer {g['access_token']}"}
    assert api.get(f"/api/v1/stores/{private}", headers=h).status_code == 404
    assert api.get(f"/api/v1/stores/{private}/insights", headers=h).status_code == 404
    # Two guests never see each other's conversations.
    other = _guest(api)
    session = api.post(f"/api/v1/stores/{g['store_id']}/chat/sessions", json={}, headers=h).json()
    oh = {"Authorization": f"Bearer {other['access_token']}"}
    assert api.get(f"/api/v1/chat/sessions/{session['id']}/messages", headers=oh).status_code in (403, 404)


def test_expired_guests_are_deleted_with_their_data(api, admin_sessions, seeded):
    g = _guest(api)
    h = {"Authorization": f"Bearer {g['access_token']}"}
    api.post(f"/api/v1/stores/{g['store_id']}/chat/sessions", json={}, headers=h)
    uid = g["user"]["id"]
    with admin_sessions() as db:
        session = db.execute(select(AuthSession).where(AuthSession.user_id == uid)).scalar_one()
        assert session.expires_at.replace(tzinfo=UTC) <= datetime.now(UTC) + timedelta(hours=2, seconds=5)
        db.get(User, uid).guest_expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
        assert demo.delete_expired_guests(db) == 1
        assert db.get(User, uid) is None
        assert db.execute(select(Membership).where(Membership.user_id == uid)).first() is None
        assert db.execute(select(ChatSession).where(ChatSession.user_id == uid)).first() is None
        assert db.get(User, demo.DEMO_OWNER_ID) is not None  # only guests go
    # The refresh token died with the account.
    assert api.post("/api/v1/auth/refresh", json={"refresh_token": g["refresh_token"]}).status_code == 401
    # A still-unexpired access token reads nothing: the membership is gone.
    assert api.get(f"/api/v1/stores/{g['store_id']}", headers=h).status_code == 404


def test_guest_capacity_cap(api, seeded):
    from app.core.config import get_settings
    from app.main import app

    previous = app.dependency_overrides[get_settings]
    app.dependency_overrides[get_settings] = lambda: settings_for_tests(guest_max_active=1, jobs_inline=True)
    try:
        assert api.post("/api/v1/auth/guest").status_code == 201
        r = api.post("/api/v1/auth/guest")
        assert r.status_code == 503 and r.json()["code"] == "demo_busy"
    finally:
        app.dependency_overrides[get_settings] = previous
