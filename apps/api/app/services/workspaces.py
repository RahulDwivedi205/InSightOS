"""Workspaces and stores: creation, listing, edits (with optimistic locking) and deletion."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth.identity import AuthenticatedUser
from app.auth.tenant import TenantContext
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate
from app.db.session import set_tenant_context
from app.models import Membership, Store, User, Workspace
from app.schemas.workspace import StoreCreate, StoreOut, StoreUpdate, WorkspaceOut
from app.services import audit
from app.services.metrics.aggregator import recompute_daily_metrics


def create_workspace(db: Session, user: AuthenticatedUser, name: str) -> WorkspaceOut:
    if db.get(User, user.user_id) is None:
        db.add(User(id=user.user_id, display_name=user.email))
        db.flush()
    workspace = Workspace(name=name)
    db.add(workspace)
    db.flush()
    set_tenant_context(db, workspace.id)
    db.add(Membership(workspace_id=workspace.id, user_id=user.user_id, role="owner"))
    audit.record(db, workspace.id, user.user_id, "workspace.created", "workspace", workspace.id, {"name": name})
    db.commit()
    db.refresh(workspace)
    return WorkspaceOut(id=workspace.id, name=workspace.name, role="owner", created_at=workspace.created_at)


def list_workspaces(db: Session, user_id: str, page: PageParams) -> tuple[list[WorkspaceOut], str | None]:
    stmt = (
        select(Workspace, Membership.role)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .where(Membership.user_id == user_id, Workspace.deleted_at.is_(None))
    )
    rows, cursor = paginate(
        db, stmt, page, sort=Workspace.created_at, id_col=Workspace.id,
        scalars=False, row_key=lambda r: (r[0].created_at, r[0].id),
    )
    return [WorkspaceOut(id=ws.id, name=ws.name, role=role, created_at=ws.created_at, is_demo=bool(ws.is_demo))
            for ws, role in rows], cursor


def delete_workspace(db: Session, ctx: TenantContext) -> None:
    ws = db.get(Workspace, ctx.workspace_id)
    assert ws is not None
    ws.deleted_at = datetime.now(UTC)
    audit.record(db, ws.id, ctx.user_id, "workspace.deleted", "workspace", ws.id, {"name": ws.name})
    db.commit()


def list_stores(db: Session, workspace_id: UUID, page: PageParams) -> tuple[list[StoreOut], str | None]:
    """Oldest first, so a returning user lands back on their first store."""
    stmt = select(Store).where(Store.workspace_id == workspace_id)
    rows, cursor = paginate(db, stmt, page, sort=Store.created_at, id_col=Store.id, descending=False)
    return [StoreOut.model_validate(s) for s in rows], cursor


def first_store_id(db: Session, workspace_id: UUID) -> UUID | None:
    return db.execute(
        select(Store.id).where(Store.workspace_id == workspace_id).order_by(Store.created_at, Store.id).limit(1)
    ).scalar_one_or_none()


def create_store(db: Session, user_id: str, payload: StoreCreate) -> StoreOut:
    store = Store(
        workspace_id=payload.workspace_id,
        name=payload.name,
        currency=payload.currency,
        timezone=payload.timezone,
        data_version=0,
        version=1,
    )
    db.add(store)
    db.flush()
    audit.record(
        db, payload.workspace_id, user_id, "store.created", "store", store.id,
        {"name": store.name, "currency": store.currency, "timezone": store.timezone},
    )
    db.commit()
    db.refresh(store)
    return StoreOut.model_validate(store)


def get_store(db: Session, store_id: UUID) -> Store:
    store = db.get(Store, store_id)
    if store is None:  # access was verified, so only a concurrent delete gets here
        raise AppError(404, "resource_not_found", "Store not found.")
    return store


def _conflict(store: Store) -> AppError:
    return AppError(
        409,
        "edit_conflict",
        "Someone else changed this store since you opened it. Review the latest version and "
        "make your change again.",
        details={"current": StoreOut.model_validate(store).model_dump(mode="json")},
    )


def update_store(
    db: Session, ctx: TenantContext, store_id: UUID, payload: StoreUpdate, if_match: int | None
) -> StoreOut:
    """Apply an edit only if the store is still at the version the editor read.

    The version check is part of the UPDATE's WHERE clause, so of two editors who read the
    same version, exactly one succeeds and the other gets 409 with the current store."""
    expected = if_match if if_match is not None else payload.version
    if expected is None:
        raise AppError(
            428,
            "precondition_required",
            "Send the store version you are editing (the `version` field or an If-Match header), "
            "so a change made meanwhile by someone else isn't overwritten.",
        )
    store = get_store(db, store_id)
    if store.version != expected:
        raise _conflict(store)

    values: dict = {"version": Store.version + 1, "updated_at": datetime.now(UTC)}
    if payload.name is not None:
        values["name"] = payload.name
    tz_changed = payload.timezone is not None and payload.timezone != store.timezone
    if payload.timezone is not None:
        values["timezone"] = payload.timezone
    if tz_changed and store.data_version > 0:
        values["data_version"] = Store.data_version + 1

    result = db.execute(
        update(Store).where(Store.id == store_id, Store.version == expected).values(**values),
        execution_options={"synchronize_session": False},
    )
    if result.rowcount != 1:
        db.rollback()
        set_tenant_context(db, ctx.workspace_id)
        raise _conflict(get_store(db, store_id))
    db.refresh(store)
    if tz_changed and store.data_version > 0:
        # Daily buckets depend on the reporting timezone.
        recompute_daily_metrics(db, store, store.data_version)
    audit.record(
        db, store.workspace_id, ctx.user_id, "store.updated", "store", store.id,
        {"name": store.name, "timezone": store.timezone, "data_version": store.data_version, "version": store.version},
    )
    db.commit()
    db.refresh(store)
    return StoreOut.model_validate(store)
