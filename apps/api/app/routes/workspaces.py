from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access, verify_workspace_access
from app.db.session import get_db, set_tenant_context
from app.models import AuditEvent, Membership, Store, User, Workspace
from app.schemas.workspace import StoreCreate, StoreOut, WorkspaceCreate, WorkspaceOut

router = APIRouter(tags=["workspaces"])


@router.post("/workspaces", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
def create_workspace(
    payload: WorkspaceCreate,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> WorkspaceOut:
    db_user = db.get(User, user.user_id)
    if db_user is None:
        db_user = User(id=user.user_id, display_name=user.email)
        db.add(db_user)
        db.flush()

    workspace = Workspace(name=payload.name.strip())
    db.add(workspace)
    db.flush()

    set_tenant_context(db, workspace.id)

    membership = Membership(
        workspace_id=workspace.id,
        user_id=user.user_id,
        role="owner",
    )
    db.add(membership)
    db.add(
        AuditEvent(
            workspace_id=workspace.id,
            actor_id=user.user_id,
            action="workspace.created",
            target_type="workspace",
            target_id=str(workspace.id),
            metadata_json={"name": workspace.name},
        )
    )
    db.commit()
    db.refresh(workspace)

    return WorkspaceOut(
        id=workspace.id,
        name=workspace.name,
        role="owner",
        created_at=workspace.created_at,
    )


@router.get("/workspaces", response_model=list[WorkspaceOut])
def list_workspaces(
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[WorkspaceOut]:
    stmt = (
        select(Workspace, Membership.role)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .where(
            Membership.user_id == user.user_id,
            Workspace.deleted_at.is_(None),
        )
        .order_by(Workspace.created_at.desc())
    )
    rows = db.execute(stmt).all()
    return [
        WorkspaceOut(id=ws.id, name=ws.name, role=role, created_at=ws.created_at)
        for ws, role in rows
    ]


@router.get("/workspaces/{workspace_id}/stores", response_model=list[StoreOut])
def list_stores(
    workspace_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[StoreOut]:
    """The workspace's stores, oldest first, so a returning user lands back on their store."""
    verify_workspace_access(db, user.user_id, workspace_id, min_role="viewer")
    stores = db.execute(
        select(Store).where(Store.workspace_id == workspace_id).order_by(Store.created_at)
    ).scalars()
    return [StoreOut.model_validate(s) for s in stores]


@router.post("/stores", response_model=StoreOut, status_code=status.HTTP_201_CREATED)
def create_store(
    payload: StoreCreate,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> StoreOut:
    verify_workspace_access(db, user.user_id, payload.workspace_id, min_role="editor")

    store = Store(
        workspace_id=payload.workspace_id,
        name=payload.name.strip(),
        currency=payload.currency,
        timezone=payload.timezone,
        data_version=0,
    )
    db.add(store)
    db.flush()

    db.add(
        AuditEvent(
            workspace_id=payload.workspace_id,
            actor_id=user.user_id,
            action="store.created",
            target_type="store",
            target_id=str(store.id),
            metadata_json={
                "name": store.name,
                "currency": store.currency,
                "timezone": store.timezone,
            },
        )
    )
    db.commit()
    db.refresh(store)
    return StoreOut.model_validate(store)


@router.get("/stores/{store_id}", response_model=StoreOut)
def get_store(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> StoreOut:
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    store = db.get(Store, store_id)
    assert store is not None
    return StoreOut.model_validate(store)
