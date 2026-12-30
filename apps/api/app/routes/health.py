import redis
from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.auth.ratelimit import get_rate_limiter
from app.core.config import get_settings
from app.db.rls_guard import role_bypasses_rls
from app.db.session import engine

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check(request: Request) -> dict[str, str]:
    request_id = getattr(request.state, "request_id", "unknown")
    return {
        "status": "ok",
        "service": "insightos-api",
        "request_id": request_id,
    }


@router.get("/ready")
async def readiness_check(request: Request) -> JSONResponse:
    """Check PostgreSQL and Redis connectivity for production readiness probes. Redis is
    required only when jobs go through its queue."""
    request_id = getattr(request.state, "request_id", "unknown")
    checks: dict[str, str] = {"database": "error", "redis": "error"}
    settings = get_settings()

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except (SQLAlchemyError, OSError):
        checks["database"] = "error"

    try:
        r = redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
        if r.ping():
            checks["redis"] = "ok"
    except (redis.RedisError, OSError):
        checks["redis"] = "error"

    try:
        checks["tenant_isolation"] = "bypassed" if role_bypasses_rls() else "ok"
    except (SQLAlchemyError, OSError):
        checks["tenant_isolation"] = "unknown"

    limiter = get_rate_limiter(settings.auth_rate_limit_backend, settings.redis_url)
    # Where rate-limit counters live right now: redis, or database while Redis is unreachable.
    checks["rate_limits"] = (
        "database" if checks["redis"] != "ok" and limiter.name == "redis" else getattr(limiter, "active", limiter.name)
    )
    # Redis carries the job queue only when jobs are queued; with JOBS_INLINE (Vercel) it is an
    # accelerator: rate limits fall back to Postgres and the read cache to process memory.
    optional = {"tenant_isolation"} if settings.api_env != "production" else set()
    if settings.jobs_inline:
        optional.add("redis")
    required = [k for k in ("database", "redis", "tenant_isolation") if k not in optional]
    healthy = all(checks[k] == "ok" for k in required)
    code = status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(
        status_code=code,
        content={
            "status": "ready" if healthy else "degraded",
            "checks": checks,
            "request_id": request_id,
        },
    )
