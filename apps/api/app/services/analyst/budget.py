"""Monthly spending cap for the AI analyst (PRD §16: capped LLM usage, cost per answer).

Spend is estimated from the token counts each API response reports and summed per calendar month
(UTC) in Redis, so every API process sees the same total. Without Redis it falls back to this
process's memory, which undercounts across processes but never blocks answers.
"""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime

from redis import Redis
from redis.exceptions import RedisError

from app.core.config import Settings

logger = logging.getLogger("insightos.analyst")

_memory: dict[str, float] = {}
_lock = threading.Lock()
_KEY_TTL_SECONDS = 40 * 24 * 3600


def _month_key(now: datetime | None = None) -> str:
    return f"analyst:spend_usd:{(now or datetime.now(UTC)).strftime('%Y-%m')}"


def cost_usd(settings: Settings, input_tokens: int, output_tokens: int) -> float:
    return (
        input_tokens * settings.analyst_input_usd_per_mtok
        + output_tokens * settings.analyst_output_usd_per_mtok
    ) / 1_000_000


def _redis(settings: Settings) -> Redis:
    return Redis.from_url(settings.redis_url, socket_timeout=0.5, socket_connect_timeout=0.5)


def spent_this_month(settings: Settings) -> float:
    key = _month_key()
    try:
        raw = _redis(settings).get(key)
        return float(raw) if raw is not None else 0.0
    except (RedisError, OSError, ValueError):
        with _lock:
            return _memory.get(key, 0.0)


def within_budget(settings: Settings) -> bool:
    if settings.analyst_monthly_budget_usd <= 0:
        return True
    return spent_this_month(settings) < settings.analyst_monthly_budget_usd


def record_spend(settings: Settings, amount_usd: float) -> None:
    if amount_usd <= 0:
        return
    key = _month_key()
    try:
        client = _redis(settings)
        client.incrbyfloat(key, amount_usd)
        client.expire(key, _KEY_TTL_SECONDS)
    except (RedisError, OSError):
        with _lock:
            _memory[key] = _memory.get(key, 0.0) + amount_usd
