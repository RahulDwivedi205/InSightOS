"""Cached analytics reads.

Analytics answers (KPIs, time series, product rankings) depend only on the store's
aggregates, and every change to those bumps `stores.data_version`. So each answer is cached
under a key holding the data_version and the query: a new import, deleted import or timezone
change makes the old entries unreachable, with no invalidation step to forget.

Two layers:
  - HTTP: an ETag of (store, data_version, query). A client that sends it back as
    If-None-Match gets 304 Not Modified without the query running at all.
  - Server: the JSON answer in Redis (shared by every API process), or in process memory
    while Redis is unavailable. `X-Cache: HIT|MISS` says which happened.
"""

import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from functools import lru_cache
from typing import Any

from fastapi import Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from redis import Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.http import etag_for, not_modified
from app.models import Store

logger = logging.getLogger("insightos.cache")

# Bumped whenever a cached answer's shape changes, so entries and ETags written by an older
# release are never served by a newer one (the data_version alone would still match).
SCHEMA_VERSION = 2


class _MemoryCache:
    def __init__(self, max_entries: int = 512) -> None:
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._max = max_entries

    def get(self, key: str) -> str | None:
        with self._lock:
            hit = self._entries.get(key)
            if hit is None:
                return None
            if hit[0] <= time.monotonic():
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return hit[1]

    def set(self, key: str, value: str, ttl: int) -> None:
        with self._lock:
            self._entries[key] = (time.monotonic() + ttl, value)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)


class ReadCache:
    """Redis with an in-memory fallback; after a Redis error, Redis is skipped for 30 s."""

    def __init__(self, redis_url: str) -> None:
        self._redis = Redis.from_url(redis_url, socket_timeout=0.5, socket_connect_timeout=0.5)
        self._memory = _MemoryCache()
        self._down_until = 0.0

    def _redis_ok(self) -> bool:
        return time.monotonic() >= self._down_until

    def _redis_failed(self) -> None:
        if self._redis_ok():
            logger.warning("Read cache: Redis unavailable; caching in process memory for 30s.")
        self._down_until = time.monotonic() + 30

    def get(self, key: str) -> str | None:
        if self._redis_ok():
            try:
                raw = self._redis.get(key)
                return raw.decode() if raw is not None else None
            except RedisError:
                self._redis_failed()
        return self._memory.get(key)

    def set(self, key: str, value: str, ttl: int) -> None:
        if self._redis_ok():
            try:
                self._redis.set(key, value, ex=ttl)
                return
            except RedisError:
                self._redis_failed()
        self._memory.set(key, value, ttl)


@lru_cache(maxsize=2)
def get_read_cache(redis_url: str) -> ReadCache:
    return ReadCache(redis_url)


def _fingerprint(params: dict[str, Any]) -> str:
    canonical = json.dumps({k: v for k, v in sorted(params.items()) if v is not None}, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def cached_read(
    request: Request,
    settings: Settings,
    store: Store,
    endpoint: str,
    params: dict[str, Any],
    compute: Callable[[], dict],
) -> Response:
    """Answer a store analytics read from cache when possible (see module docstring)."""
    fingerprint = _fingerprint(params)
    etag = etag_for(endpoint, SCHEMA_VERSION, store.id, store.data_version, fingerprint)
    headers = {"ETag": etag, "Cache-Control": "private, max-age=60"}
    request_id = getattr(request.state, "request_id", "unknown")
    if not_modified(request, etag):
        return Response(status_code=304, headers={**headers, "X-Cache": "HIT"})

    ttl = settings.read_cache_ttl_seconds
    key = f"read:v{SCHEMA_VERSION}:{store.id}:{store.data_version}:{endpoint}:{fingerprint}"
    cache = get_read_cache(settings.redis_url) if ttl > 0 else None
    raw = cache.get(key) if cache else None
    if raw is not None:
        body, state = json.loads(raw), "HIT"
    else:
        body, state = jsonable_encoder(compute()), "MISS"
        if cache:
            cache.set(key, json.dumps(body, default=str), ttl)
    return JSONResponse({**body, "request_id": request_id}, headers={**headers, "X-Cache": state})
