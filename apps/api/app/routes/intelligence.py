"""Customer intelligence, inventory, insights and model performance for a store."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.jobs.service import request_job
from app.ml.customers import SEGMENTS
from app.ml.inventory import STATUS_ORDER
from app.services import insights, intelligence
from app.services.read_cache import cached_read
from app.services.workspaces import get_store

router = APIRouter(tags=["intelligence"])

CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
Db = Annotated[Session, Depends(get_db)]
LiveSettings = Annotated[Settings, Depends(get_settings)]
SEGMENT_PATTERN = "^(" + "|".join(SEGMENTS) + ")$"
INVENTORY_PATTERN = "^(" + "|".join(STATUS_ORDER) + ")$"


def _store(db: Session, user: AuthenticatedUser, store_id: UUID, role: str = "viewer"):
    ctx = verify_store_access(db, user.user_id, store_id, min_role=role)
    return ctx, get_store(db, store_id)


@router.get("/stores/{store_id}/customer-segments")
def customer_segments(store_id: UUID, user: CurrentUser, db: Db) -> dict:
    """RFM segments (rules, with K-Means comparison) and the churn model's evaluation."""
    _, store = _store(db, user, store_id)
    return intelligence.customer_segments(db, store)


@router.get("/stores/{store_id}/customer-scores")
def customer_scores(
    store_id: UUID, user: CurrentUser, db: Db,
    segment: Annotated[str | None, Query(pattern=SEGMENT_PATTERN)] = None,
    sort: Annotated[str, Query(pattern="^(churn|monetary|recency|frequency)$")] = "churn",
    min_churn: Annotated[float | None, Query(ge=0, le=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25, offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """Customers with their segment, RFM code, churn probability and risk factors."""
    _, store = _store(db, user, store_id)
    return intelligence.customer_scores(db, store, segment, sort, limit, offset, min_churn)


@router.post("/stores/{store_id}/customer-model-runs", status_code=status.HTTP_202_ACCEPTED)
def run_customer_models(store_id: UUID, user: CurrentUser, db: Db, settings: LiveSettings) -> dict:
    """Retrain segmentation, churn and basket models on the current data (also runs after each import)."""
    ctx, _ = _store(db, user, store_id, role="editor")
    return request_job(db, settings, workspace_id=ctx.workspace_id, store_id=store_id,
                       job_type="customers.refresh", match={}, extra={"requested_by": user.user_id})


@router.get("/stores/{store_id}/basket-rules")
def basket_rules(
    store_id: UUID, user: CurrentUser, db: Db,
    sku: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict:
    """Products bought together: support, confidence, lift and significance per pair."""
    _, store = _store(db, user, store_id)
    return intelligence.basket_rules(db, store, sku, limit)


@router.get("/stores/{store_id}/inventory")
def inventory(
    store_id: UUID, request: Request, user: CurrentUser, db: Db, settings: LiveSettings,
    status_filter: Annotated[str | None, Query(alias="status", pattern=INVENTORY_PATTERN)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100, offset: Annotated[int, Query(ge=0)] = 0,
) -> Response:
    """Days of cover, safety stock, reorder points and suggested order quantities per product."""
    _, store = _store(db, user, store_id)

    def compute() -> dict:
        body = intelligence.inventory(db, store)
        items = body.get("items", [])
        if status_filter:
            items = [i for i in items if i["status"] == status_filter]
        return {**body, "total": len(items), "offset": offset, "limit": limit, "items": items[offset:offset + limit]}

    return cached_read(request, settings, store, "inventory",
                       {"status": status_filter, "limit": limit, "offset": offset}, compute)


@router.get("/stores/{store_id}/insights")
def store_insights(store_id: UUID, user: CurrentUser, db: Db) -> dict:
    """Ranked findings from the store's own data, each with its figures and where to see them."""
    _, store = _store(db, user, store_id)
    return insights.build_insights(db, store)


@router.get("/stores/{store_id}/model-performance")
def model_performance(store_id: UUID, user: CurrentUser, db: Db) -> dict:
    """Every model's stored evaluation for this store (forecasting, anomalies, segments, churn, basket)."""
    _, store = _store(db, user, store_id)
    return intelligence.model_performance(db, store)
