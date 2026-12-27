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

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("insightos.worker")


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
    )
    logger.info("worker_started queue=%s", settings.job_queue_name)
    # The scheduler moves retried jobs back onto the queue after their backoff interval.
    worker.work(with_scheduler=True, logging_level="INFO")
    return 0


if __name__ == "__main__":
    sys.exit(main())
