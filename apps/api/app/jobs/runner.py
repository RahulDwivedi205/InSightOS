"""Job execution entry point, called by the RQ worker (or inline in tests/dev).

Lifecycle: queued -> processing -> succeeded | failed, with transient errors returned to
queued until max_attempts. State lives in Postgres, so a redelivered or duplicate message
for a finished job is a no-op.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.session import SessionLocal, set_tenant_context
from app.jobs.handlers import HANDLERS, JobContext, JobFailed
from app.jobs.service import TERMINAL_STATUSES, create_job, dispatch_followup
from app.models import Job

logger = logging.getLogger("insightos.jobs")


class TransientJobError(Exception):
    """Raised to the queue so it retries the job with backoff."""


def _now() -> datetime:
    return datetime.now(UTC)


def _load_job(db: Session, job_id: str, workspace_id: str) -> Job | None:
    # Bind the claimed workspace first: under RLS a job from any other workspace is
    # invisible, so a forged (job_id, workspace_id) pair resolves to nothing.
    set_tenant_context(db, UUID(workspace_id))
    job = db.get(Job, UUID(job_id))
    if job is None or str(job.workspace_id) != workspace_id:
        return None
    return job


def execute_job(
    job_id: str,
    workspace_id: str,
    session_factory: Callable[[], Session] | sessionmaker | None = None,
    inline: bool = False,
) -> dict[str, Any] | None:
    factory = session_factory or SessionLocal
    while True:
        try:
            return _run_once(job_id, workspace_id, factory, inline)
        except TransientJobError:
            if not inline:
                raise  # RQ reschedules with backoff
            # Inline (tests/dev): retry at once. Terminates: each run consumes an attempt
            # and the last one is recorded as failed instead of raising.


def _run_once(
    job_id: str, workspace_id: str, factory: Callable[[], Session], inline: bool
) -> dict[str, Any] | None:
    with factory() as db:
        job = _load_job(db, job_id, workspace_id)
        if job is None:
            logger.warning("job_not_found job_id=%s workspace_id=%s", job_id, workspace_id)
            return None
        if job.status in TERMINAL_STATUSES:
            logger.info("job_already_finished job_id=%s status=%s", job_id, job.status)
            return job.result

        handler = HANDLERS.get(job.type)
        if handler is None:
            _finish_failed(db, job, "unknown_job_type", f"No handler for job type {job.type}.")
            return None

        job.status = "processing"
        job.attempts += 1
        job.started_at = job.started_at or _now()
        job.progress = 10
        db.commit()
        logger.info("job_started job_id=%s type=%s attempt=%s", job.id, job.type, job.attempts)

        followups: list[tuple[str, dict[str, Any]]] = []
        ctx = JobContext(db=db, job=job, enqueue_followup=lambda t, p: followups.append((t, p)))
        try:
            result = handler.run(ctx)
        except JobFailed as exc:
            db.rollback()
            job = _load_job(db, job_id, workspace_id)
            if handler.on_final_failure:
                handler.on_final_failure(JobContext(db, job, ctx.enqueue_followup))
            _finish_failed(db, job, exc.code, exc.message)
            return None
        except Exception as exc:
            db.rollback()
            logger.exception("job_error job_id=%s type=%s attempt=%s", job_id, job.type, job.attempts)
            job = _load_job(db, job_id, workspace_id)
            if job.attempts >= job.max_attempts:
                if handler.on_final_failure:
                    handler.on_final_failure(JobContext(db, job, ctx.enqueue_followup))
                # Never expose internals to clients; details are in the worker log.
                _finish_failed(db, job, "internal_error", "Processing failed after retries.")
                return None
            job.status = "queued"
            job.error_code = "retrying"
            job.error_message = f"Attempt {job.attempts} failed; retrying."
            db.commit()
            raise TransientJobError(str(exc)) from exc

        job = _load_job(db, job_id, workspace_id)
        job.status = "succeeded"
        job.result = result
        job.progress = 100
        job.error_code = None
        job.error_message = None
        job.finished_at = _now()
        db.commit()
        logger.info("job_succeeded job_id=%s type=%s", job.id, job.type)

        for followup_type, payload in followups:
            child = create_job(
                db,
                workspace_id=job.workspace_id,
                store_id=job.store_id,
                job_type=followup_type,
                payload={**payload, "parent_job_id": str(job.id)},
            )
            db.commit()
            dispatch_followup(db, child, get_settings(), inline=inline)
        return result


def _finish_failed(db: Session, job: Job, code: str, message: str) -> None:
    job.status = "failed"
    job.error_code = code
    job.error_message = message
    job.finished_at = _now()
    db.commit()
    logger.warning("job_failed job_id=%s type=%s code=%s", job.id, job.type, code)


KILLED_MESSAGE = (
    "Processing stopped unexpectedly, which usually means the server ran out of memory. "
    "Nothing was saved. Try again, or split the file into smaller ones."
)


def handle_killed_job(
    job_id: str,
    workspace_id: str,
    session_factory: Callable[[], Session] | sessionmaker | None = None,
) -> None:
    """The worker process running a job was killed (out of memory, SIGKILL) so no except
    block ran. Its transaction never committed, so nothing it wrote is visible. RQ retries
    it while attempts remain; otherwise record the failure now, instead of leaving the job
    'processing' until the stall timeout, and run the type's final-failure cleanup."""
    factory = session_factory or SessionLocal
    with factory() as db:
        job = _load_job(db, job_id, workspace_id)
        if job is None or job.status in TERMINAL_STATUSES:
            return
        if job.attempts < job.max_attempts:
            job.status = "queued"
            job.error_code = "retrying"
            job.error_message = f"Attempt {job.attempts} stopped unexpectedly; retrying."
            db.commit()
            logger.warning("job_killed_retrying job_id=%s type=%s attempt=%s", job.id, job.type, job.attempts)
            return
        handler = HANDLERS.get(job.type)
        if handler is not None and handler.on_final_failure:
            handler.on_final_failure(JobContext(db, job, lambda _t, _p: None))
        _finish_failed(db, job, "worker_terminated", KILLED_MESSAGE)
