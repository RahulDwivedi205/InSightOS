"""Data retention (PRD §13 proposal; FR-08 "expiring raw files follow stated retention policy").

    raw upload files   RETENTION_RAW_UPLOAD_DAYS (30)  CSVs in Postgres and on local disk. Committed
                                                       data stays: rollback uses lineage, not files.
                                                       Uploads never confirmed are canceled.
    chat               RETENTION_CHAT_DAYS (90)        messages (their feedback cascades), then
                                                       sessions left empty
    audit events       RETENTION_AUDIT_DAYS (180)
    login tokens       spent or expired for 7 days; sessions expired or revoked for 30 days
    demo guests        deleted once guest_expires_at passes (GUEST_SESSION_HOURS), with their
                       memberships, sessions and conversations

Normalized sales data is kept for the life of the account (deleting it is FR-08's job).

Runs daily on the worker: worker/main.py schedules it through RQ's scheduler, and each run
schedules the next, so no separate cron service is needed. On the worker it also clears that
machine's cached copies of expired uploads. Run it by hand with `python -m app.retention`.

The app's database role is bound by row-level security, so tenant tables are cleaned one
workspace at a time with that workspace bound, exactly like a job.
"""

from __future__ import annotations

import json
import logging
import shutil
import sys
import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, exists, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal, set_tenant_context
from app.models import (
    AuditEvent,
    AuthSession,
    AuthToken,
    ChatMessage,
    ChatSession,
    Import,
    Workspace,
)
from app.services import filestore
from app.services.demo import delete_expired_guests
from app.services.ingestion.storage import get_import_dir

logger = logging.getLogger("insightos.retention")

RETENTION_JOB_PREFIX = "insightos-retention-"
ACTIVE_IMPORT_STATUSES = ("validating", "queued", "processing")
UNCOMMITTED_IMPORT_STATUSES = ("awaiting_upload", "awaiting_confirmation", "failed")


def _expire_import_files(db: Session, imp: Import, now: datetime, totals: dict[str, int]) -> None:
    counts = dict(imp.counts or {})
    if counts.get("raw_files_deleted_at") or imp.status in ACTIVE_IMPORT_STATUSES:
        return
    filestore.delete_prefix(db, filestore.import_prefix(imp.workspace_id, imp.store_id, imp.id))
    shutil.rmtree(get_import_dir(imp.workspace_id, imp.store_id, imp.id, create=False), ignore_errors=True)
    previous = imp.status
    if imp.status in UNCOMMITTED_IMPORT_STATUSES:
        # Its files are gone, so it can never be confirmed: close it rather than leave it waiting.
        imp.status = "canceled"
        totals["imports_canceled"] += 1
    counts["raw_files_deleted_at"] = now.isoformat()
    imp.counts = counts
    totals["import_files_expired"] += 1
    db.add(
        AuditEvent(
            workspace_id=imp.workspace_id,
            actor_id="system",
            action="import.raw_files_expired",
            target_type="import",
            target_id=str(imp.id),
            metadata_json={"previous_status": previous, "status": imp.status},
        )
    )


def _clean_workspace(
    db: Session, workspace_id: uuid.UUID, settings: Settings, now: datetime, totals: dict[str, int]
) -> None:
    set_tenant_context(db, workspace_id)
    raw_cutoff = now - timedelta(days=settings.retention_raw_upload_days)
    for imp in db.scalars(
        select(Import).where(Import.workspace_id == workspace_id, Import.created_at < raw_cutoff)
    ).all():
        _expire_import_files(db, imp, now, totals)

    chat_cutoff = now - timedelta(days=settings.retention_chat_days)
    totals["chat_messages"] += db.execute(
        delete(ChatMessage)
        .where(ChatMessage.workspace_id == workspace_id, ChatMessage.created_at < chat_cutoff)
        .execution_options(synchronize_session=False)
    ).rowcount or 0
    totals["chat_sessions"] += db.execute(
        delete(ChatSession)
        .where(
            ChatSession.workspace_id == workspace_id,
            ChatSession.created_at < chat_cutoff,
            ~exists(select(ChatMessage.id).where(ChatMessage.session_id == ChatSession.id)),
        )
        .execution_options(synchronize_session=False)
    ).rowcount or 0

    audit_cutoff = now - timedelta(days=settings.retention_audit_days)
    totals["audit_events"] += db.execute(
        delete(AuditEvent)
        .where(AuditEvent.workspace_id == workspace_id, AuditEvent.created_at < audit_cutoff)
        .execution_options(synchronize_session=False)
    ).rowcount or 0
    db.commit()


def _clean_local_cache(settings: Settings, now: datetime) -> int:
    """Remove this machine's copies of uploads older than the raw-file window (root/ws/store/import)."""
    root = Path(settings.storage_local_root)
    if not root.is_dir():
        return 0
    cutoff = (now - timedelta(days=settings.retention_raw_upload_days)).timestamp()
    removed = 0
    for import_dir in root.glob("*/*/*"):
        if import_dir.is_dir() and import_dir.stat().st_mtime < cutoff:
            shutil.rmtree(import_dir, ignore_errors=True)
            removed += 1
    return removed


def run_retention(
    settings: Settings | None = None,
    session_factory: Callable[[], Session] | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    settings = settings or get_settings()
    factory = session_factory or SessionLocal
    now = now or datetime.now(UTC)
    totals: dict[str, int] = defaultdict(int)
    for key in ("auth_tokens", "auth_sessions", "import_files_expired", "imports_canceled", "chat_messages",
                "chat_sessions", "audit_events", "local_cache_dirs", "workspaces_failed", "guests"):
        totals[key] = 0  # every counter present, zeros included, so runs compare cleanly

    with factory() as db:
        # Not tenant tables: no workspace to bind.
        token_cutoff = now - timedelta(days=7)
        totals["auth_tokens"] += db.execute(
            delete(AuthToken).where(or_(AuthToken.used_at < token_cutoff, AuthToken.expires_at < token_cutoff))
        ).rowcount or 0
        session_cutoff = now - timedelta(days=30)
        totals["auth_sessions"] += db.execute(
            delete(AuthSession).where(
                or_(AuthSession.expires_at < session_cutoff, AuthSession.revoked_at < session_cutoff)
            )
        ).rowcount or 0
        db.commit()
        # Expired demo guests: their memberships, sessions and conversations cascade.
        totals["guests"] += delete_expired_guests(db, now)
        workspace_ids = db.scalars(select(Workspace.id)).all()

    for workspace_id in workspace_ids:
        try:
            with factory() as db:
                _clean_workspace(db, workspace_id, settings, now, totals)
        except Exception:
            # One workspace's failure must not stop the others; the next run retries it.
            logger.exception("retention_workspace_failed workspace_id=%s", workspace_id)
            totals["workspaces_failed"] += 1

    totals["local_cache_dirs"] += _clean_local_cache(settings, now)
    totals["workspaces"] = len(workspace_ids)
    logger.info("retention_done %s", json.dumps(dict(totals), sort_keys=True))
    return dict(totals)


def _queue() -> Any:
    from redis import Redis
    from rq import Queue

    settings = get_settings()
    return Queue(settings.job_queue_name, connection=Redis.from_url(settings.redis_url))


def _enqueue_next(queue: Any, delay: timedelta) -> None:
    queue.enqueue_in(
        delay,
        "app.retention.scheduled_run",
        job_id=f"{RETENTION_JOB_PREFIX}{uuid.uuid4().hex[:12]}",
        job_timeout=1800,
        description="data retention",
    )


def ensure_scheduled(queue: Any, delay: timedelta = timedelta(minutes=10)) -> bool:
    """Schedule the first run if none is pending (called when a worker starts)."""
    pending = set(queue.scheduled_job_registry.get_job_ids()) | set(queue.get_job_ids())
    if any(job_id.startswith(RETENTION_JOB_PREFIX) for job_id in pending):
        return False
    _enqueue_next(queue, delay)
    return True


def scheduled_run() -> dict[str, int]:
    """RQ entry point: run once, then schedule the next run a day later."""
    try:
        return run_retention()
    finally:
        _enqueue_next(_queue(), timedelta(hours=24))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    print(json.dumps(run_retention(), indent=2, sort_keys=True))
    sys.exit(0)
