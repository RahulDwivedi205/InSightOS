"""Store analytics reads. KPI, time-series and ranking answers are cached by the store's
data_version (app.services.read_cache): ETag/304 for clients, Redis on the server."""

import csv
import io
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.services.metrics.queries import escape_csv_cell, get_kpis, get_timeseries, rank_products
from app.services.read_cache import cached_read
from app.services.workspaces import get_store

router = APIRouter(tags=["analytics"])

CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
Db = Annotated[Session, Depends(get_db)]
LiveSettings = Annotated[Settings, Depends(get_settings)]
Start = Annotated[date, Query(description="First day, inclusive.")]
End = Annotated[date, Query(description="Day after the last, exclusive.")]
Category = Annotated[str | None, Query(max_length=128)]


def _validate_date_range(start: date, end: date) -> None:
    if end <= start:
        raise AppError(
            status_code=400,
            code="invalid_date_range",
            message="'end' must be strictly after 'start' (end is exclusive).",
        )


@router.get("/stores/{store_id}/kpis")
def store_kpis(
    store_id: UUID, request: Request, start: Start, end: End, user: CurrentUser, db: Db,
    settings: LiveSettings, category: Category = None,
) -> Response:
    _validate_date_range(start, end)
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    store = get_store(db, store_id)
    params = {"start": start, "end": end, "category": category}
    return cached_read(request, settings, store, "kpis", params,
                       lambda: get_kpis(db, store, start, end, category=category))


@router.get("/stores/{store_id}/timeseries")
def store_timeseries(
    store_id: UUID, request: Request, start: Start, end: End, user: CurrentUser, db: Db,
    settings: LiveSettings, category: Category = None,
) -> Response:
    _validate_date_range(start, end)
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    store = get_store(db, store_id)
    params = {"start": start, "end": end, "category": category}
    return cached_read(request, settings, store, "timeseries", params,
                       lambda: get_timeseries(db, store, start, end, category=category))


@router.get("/stores/{store_id}/products/rank")
def store_products_rank(
    store_id: UUID, request: Request, start: Start, end: End, user: CurrentUser, db: Db,
    settings: LiveSettings, category: Category = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Response:
    _validate_date_range(start, end)
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    store = get_store(db, store_id)
    params = {"start": start, "end": end, "category": category, "limit": limit}
    return cached_read(request, settings, store, "products_rank", params,
                       lambda: rank_products(db, store, start, end, category=category, limit=limit))


@router.get("/stores/{store_id}/exports")
def export_store_metrics_csv(
    store_id: UUID,
    start: Annotated[date, Query()],
    end: Annotated[date, Query()],
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    category: Annotated[str | None, Query()] = None,
) -> Response:
    _validate_date_range(start, end)
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    store = get_store(db, store_id)

    ts = get_timeseries(db, store, start, end, category=category)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["store_name", escape_csv_cell(store.name)])
    writer.writerow(["currency", store.currency])
    writer.writerow(["timezone", store.timezone])
    writer.writerow(["start_inclusive", start.isoformat()])
    writer.writerow(["end_exclusive", end.isoformat()])
    writer.writerow(["data_version", store.data_version])
    writer.writerow([])
    writer.writerow(
        [
            "date",
            "gross_sales_minor",
            "discount_minor",
            "refunded_minor",
            "net_sales_minor",
            "orders",
            "units",
            "aov_minor",
            "coverage_status",
        ]
    )
    for pt in ts["points"]:
        writer.writerow(
            [
                escape_csv_cell(pt["date"]),
                pt["gross_sales_minor"],
                pt["discount_minor"],
                pt["refunded_minor"],
                pt["net_sales_minor"],
                pt["orders"],
                pt["units"],
                pt["aov_minor"] if pt["aov_minor"] is not None else "",
                escape_csv_cell(pt["coverage_status"]),
            ]
        )

    filename = f"insightos_{store.id}_{start.isoformat()}_{end.isoformat()}.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
