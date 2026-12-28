"""Retention (app/retention.py): old raw files, chat and audit events go; committed data stays."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import sessionmaker

from app.models import AuditEvent, AuthToken, ChatMessage, ChatSession, Import
from app.retention import run_retention
from app.services.ingestion.storage import get_import_dir
from tests.conftest import make_token, settings_for_tests

HEADERS = {"Authorization": f"Bearer {make_token('retention-owner')}"}
ORDERS = (
    "external_order_id,ordered_at,status,currency,external_customer_id\n"
    "O1,2026-10-01T12:00:00+05:30,paid,INR,\n"
)
ITEMS = (
    "external_order_id,external_line_id,sku,quantity,unit_price,line_discount\n"
    "O1,L1,SKU-1,2,100.00,0\n"
)
NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)


@pytest.fixture()
def client(api, admin_sessions):
    return api, admin_sessions


def _store(c) -> str:
    ws = c.post("/api/v1/workspaces", json={"name": "Retention"}, headers=HEADERS).json()["id"]
    return c.post(
        "/api/v1/stores",
        json={"workspace_id": ws, "name": "S", "currency": "INR", "timezone": "Asia/Kolkata"},
        headers=HEADERS,
    ).json()["id"]


def _uploaded(c, store_id: str) -> str:
    imp = c.post(
        f"/api/v1/stores/{store_id}/imports",
        json={"files": [{"kind": "orders", "filename": "o.csv"}, {"kind": "order_items", "filename": "i.csv"}]},
        headers=HEADERS,
    ).json()["id"]
    for kind, body in (("orders", ORDERS), ("order_items", ITEMS)):
        r = c.post(f"/api/v1/imports/{imp}/files/{kind}", files={"file": (f"{kind}.csv", body.encode(), "text/csv")},
                   headers=HEADERS)
        assert r.status_code == 200, r.text
    return imp


def _dir(db, import_id: str):
    imp = db.get(Import, UUID(import_id))
    return get_import_dir(imp.workspace_id, imp.store_id, imp.id, create=False)


def test_retention_expires_raw_files_chat_and_audit_but_keeps_sales(client, db_engines):
    c, admin = client
    store_id = _store(c)
    stale_upload = _uploaded(c, store_id)  # never confirmed
    committed = _uploaded(c, store_id)
    assert c.post(f"/api/v1/imports/{committed}/validate", headers=HEADERS).status_code == 202
    assert c.post(f"/api/v1/imports/{committed}/confirm", headers=HEADERS).status_code == 202
    recent = _uploaded(c, store_id)
    session = c.post(f"/api/v1/stores/{store_id}/chat/sessions", json={"title": "t"}, headers=HEADERS).json()["id"]
    c.post(f"/api/v1/chat/sessions/{session}/messages", json={"question": "What were net sales?"}, headers=HEADERS)

    with admin() as db:
        assert db.get(Import, UUID(committed)).status == "succeeded"
        for imp in (stale_upload, committed):
            db.execute(update(Import).where(Import.id == UUID(imp)).values(created_at=NOW - timedelta(days=40)))
        db.execute(update(ChatMessage).values(created_at=NOW - timedelta(days=100)))
        db.execute(update(ChatSession).values(created_at=NOW - timedelta(days=100)))
        db.execute(update(AuditEvent).values(created_at=NOW - timedelta(days=200)))
        db.add(AuthToken(user_id="retention-owner", purpose="password_reset", token_hash="a" * 64,
                         expires_at=NOW - timedelta(days=20), used_at=None))
        db.add(AuthToken(user_id="retention-owner", purpose="password_reset", token_hash="b" * 64,
                         expires_at=NOW + timedelta(hours=1), used_at=None))
        db.commit()
        old_audit = db.scalar(select(func.count()).select_from(AuditEvent))
        stale_dir, committed_dir, recent_dir = (_dir(db, i) for i in (stale_upload, committed, recent))
    assert stale_dir.is_dir() and committed_dir.is_dir() and recent_dir.is_dir()

    # The app role, bound by RLS in Postgres mode, as in production.
    app_sessions = sessionmaker(bind=db_engines[0], autoflush=False)
    totals = run_retention(settings=settings_for_tests(), session_factory=app_sessions, now=NOW)

    assert totals["import_files_expired"] == 2 and totals["imports_canceled"] == 1
    assert totals["chat_messages"] == 2 and totals["chat_sessions"] == 1
    assert totals["audit_events"] == old_audit
    assert totals["auth_tokens"] == 1
    with admin() as db:
        assert db.get(Import, UUID(stale_upload)).status == "canceled"
        kept = db.get(Import, UUID(committed))
        assert kept.status == "succeeded" and kept.counts["raw_files_deleted_at"]
        assert db.get(Import, UUID(recent)).status == "awaiting_upload"
        assert db.scalar(select(func.count()).select_from(ChatMessage)) == 0
        actions = set(db.scalars(select(AuditEvent.action)))
        assert actions == {"import.raw_files_expired"}  # older events gone, the expiry recorded
        assert db.scalar(select(func.count()).select_from(AuthToken)) == 1
    assert not stale_dir.exists() and not committed_dir.exists() and recent_dir.is_dir()

    # Committed sales survive the expiry of their raw files.
    kpis = c.get(f"/api/v1/stores/{store_id}/kpis?start=2026-10-01&end=2026-10-02", headers=HEADERS).json()
    assert kpis["metrics"]["gross_sales_minor"] == 20000

    # Idempotent: a second run finds nothing new to expire.
    again = run_retention(settings=settings_for_tests(), session_factory=app_sessions, now=NOW)
    assert again["import_files_expired"] == 0 and again["chat_messages"] == 0
