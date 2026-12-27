import csv
import io
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.auth.supabase import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.errors import AppError
from app.db.session import get_db
from app.models import Store
from app.services.metrics.queries import escape_csv_cell, get_kpis, get_timeseries, rank_products

router = APIRouter(tags=["analytics"])


def _validate_date_range(start: date, end: date) -> None:
    if end <= start:
        raise AppError(
            status_code=400,
            code="invalid_date_range",
            message="'end' must be strictly after 'start' (end is exclusive).",
        )


@router.get("/stores/{store_id}/kpis")
def store_kpis(
    store_id: UUID,
    request: Request,
    start: Annotated[date, Query()],
    end: Annotated[date, Query()],
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    category: Annotated[str | None, Query()] = None,
) -> dict:
    _validate_date_range(start, end)
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    store = db.get(Store, store_id)
    assert store is not None
    res = get_kpis(db, store, start, end, category=category)
    res["request_id"] = getattr(request.state, "request_id", "unknown")
    return res


@router.get("/stores/{store_id}/timeseries")
def store_timeseries(
    store_id: UUID,
    request: Request,
    start: Annotated[date, Query()],
    end: Annotated[date, Query()],
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    category: Annotated[str | None, Query()] = None,
) -> dict:
    _validate_date_range(start, end)
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    store = db.get(Store, store_id)
    assert store is not None
    res = get_timeseries(db, store, start, end, category=category)
    res["request_id"] = getattr(request.state, "request_id", "unknown")
    return res


@router.get("/stores/{store_id}/products/rank")
def store_products_rank(
    store_id: UUID,
    request: Request,
    start: Annotated[date, Query()],
    end: Annotated[date, Query()],
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    category: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict:
    _validate_date_range(start, end)
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    store = db.get(Store, store_id)
    assert store is not None
    res = rank_products(db, store, start, end, category=category, limit=limit)
    res["request_id"] = getattr(request.state, "request_id", "unknown")
    return res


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
    store = db.get(Store, store_id)
    assert store is not None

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
