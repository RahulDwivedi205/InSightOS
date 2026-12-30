"""Create, dispatch and serialize background jobs.

The queue message carries only (job_id, workspace_id). The worker binds that workspace as
RLS context and loads the job row: a forged or mismatched pair finds nothing. Everything a
handler needs comes from the job row, which only the API writes after authorization.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from redis import Redis
from redis.exceptions import RedisError
from rq import Queue, Retry
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.models import Import, Job

logger = logging.getLogger("insightos.jobs")

ACTIVE_STATUSES = ("queued", "processing")
TERMINAL_STATUSES = ("succeeded", "failed", "canceled")
# Backoff between attempts (seconds); RQ gets len == max_attempts - 1 retries.
RETRY_INTERVALS = [15, 60, 300]
STALE_QUEUED_AFTER = timedelta(hours=6)


def create_job(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    store_id: uuid.UUID,
    job_type: str,
    payload: dict[str, Any],
    idempotency_key: str | None = None,
    max_attempts: int = 3,
) -> Job:
    job = Job(
        workspace_id=workspace_id,
        store_id=store_id,
        type=job_type,
        status="queued",
        progress=0,
        idempotency_key=idempotency_key or f"{job_type}:{uuid.uuid4()}",
        payload=payload,
        attempts=0,
        max_attempts=max_attempts,
    )
    db.add(job)
    db.flush()
    return job


def _aware(ts: datetime) -> datetime:
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def is_stalled(job: Job, now: datetime | None = None) -> bool:
    """A worker that crashed or a queue that lost its message leaves a job active forever.
    Processing past the hard timeout, or queued for hours, means nobody will finish it."""
    now = now or datetime.now(UTC)
    age = now - _aware(job.updated_at)
    if job.status == "processing":
        return age > timedelta(seconds=get_settings().job_timeout_seconds + 120)
    if job.status == "queued":
        return age > STALE_QUEUED_AFTER
    return False


def find_active_job(
    db: Session, store_id: uuid.UUID, job_type: str, **payload_match: Any
) -> Job | None:
    """Most recent live queued/processing job of a type whose payload matches (e.g.
    import_id). Stalled jobs found on the way are marked failed so work can be requested
    again instead of waiting on them forever."""
    rows = (
        db.execute(
            select(Job)
            .where(Job.store_id == store_id, Job.type == job_type, Job.status.in_(ACTIVE_STATUSES))
            .order_by(Job.created_at.desc())
        )
        .scalars()
        .all()
    )
    for job in rows:
        if not all((job.payload or {}).get(k) == v for k, v in payload_match.items()):
            continue
        if fail_if_stalled(db, job):
            continue
        return job
    return None


def fail_if_stalled(db: Session, job: Job) -> bool:
    """Mark a job nobody will finish as failed. Returns True if it was stalled."""
    if not is_stalled(job):
        return False
    logger.warning("job_stalled job_id=%s type=%s status=%s", job.id, job.type, job.status)
    job.status = "failed"
    job.error_code = "stalled"
    job.error_message = "Processing did not finish in time. Request it again."
    job.finished_at = datetime.now(UTC)
    db.flush()
    return True


def recover_import_state(db: Session, imp: Import) -> None:
    """Return an import left in an in-progress state by a lost job to an actionable one.
    Safe because the commit job is a single transaction: it either fully committed (status
    'succeeded') or nothing was written."""
    if imp.status == "validating" and not find_active_job(
        db, imp.store_id, "import.validate", import_id=str(imp.id)
    ):
        imp.status = "failed"
        db.flush()
    elif imp.status in ("queued", "processing") and not find_active_job(
        db, imp.store_id, "import.commit", import_id=str(imp.id)
    ):
        imp.status = "awaiting_confirmation"
        db.flush()


def dispatch(db: Session, job: Job, settings: Settings, *, inline: bool | None = None) -> None:
    """Send a committed job for execution. Call only after the job row is committed."""
    run_inline = settings.jobs_inline if inline is None else inline
    if run_inline:
        from app.jobs.runner import execute_job

        execute_job(
            str(job.id),
            str(job.workspace_id),
            session_factory=sessionmaker(bind=db.get_bind(), autoflush=False),
            inline=True,
        )
        db.expire(job)
        return

    try:
        queue = Queue(settings.job_queue_name, connection=Redis.from_url(settings.redis_url))
        retries = max(0, job.max_attempts - 1)
        queue.enqueue_call(
            "app.jobs.runner.execute_job",
            args=(str(job.id), str(job.workspace_id)),
            job_id=str(job.id),
            timeout=settings.job_timeout_seconds,
            retry=Retry(max=retries, interval=RETRY_INTERVALS[:retries]) if retries else None,
            description=f"{job.type} {job.id}",
        )
    except RedisError as exc:
        logger.exception("enqueue_failed job_id=%s type=%s", job.id, job.type)
        job.status = "failed"
        job.error_code = "queue_unavailable"
        job.error_message = "The job queue is unavailable. Try again shortly."
        db.commit()
        raise AppError(
            status_code=503,
            code="queue_unavailable",
            message="Background processing is temporarily unavailable. Try again shortly.",
        ) from exc


def dispatch_followup(db: Session, job: Job, settings: Settings, *, inline: bool | None = None) -> None:
    """Dispatch secondary work (e.g. a refresh after an import). The primary operation has
    already succeeded, so a queue outage is recorded on the job instead of failing it."""
    try:
        dispatch(db, job, settings, inline=inline)
    except AppError:
        logger.warning("followup_not_queued job_id=%s type=%s", job.id, job.type)


def serialize_job(job: Job) -> dict[str, Any]:
    return {
        "id": str(job.id),
        "store_id": str(job.store_id),
        "type": job.type,
        "status": job.status,
        "progress": job.progress,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "payload": job.payload or {},
        "result": job.result,
        "error_code": job.error_code,
        "error_message": job.error_message,
        "created_at": job.created_at.isoformat(),
        "updated_at": job.updated_at.isoformat(),
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


def request_job(
    db: Session,
    settings: Settings,
    *,
    workspace_id: uuid.UUID,
    store_id: uuid.UUID,
    job_type: str,
    match: dict[str, Any],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the live job of this type and payload if there is one, else create and dispatch
    a new one. Repeated clicks therefore share one job."""
    active = find_active_job(db, store_id, job_type, **match)
    if active is not None:
        return serialize_job(active)
    job = create_job(
        db, workspace_id=workspace_id, store_id=store_id, job_type=job_type, payload={**match, **(extra or {})}
    )
    db.commit()
    dispatch(db, job, settings)
    db.refresh(job)
    return serialize_job(job)


def get_job(db: Session, job_id: uuid.UUID) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise AppError(status_code=404, code="resource_not_found", message="Job not found.")
    return job


def refresh_status(db: Session, job: Job) -> dict[str, Any]:
    if fail_if_stalled(db, job):
        # The worker died or lost the message: tell the person now rather than leave the
        # page polling a job that will never finish.
        db.commit()
    return serialize_job(job)


def list_store_jobs(
    db: Session, store_id: uuid.UUID, page, job_type: str | None = None, job_status: str | None = None
) -> tuple[list[dict[str, Any]], str | None]:
    from app.core.pagination import paginate

    stmt = select(Job).where(Job.store_id == store_id, Job.type != "import.create")
    if job_type:
        stmt = stmt.where(Job.type == job_type)
    if job_status:
        stmt = stmt.where(Job.status == job_status)
    rows, cursor = paginate(db, stmt, page, sort=Job.created_at, id_col=Job.id)
    return [serialize_job(j) for j in rows], cursor
