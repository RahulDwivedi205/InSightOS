"""Store analytics reads. KPI, time-series and ranking answers are cached by the store's
data_version (app.services.read_cache): ETag/304 for clients, Redis on the server."""

import csv
import io
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.services.analytics import sections
from app.services.metrics.queries import (
    escape_csv_cell,
    get_data_range,
    get_kpis,
    get_timeseries,
    rank_products,
)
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


@router.get("/stores/{store_id}/data-range")
def store_data_range(store_id: UUID, request: Request, user: CurrentUser, db: Db, settings: LiveSettings) -> Response:
    """The first and last days with eligible orders (store-local dates), or nulls before any."""
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    store = get_store(db, store_id)
    return cached_read(request, settings, store, "data_range", {}, lambda: get_data_range(db, store))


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


# ---------------------------------------------------------------- business analytics ---------

Section = Annotated[str, Path(pattern="^(overview|revenue|customers|products|orders)$")]
Compare = Annotated[str, Query(pattern="^(previous|yoy|none)$")]
Granularity = Annotated[str, Query(pattern="^(day|week|month)$")]
Region = Annotated[str | None, Query(max_length=64)]


def _latest_segmentation_id(db: Session, store) -> str | None:
    from app.services.analytics.sections import _latest_run

    run = _latest_run(db, store, "customer_segmentation")
    return str(run.id) if run else None


@router.get("/stores/{store_id}/analytics/{section}")
def store_analytics(
    store_id: UUID, section: Section, request: Request, start: Start, end: End, user: CurrentUser, db: Db,
    settings: LiveSettings, category: Category = None, region: Region = None, compare: Compare = "previous",
    granularity: Granularity = "day", sort: Annotated[str, Query(max_length=32)] = "net_sales",
    descending: bool = True, limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0, search: Annotated[str | None, Query(max_length=100)] = None,
) -> Response:
    """Business analytics for one period with an optional comparison (previous period or the
    same dates a year earlier) and category/region filters. Formulas: docs/metric-dictionary.md."""
    _validate_date_range(start, end)
    if (end - start).days > 1100:
        raise AppError(400, "invalid_date_range", "Pick a period of at most three years.")
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    store = get_store(db, store_id)
    params = {"start": start, "end": end, "category": category, "region": region, "compare": compare,
              "granularity": granularity, "sort": sort, "descending": descending, "limit": limit,
              "offset": offset, "search": search}
    if section == "customers":  # segments come from a model run, which changes without an import
        params["segmentation"] = _latest_segmentation_id(db, store)
    return cached_read(
        request, settings, store, f"analytics_{section}", params,
        lambda: sections.build(db, store, section, start, end, category, region, compare, granularity,
                               sort, descending, limit, offset, search),
    )


EXPORTABLE = {
    "products": ("table.items", ["sku", "name", "category", "net_sales_minor", "gross_sales_minor", "refunded_minor",
                                 "units", "orders", "returned_units", "return_rate", "share_of_net",
                                 "gross_profit_minor", "gross_margin", "previous_net_sales_minor", "growth_pct",
                                 "stock_on_hand"]),
    "revenue": ("series", ["period_start", "gross_sales_minor", "discount_minor", "refunded_minor",
                           "net_sales_minor", "orders", "units", "aov_minor", "new_customers",
                           "gross_profit_minor"]),
    "categories": ("by_category", ["category", "net_sales_minor", "share_of_net", "orders", "units", "refund_rate",
                                   "return_rate", "gross_margin", "previous_net_sales_minor", "growth_pct"]),
    "regions": ("regions", ["region", "net_sales_minor", "share_of_net", "orders", "customers", "aov_minor",
                            "cancellation_rate", "refund_rate"]),
}


@router.get("/stores/{store_id}/analytics-exports/{table}")
def export_analytics_csv(
    store_id: UUID, table: Annotated[str, Path(pattern="^(products|revenue|categories|regions)$")],
    start: Start, end: End, user: CurrentUser, db: Db, category: Category = None, region: Region = None,
    compare: Compare = "previous", granularity: Granularity = "day",
) -> Response:
    """One analytics table as CSV, computed exactly as the screen shows it (all rows)."""
    _validate_date_range(start, end)
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    store = get_store(db, store_id)
    path, columns = EXPORTABLE[table]
    section = {"products": "products", "revenue": "revenue", "categories": "revenue", "regions": "orders"}[table]
    body = sections.build(db, store, section, start, end, category, region, compare, granularity,
                          limit=100_000 if table == "products" else 25)
    rows: list = body
    for part in path.split("."):
        rows = rows[part]  # type: ignore[index]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["store_name", escape_csv_cell(store.name)])
    writer.writerow(["currency", store.currency])
    writer.writerow(["start_inclusive", start.isoformat()])
    writer.writerow(["end_exclusive", end.isoformat()])
    writer.writerow(["category", escape_csv_cell(category or "all")])
    writer.writerow(["region", escape_csv_cell(region or "all")])
    writer.writerow(["data_version", store.data_version])
    writer.writerow([])
    writer.writerow(columns)
    for row in rows:
        writer.writerow(["" if row.get(c) is None else escape_csv_cell(row[c]) for c in columns])
    filename = f"insightos_{table}_{start.isoformat()}_{end.isoformat()}.csv"
    return Response(content=buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
