"""Workspace members and invitations.

Owners invite people by email as editor or viewer. The invitation's token goes in the email
(and, for owners whose deployment sends no email, in the link the API returns to them); only
its SHA-256 is stored. Accepting needs an account with the invited address. Owners can change
roles and remove members; anyone can leave. A workspace always keeps at least one owner.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth.identity import AuthenticatedUser
from app.auth.tenant import TenantContext
from app.core.config import Settings
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate
from app.db.session import set_tenant_context
from app.models import Invitation, Membership, User, Workspace
from app.schemas.workspace import (
    InvitationAccepted,
    InvitationCreate,
    InvitationOut,
    MemberOut,
    WorkspaceOut,
)
from app.services import audit
from app.services.email import invitation_message, send_email
from app.services.workspaces import first_store_id

INVITATION_LIFETIME = timedelta(days=7)
_NOT_FOR_YOU = AppError(
    404,
    "invitation_not_found",
    "This invitation link isn't valid for the account you're signed in with. Log in with the "
    "email address it was sent to.",
)


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # SQLite returns naive UTC


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _status(inv: Invitation) -> str:
    if inv.accepted_at:
        return "accepted"
    if inv.revoked_at:
        return "revoked"
    return "expired" if _aware(inv.expires_at) <= _now() else "pending"


def _out(inv: Invitation, accept_url: str | None = None) -> InvitationOut:
    return InvitationOut(
        id=inv.id,
        workspace_id=inv.workspace_id,
        email=inv.email,
        role=inv.role,
        status=_status(inv),
        expires_at=inv.expires_at,
        created_at=inv.created_at,
        accept_url=accept_url,
    )


# --- members -----------------------------------------------------------------------------


def list_members(db: Session, workspace_id: UUID, page: PageParams) -> tuple[list[MemberOut], str | None]:
    stmt = (
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == workspace_id)
    )
    rows, cursor = paginate(
        db, stmt, page, sort=Membership.created_at, id_col=Membership.user_id, descending=False,
        scalars=False, row_key=lambda r: (r[0].created_at, r[0].user_id),
    )
    return [
        MemberOut(user_id=u.id, email=u.email, display_name=u.display_name, role=m.role, joined_at=m.created_at)
        for m, u in rows
    ], cursor


def _membership(db: Session, workspace_id: UUID, user_id: str) -> Membership:
    member = db.get(Membership, (workspace_id, user_id))
    if member is None:
        raise AppError(404, "resource_not_found", "Member not found.")
    return member


def _owner_count(db: Session, workspace_id: UUID) -> int:
    return db.execute(
        select(func.count()).select_from(Membership).where(
            Membership.workspace_id == workspace_id, Membership.role == "owner"
        )
    ).scalar_one()


def _keep_an_owner(db: Session, member: Membership) -> None:
    if member.role == "owner" and _owner_count(db, member.workspace_id) <= 1:
        raise AppError(
            409, "last_owner", "A workspace needs at least one owner. Make someone else an owner first."
        )


def change_role(db: Session, ctx: TenantContext, user_id: str, role: str) -> MemberOut:
    member = _membership(db, ctx.workspace_id, user_id)
    if role != "owner":
        _keep_an_owner(db, member)
    previous, member.role = member.role, role
    audit.record(db, ctx.workspace_id, ctx.user_id, "member.role_changed", "user", user_id,
                 {"from": previous, "to": role})
    db.commit()
    user = db.get(User, user_id)
    return MemberOut(user_id=user_id, email=user.email if user else None,
                     display_name=user.display_name if user else None, role=member.role,
                     joined_at=member.created_at)


def remove_member(db: Session, ctx: TenantContext, user_id: str) -> None:
    """Owners remove anyone; any member may remove themselves (leave)."""
    if user_id != ctx.user_id and ctx.role != "owner":
        raise AppError(403, "forbidden", "Requires owner role or higher.")
    member = _membership(db, ctx.workspace_id, user_id)
    _keep_an_owner(db, member)
    db.delete(member)
    action = "member.left" if user_id == ctx.user_id else "member.removed"
    audit.record(db, ctx.workspace_id, ctx.user_id, action, "user", user_id, {"role": member.role})
    db.commit()


# --- invitations -------------------------------------------------------------------------


def create_invitation(
    db: Session, ctx: TenantContext, payload: InvitationCreate, settings: Settings
) -> InvitationOut:
    already = db.execute(
        select(Membership.user_id)
        .join(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == ctx.workspace_id, func.lower(User.email) == payload.email)
    ).scalar_one_or_none()
    if already is not None:
        raise AppError(409, "already_member", f"{payload.email} is already a member of this workspace.")

    now = _now()
    # A new invitation replaces any pending one for the same address: only the latest link works.
    db.execute(
        update(Invitation)
        .where(
            Invitation.workspace_id == ctx.workspace_id,
            Invitation.email == payload.email,
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
        )
        .values(revoked_at=now),
        execution_options={"synchronize_session": False},
    )
    token = secrets.token_urlsafe(32)
    inv = Invitation(
        workspace_id=ctx.workspace_id,
        email=payload.email,
        role=payload.role,
        token_hash=_hash(token),
        invited_by=ctx.user_id,
        expires_at=now + INVITATION_LIFETIME,
    )
    db.add(inv)
    db.flush()
    audit.record(db, ctx.workspace_id, ctx.user_id, "invitation.created", "invitation", inv.id,
                 {"email": payload.email, "role": payload.role})
    db.commit()
    db.refresh(inv)

    # The token rides in the URL fragment, which browsers never send to servers or in Referer.
    link = f"{settings.app_base_url.rstrip('/')}/invite#{urlencode({'token': token})}"
    workspace = db.get(Workspace, ctx.workspace_id)
    inviter = db.get(User, ctx.user_id)
    send_email(
        settings,
        invitation_message(
            payload.email, link, (inviter.email if inviter and inviter.email else "A teammate"),
            workspace.name if workspace else "a workspace", payload.role,
        ),
    )
    return _out(inv, accept_url=link)


def list_invitations(db: Session, workspace_id: UUID, page: PageParams) -> tuple[list[InvitationOut], str | None]:
    """Invitations not yet accepted or revoked (expired ones included, marked as such)."""
    stmt = select(Invitation).where(
        Invitation.workspace_id == workspace_id,
        Invitation.accepted_at.is_(None),
        Invitation.revoked_at.is_(None),
    )
    rows, cursor = paginate(db, stmt, page, sort=Invitation.created_at, id_col=Invitation.id)
    return [_out(i) for i in rows], cursor


def revoke_invitation(db: Session, ctx: TenantContext, invitation_id: UUID) -> None:
    inv = db.get(Invitation, invitation_id)
    if inv is None or inv.workspace_id != ctx.workspace_id:
        raise AppError(404, "resource_not_found", "Invitation not found.")
    if inv.accepted_at is None and inv.revoked_at is None:
        inv.revoked_at = _now()
        audit.record(db, ctx.workspace_id, ctx.user_id, "invitation.revoked", "invitation", inv.id,
                     {"email": inv.email})
        db.commit()


def accept_invitation(db: Session, user: AuthenticatedUser, token: str) -> InvitationAccepted:
    inv = db.execute(select(Invitation).where(Invitation.token_hash == _hash(token))).scalar_one_or_none()
    if inv is None:
        # Under RLS an invitation for another address is invisible, so "not yours" and "no such
        # invitation" look the same, and the link never reveals who it was meant for.
        raise _NOT_FOR_YOU
    workspace = db.get(Workspace, inv.workspace_id)
    status = _status(inv)
    if status in ("revoked", "expired") or workspace is None or workspace.deleted_at is not None:
        raise AppError(410, "invitation_expired", "This invitation has expired or was withdrawn. Ask for a new one.")

    account = db.get(User, user.user_id)
    email = (account.email if account and account.email else user.email or "").lower()
    if email != inv.email.lower():
        raise _NOT_FOR_YOU

    set_tenant_context(db, inv.workspace_id)
    member = db.get(Membership, (inv.workspace_id, user.user_id))
    if status == "accepted" and member is None:
        # Used once already, and the member has since left or been removed.
        raise AppError(410, "invitation_expired", "This invitation was already used. Ask for a new one.")
    if member is None:
        member = Membership(workspace_id=inv.workspace_id, user_id=user.user_id, role=inv.role)
        db.add(member)
    if inv.accepted_at is None:
        inv.accepted_at = _now()
        audit.record(db, inv.workspace_id, user.user_id, "invitation.accepted", "invitation", inv.id,
                     {"role": member.role})
    db.commit()
    return InvitationAccepted(
        workspace=WorkspaceOut(id=workspace.id, name=workspace.name, role=member.role, created_at=workspace.created_at),
        store_id=first_store_id(db, workspace.id),
    )
