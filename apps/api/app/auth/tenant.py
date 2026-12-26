from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.session import set_tenant_context
from app.models import Membership, Store, Workspace

ROLE_RANK: dict[str, int] = {
    "viewer": 1,
    "editor": 2,
    "owner": 3,
}


@dataclass(frozen=True)
class TenantContext:
    user_id: str
    workspace_id: UUID
    role: str
    store_id: UUID | None = None


def _check_role(actual_role: str, min_role: str) -> None:
    if ROLE_RANK.get(actual_role, 0) < ROLE_RANK.get(min_role, 99):
        raise AppError(
            status_code=403,
            code="forbidden",
            message=f"Requires {min_role} role or higher.",
        )


def verify_workspace_access(
    db: Session,
    user_id: str,
    workspace_id: UUID,
    min_role: str = "viewer",
) -> TenantContext:
    """Verify active workspace membership and bind PostgreSQL RLS context."""
    stmt = (
        select(Membership.role)
        .join(Workspace, Workspace.id == Membership.workspace_id)
        .where(
            Membership.workspace_id == workspace_id,
            Membership.user_id == user_id,
            Workspace.deleted_at.is_(None),
        )
    )
    role = db.execute(stmt).scalar_one_or_none()
    if role is None:
        raise AppError(
            status_code=404,
            code="resource_not_found",
            message="Workspace not found.",
        )
    _check_role(role, min_role)
    set_tenant_context(db, workspace_id)
    return TenantContext(user_id=user_id, workspace_id=workspace_id, role=role)


def verify_store_access(
    db: Session,
    user_id: str,
    store_id: UUID,
    min_role: str = "viewer",
) -> TenantContext:
    """Verify store ownership via active workspace membership and bind RLS context."""
    stmt = (
        select(Store.workspace_id, Membership.role)
        .join(Workspace, Workspace.id == Store.workspace_id)
        .join(Membership, Membership.workspace_id == Store.workspace_id)
        .where(
            Store.id == store_id,
            Membership.user_id == user_id,
            Workspace.deleted_at.is_(None),
        )
    )
    row = db.execute(stmt).one_or_none()
    if row is None:
        raise AppError(
            status_code=404,
            code="resource_not_found",
            message="Store not found.",
        )
    workspace_id, role = row
    _check_role(role, min_role)
    set_tenant_context(db, workspace_id)
    return TenantContext(
        user_id=user_id,
        workspace_id=workspace_id,
        role=role,
        store_id=store_id,
    )
