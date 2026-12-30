from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.jobs.service import request_job
from app.services.forecasts.service import latest_forecast

router = APIRouter(tags=["forecasts"])


class ForecastRunCreate(BaseModel):
    horizon_days: int = Field(default=14)
    scope_type: str = Field(default="store", pattern="^(store|category|sku)$")
    scope_key: str = Field(default="all", min_length=1, max_length=128)


@router.post("/stores/{store_id}/forecast-runs", status_code=status.HTTP_202_ACCEPTED)
def create_forecast_run(
    store_id: UUID,
    payload: ForecastRunCreate,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Queue forecast training/refresh. Poll GET /jobs/{id}; on success the result holds
    run_id and GET /stores/{id}/forecasts returns the new forecast."""
    if payload.horizon_days not in (7, 14, 30):
        raise AppError(
            status_code=422,
            code="invalid_horizon",
            message="Forecast horizon must be 7, 14, or 30 days.",
        )

    ctx = verify_store_access(db, user.user_id, store_id, min_role="editor")
    job_payload = {
        "horizon_days": payload.horizon_days,
        "scope_type": payload.scope_type,
        "scope_key": payload.scope_key,
    }
    return request_job(
        db, settings, workspace_id=ctx.workspace_id, store_id=store_id, job_type="forecast.run",
        match=job_payload, extra={"requested_by": user.user_id},
    )


@router.get("/stores/{store_id}/forecasts")
def get_latest_forecast(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    scope_type: Annotated[str, Query(pattern="^(store|category|sku)$")] = "store",
    scope_key: Annotated[str, Query()] = "all",
) -> dict:
    verify_store_access(db, user.user_id, store_id, min_role="viewer")

    return latest_forecast(db, store_id, scope_type, scope_key)
