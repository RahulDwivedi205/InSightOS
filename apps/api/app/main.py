import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.auth.tokens import MIN_SECRET_BYTES
from app.core.config import get_settings
from app.core.errors import AppError, app_error_handler
from app.db.rls_guard import role_bypasses_rls
from app.routes.analyst import router as analyst_router
from app.routes.analytics import router as analytics_router
from app.routes.anomalies import router as anomalies_router
from app.routes.auth import router as auth_router
from app.routes.forecasts import router as forecasts_router
from app.routes.health import router as health_router
from app.routes.imports import router as imports_router
from app.routes.internal import router as internal_router
from app.routes.jobs import router as jobs_router
from app.routes.settings import router as settings_router
from app.routes.workspaces import router as workspaces_router

logger = logging.getLogger("insightos.api")


def create_app() -> FastAPI:
    settings = get_settings()
    if settings.vercel:
        # No worker and no shared disk on Vercel: queued jobs would never run.
        if not settings.jobs_inline:
            raise RuntimeError("On Vercel JOBS_INLINE must be true: there is no worker to run queued jobs.")
        if settings.storage_backend != "database":
            raise RuntimeError("On Vercel STORAGE_BACKEND must be 'database': functions share no disk.")
    elif settings.api_env == "production" and settings.jobs_inline:
        raise RuntimeError("JOBS_INLINE must be false in production: jobs belong on the worker.")
    if settings.api_env == "production" and len(settings.auth_jwt_secret.encode()) < MIN_SECRET_BYTES:
        raise RuntimeError(f"AUTH_JWT_SECRET must be set to at least {MIN_SECRET_BYTES} random bytes in production.")
    if settings.email_backend == "resend" and not settings.resend_api_key:
        raise RuntimeError("EMAIL_BACKEND=resend needs RESEND_API_KEY.")
    if settings.email_backend not in ("console", "resend"):
        raise RuntimeError("EMAIL_BACKEND must be 'console' or 'resend'.")
    if settings.storage_backend not in ("local", "database"):
        raise RuntimeError("STORAGE_BACKEND must be 'local' or 'database'.")
    if settings.api_env == "production" and settings.email_backend != "resend":
        logger.warning("EMAIL_BACKEND is not 'resend': password reset and verification emails are not sent.")
    app = FastAPI(
        title="InsightOS API",
        version="0.2.0",
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs" if settings.api_env != "production" else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
    )

    enforce_rls_role = settings.api_env == "production"

    @app.middleware("http")
    async def attach_request_id_and_security_headers(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4().hex[:12]}"
        request.state.request_id = request_id
        start = time.perf_counter()
        if enforce_rls_role and not request.url.path.endswith(("/health", "/ready")):
            try:
                bypass = await run_in_threadpool(role_bypasses_rls)
            except Exception:  # noqa: BLE001 - database down: let the request fail on its own
                bypass = False
            if bypass:
                logger.error("tenant_isolation_off: the database role bypasses row-level security")
                return JSONResponse(
                    status_code=503,
                    content={"code": "tenant_isolation_off", "request_id": request_id,
                             "message": "The API is misconfigured: its database role bypasses tenant "
                                        "isolation. Connect it as the app role (python -m app.predeploy)."},
                )
        response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

        logger.info(
            "http_request method=%s path=%s status=%s duration_ms=%s request_id=%s",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            request_id,
        )
        return response

    app.add_exception_handler(AppError, app_error_handler)
    app.include_router(health_router, prefix="/api/v1")
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(workspaces_router, prefix="/api/v1")
    app.include_router(imports_router, prefix="/api/v1")
    app.include_router(jobs_router, prefix="/api/v1")
    app.include_router(analytics_router, prefix="/api/v1")
    app.include_router(forecasts_router, prefix="/api/v1")
    app.include_router(anomalies_router, prefix="/api/v1")
    app.include_router(analyst_router, prefix="/api/v1")
    app.include_router(settings_router, prefix="/api/v1")
    app.include_router(internal_router, prefix="/api/v1")

    return app


app = create_app()
