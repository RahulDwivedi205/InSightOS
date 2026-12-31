"""Reading stored forecasts."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Forecast, ModelRun

EMPTY = {"run_id": None, "algorithm": None, "metrics": {}, "points": []}


def latest_forecast(db: Session, store_id: UUID, scope_type: str, scope_key: str) -> dict:
    """The newest successful run with points for this scope (or a run that found too little
    data for exactly this scope), with its points in date order."""
    runs = db.execute(
        select(ModelRun)
        .where(
            ModelRun.store_id == store_id,
            ModelRun.task == "demand_forecast",
            ModelRun.status == "succeeded",
        )
        .order_by(ModelRun.created_at.desc())
    ).scalars()

    for run in runs:
        points = db.execute(
            select(Forecast)
            .where(Forecast.run_id == run.id, Forecast.scope_type == scope_type, Forecast.scope_key == scope_key)
            .order_by(Forecast.forecast_date.asc())
        ).scalars().all()
        metrics = run.metrics or {}
        same_scope = metrics.get("scope_type") == scope_type and metrics.get("scope_key") == scope_key
        if points or (run.algorithm == "insufficient_data" and same_scope):
            return {
                "run_id": str(run.id),
                "algorithm": run.algorithm,
                "version": run.version,
                "cutoff_date": run.cutoff_date.isoformat(),
                "created_at": run.created_at.isoformat() if run.created_at else None,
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
    return dict(EMPTY)
