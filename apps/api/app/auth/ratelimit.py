"""Fixed-window attempt counters for sign-in, the analyst and the API as a whole.

Backends:
  redis     Redis, shared by every API process. If Redis is unreachable the counters move to
            Postgres (below) instead of letting every request through, and Redis is retried
            after a short pause.
  database  Postgres (`rate_limit_counters`), shared by every process and function instance.
            Used on its own where there is no Redis.
  memory    Process memory: tests and single-process development only.

Limits never fail open: if no backend can count, the request is refused.
"""

import logging
import random
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from functools import lru_cache

from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger("insightos.ratelimit")

# Returned when nothing can count: larger than any limit, so the request is refused.
UNCOUNTABLE = sys.maxsize


class RateLimiter:
    name = "base"

    def count(self, key: str) -> int:
        raise NotImplementedError

    def hit(self, key: str, window_seconds: int) -> int:
        """Record one attempt; return the attempts in the current window, this one included."""
        raise NotImplementedError


class MemoryRateLimiter(RateLimiter):
    name = "memory"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._windows: dict[str, tuple[int, float]] = {}

    def count(self, key: str) -> int:
        with self._lock:
            n, reset = self._windows.get(key, (0, 0.0))
            return n if reset > time.monotonic() else 0

    def hit(self, key: str, window_seconds: int) -> int:
        now = time.monotonic()
        with self._lock:
            n, reset = self._windows.get(key, (0, 0.0))
            if reset <= now:
                n, reset = 0, now + window_seconds
            self._windows[key] = (n + 1, reset)
            if len(self._windows) > 50_000:  # drop expired windows
                self._windows = {k: v for k, v in self._windows.items() if v[1] > now}
            return n + 1


_HIT_SQL = text(
    """
    INSERT INTO rate_limit_counters (key, count, reset_at) VALUES (:key, 1, :reset_at)
    ON CONFLICT (key) DO UPDATE SET
      count = CASE WHEN rate_limit_counters.reset_at <= :now THEN 1
                   ELSE rate_limit_counters.count + 1 END,
      reset_at = CASE WHEN rate_limit_counters.reset_at <= :now THEN excluded.reset_at
                      ELSE rate_limit_counters.reset_at END
    RETURNING count
    """
)
_COUNT_SQL = text("SELECT count FROM rate_limit_counters WHERE key = :key AND reset_at > :now")
_PURGE_SQL = text("DELETE FROM rate_limit_counters WHERE reset_at <= :now")


class DatabaseRateLimiter(RateLimiter):
    """One atomic upsert per attempt, on its own connection and transaction, so a counted
    attempt stays counted even when the request that made it fails."""

    name = "database"

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def count(self, key: str) -> int:
        with self._engine.connect() as conn:
            return int(conn.execute(_COUNT_SQL, {"key": key[:255], "now": _utcnow()}).scalar() or 0)

    def hit(self, key: str, window_seconds: int) -> int:
        now = _utcnow()
        with self._engine.begin() as conn:
            n = conn.execute(
                _HIT_SQL,
                {"key": key[:255], "now": now, "reset_at": now + timedelta(seconds=window_seconds)},
            ).scalar_one()
            if random.random() < 0.01:
                conn.execute(_PURGE_SQL, {"now": now})
        return int(n)


class RedisRateLimiter(RateLimiter):
    """Redis counters with a fallback limiter for when Redis is down. After a Redis error it
    goes straight to the fallback for `retry_after` seconds, so an unreachable Redis costs
    one connect timeout per pause, not one per request."""

    name = "redis"

    def __init__(self, url: str, fallback: RateLimiter, retry_after: float = 30.0) -> None:
        self._redis = Redis.from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5)
        self._fallback = fallback
        self._retry_after = retry_after
        self._down_until = 0.0

    @property
    def active(self) -> str:
        return self._fallback.name if time.monotonic() < self._down_until else self.name

    def _redis_failed(self) -> None:
        if time.monotonic() >= self._down_until:
            logger.warning(
                "Rate limiter: Redis unavailable; counting in %s for %ss.",
                self._fallback.name,
                self._retry_after,
            )
        self._down_until = time.monotonic() + self._retry_after

    def count(self, key: str) -> int:
        if time.monotonic() >= self._down_until:
            try:
                return int(self._redis.get(f"ratelimit:{key}") or 0)
            except RedisError:
                self._redis_failed()
        return self._fallback.count(key)

    def hit(self, key: str, window_seconds: int) -> int:
        if time.monotonic() >= self._down_until:
            try:
                pipe = self._redis.pipeline()
                pipe.incr(f"ratelimit:{key}")
                pipe.expire(f"ratelimit:{key}", window_seconds, nx=True)
                return int(pipe.execute()[0])
            except RedisError:
                self._redis_failed()
        return self._fallback.hit(key, window_seconds)


class FailClosed(RateLimiter):
    """Wraps a limiter so that an error in it refuses the request instead of allowing it."""

    def __init__(self, inner: RateLimiter) -> None:
        self._inner = inner
        self.name = inner.name

    @property
    def active(self) -> str:
        return getattr(self._inner, "active", self._inner.name)

    def count(self, key: str) -> int:
        try:
            return self._inner.count(key)
        except (RedisError, SQLAlchemyError, OSError):
            logger.exception("Rate limiter unavailable; refusing the request.")
            return UNCOUNTABLE

    def hit(self, key: str, window_seconds: int) -> int:
        try:
            return self._inner.hit(key, window_seconds)
        except (RedisError, SQLAlchemyError, OSError):
            logger.exception("Rate limiter unavailable; refusing the request.")
            return UNCOUNTABLE


def _utcnow() -> datetime:
    return datetime.now(UTC)


@lru_cache(maxsize=4)
def get_rate_limiter(backend: str, redis_url: str) -> RateLimiter:
    if backend == "memory":
        return MemoryRateLimiter()
    from app.db.session import engine  # the API's engine; imported late for tests

    database = DatabaseRateLimiter(engine)
    if backend == "database":
        return FailClosed(database)
    return FailClosed(RedisRateLimiter(redis_url, fallback=database))
