"""InsightOS background worker.

Consumes the Redis queue with RQ and runs app.jobs.runner.execute_job: import validation
and commit, aggregate refresh, forecasting and anomaly scoring, outside the API request.

Connect it to Postgres with the least-privilege app role (same DATABASE_URL role as the
API). It binds each job's workspace as RLS context; it never sees other tenants' rows.
"""

import logging
import os
import socket
import sys

from redis import Redis
from rq import Queue, Worker

from app.core.config import get_settings
from app.jobs.runner import handle_killed_job
from app.retention import ensure_scheduled

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("insightos.worker")


def on_work_horse_killed(job, retpid, ret_val, rusage) -> None:
    """RQ forks a work horse per job. When the kernel kills it (out of memory) no exception
    handler runs inside it, so record the outcome here, in the parent process."""
    if len(job.args) < 2:  # not an InsightOS job row (e.g. the retention run): nothing to record
        logger.warning("work_horse_killed rq_job=%s func=%s", job.id, job.func_name)
        return
    try:
        job_id, workspace_id = job.args[0], job.args[1]
        logger.warning(
            "work_horse_killed job_id=%s signal_status=%s max_rss_kb=%s", job_id, ret_val, rusage.ru_maxrss
        )
        handle_killed_job(job_id, workspace_id)
    except Exception:
        logger.exception("work_horse_killed_handler_failed rq_job=%s", getattr(job, "id", None))


def main() -> int:
    settings = get_settings()
    if settings.jobs_inline:
        logger.warning("JOBS_INLINE is set: the API runs jobs itself and this worker will idle.")

    connection = Redis.from_url(settings.redis_url)
    connection.ping()
    queue = Queue(settings.job_queue_name, connection=connection)
    worker = Worker(
        [queue],
        connection=connection,
        name=f"insightos-{socket.gethostname()}-{os.getpid()}",
        work_horse_killed_handler=on_work_horse_killed,
    )
    if settings.retention_enabled and ensure_scheduled(queue):
        logger.info("retention_scheduled first_run_in=10m")
    logger.info("worker_started queue=%s", settings.job_queue_name)
    # The scheduler moves retried jobs back onto the queue after their backoff interval.
    worker.work(with_scheduler=True, logging_level="INFO")
    return 0


if __name__ == "__main__":
    sys.exit(main())
