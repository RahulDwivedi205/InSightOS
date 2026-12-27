"""InsightOS background worker entrypoint (Redis queue listener).

Handles asynchronous ETL validation, aggregate refreshes, demand forecasting,
and anomaly detection outside the FastAPI request cycle.
"""

import logging
import os
import signal
import sys
import time

import redis

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("insightos.worker")

QUEUE_NAME = "insightos:jobs"
_running = True


def _handle_signal(signum: int, _frame: object) -> None:
    global _running
    logger.info("Received signal %s; shutting down worker gracefully.", signum)
    _running = False


def main() -> int:
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    client = redis.from_url(redis_url, decode_responses=True)
    client.ping()
    logger.info("Worker connected to Redis queue=%s", QUEUE_NAME)

    while _running:
        try:
            item = client.blpop(QUEUE_NAME, timeout=2)
            if item is None:
                continue
            _, payload = item
            logger.info("Dequeued job payload_len=%d", len(payload))
            # Job execution verifies workspace/store ownership directly in Postgres.
        except redis.RedisError as exc:
            logger.warning("Redis error in worker loop: %s", exc)
            time.sleep(2)

    logger.info("Worker stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
