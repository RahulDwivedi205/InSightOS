from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.supabase import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.errors import AppError
from app.db.session import get_db
from app.models import Forecast, ModelRun, Store
from app.services.forecasts.engine import generate_forecast_run

router = APIRouter(tags=["forecasts"])


class ForecastRunCreate(BaseModel):
    horizon_days: int = Field(default=14)
    scope_type: str = Field(default="store", pattern="^(store|category|sku)$")
    scope_key: str = Field(default="all", min_length=1, max_length=128)


@router.post("/stores/{store_id}/forecast-runs", status_code=status.HTTP_201_CREATED)
def create_forecast_run(
    store_id: UUID,
    payload: ForecastRunCreate,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    if payload.horizon_days not in (7, 14, 30):
        raise AppError(
            status_code=422,
            code="invalid_horizon",
            message="Forecast horizon must be 7, 14, or 30 days.",
        )

    verify_store_access(db, user.user_id, store_id, min_role="editor")
    store = db.get(Store, store_id)
    assert store is not None

    run = generate_forecast_run(
        db=db,
        store=store,
        horizon_days=payload.horizon_days,
        scope_type=payload.scope_type,
        scope_key=payload.scope_key,
    )
    points = (
        db.execute(
            select(Forecast)
            .where(Forecast.run_id == run.id)
            .order_by(Forecast.forecast_date.asc())
        )
        .scalars()
        .all()
    )

    return {
        "run_id": str(run.id),
        "algorithm": run.algorithm,
        "version": run.version,
        "cutoff_date": run.cutoff_date.isoformat(),
        "data_version": run.data_version,
        "metrics": run.metrics,
        "points": [
            {
                "forecast_date": p.forecast_date.isoformat(),
                "point_units": p.point_units,
                "lower_units": p.lower_units,
                "upper_units": p.upper_units,
            }
            for p in points
        ],
    }


@router.get("/stores/{store_id}/forecasts")
def get_latest_forecast(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    scope_type: Annotated[str, Query(pattern="^(store|category|sku)$")] = "store",
    scope_key: Annotated[str, Query()] = "all",
) -> dict:
    verify_store_access(db, user.user_id, store_id, min_role="viewer")

    runs = (
        db.execute(
            select(ModelRun)
            .where(
                ModelRun.store_id == store_id,
                ModelRun.task == "demand_forecast",
                ModelRun.status == "succeeded",
            )
            .order_by(ModelRun.created_at.desc())
        )
        .scalars()
        .all()
    )

    for run in runs:
        points = (
            db.execute(
                select(Forecast)
                .where(
                    Forecast.run_id == run.id,
                    Forecast.scope_type == scope_type,
                    Forecast.scope_key == scope_key,
                )
                .order_by(Forecast.forecast_date.asc())
            )
            .scalars()
            .all()
        )
        if points or run.algorithm == "insufficient_data":
            return {
                "run_id": str(run.id),
                "algorithm": run.algorithm,
                "version": run.version,
                "cutoff_date": run.cutoff_date.isoformat(),
                "data_version": run.data_version,
                "metrics": run.metrics,
                "points": [
                    {
                        "forecast_date": p.forecast_date.isoformat(),
                        "point_units": p.point_units,
                        "lower_units": p.lower_units,
                        "upper_units": p.upper_units,
                    }
                    for p in points
                ],
            }

    return {
        "run_id": None,
        "algorithm": None,
        "metrics": {},
        "points": [],
    }
