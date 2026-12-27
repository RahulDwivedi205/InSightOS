"""Fixed-window attempt counters for sign-in endpoints: Redis in deployments (shared by every
API process), process memory for tests and single-process development."""

import logging
import threading
import time
from functools import lru_cache

from redis import Redis
from redis.exceptions import RedisError

logger = logging.getLogger("insightos.auth")


class RateLimiter:
    def count(self, key: str) -> int:
        raise NotImplementedError

    def hit(self, key: str, window_seconds: int) -> int:
        """Record one attempt; return the attempts in the current window, this one included."""
        raise NotImplementedError


class MemoryRateLimiter(RateLimiter):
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


class RedisRateLimiter(RateLimiter):
    """Fails open (logs, allows) if Redis is down: sign-in stays available, unthrottled."""

    def __init__(self, url: str) -> None:
        self._redis = Redis.from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5)

    def count(self, key: str) -> int:
        try:
            return int(self._redis.get(f"ratelimit:{key}") or 0)
        except RedisError:
            logger.warning("Rate limiter unavailable (Redis); allowing request.")
            return 0

    def hit(self, key: str, window_seconds: int) -> int:
        try:
            pipe = self._redis.pipeline()
            pipe.incr(f"ratelimit:{key}")
            pipe.expire(f"ratelimit:{key}", window_seconds, nx=True)
            return int(pipe.execute()[0])
        except RedisError:
            logger.warning("Rate limiter unavailable (Redis); allowing request.")
            return 0


@lru_cache(maxsize=4)
def get_rate_limiter(backend: str, redis_url: str) -> RateLimiter:
    return RedisRateLimiter(redis_url) if backend == "redis" else MemoryRateLimiter()
