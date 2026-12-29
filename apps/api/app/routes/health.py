import redis
from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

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
    """Check PostgreSQL and Redis connectivity for production readiness probes."""
    request_id = getattr(request.state, "request_id", "unknown")
    checks: dict[str, str] = {"database": "error", "redis": "error"}

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except (SQLAlchemyError, OSError):
        checks["database"] = "error"

    try:
        settings = get_settings()
        r = redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
        if r.ping():
            checks["redis"] = "ok"
    except (redis.RedisError, OSError):
        checks["redis"] = "error"

    try:
        checks["tenant_isolation"] = "bypassed" if role_bypasses_rls() else "ok"
    except (SQLAlchemyError, OSError):
        checks["tenant_isolation"] = "unknown"
    # Outside production a local superuser connection is normal; there it is reported, not fatal.
    required = [k for k in checks if k != "tenant_isolation" or get_settings().api_env == "production"]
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
