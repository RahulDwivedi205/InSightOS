"""Workspaces, stores and team members. Routes check access and translate HTTP; the work
happens in app.services.workspaces and app.services.team."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.tenant import verify_store_access, verify_workspace_access
from app.core.config import Settings, get_settings
from app.core.http import etag_for, if_match_version, not_modified
from app.core.pagination import Page, PageParams, page_params
from app.db.session import get_db
from app.schemas.workspace import (
    InvitationAccept,
    InvitationAccepted,
    InvitationCreate,
    InvitationOut,
    MemberOut,
    RoleUpdate,
    StoreCreate,
    StoreOut,
    StoreUpdate,
    WorkspaceCreate,
    WorkspaceOut,
)
from app.services import demo, team, workspaces

router = APIRouter(tags=["workspaces"])

CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
Db = Annotated[Session, Depends(get_db)]
Paging = Annotated[PageParams, Depends(page_params)]


@router.post("/workspaces", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
def create_workspace(payload: WorkspaceCreate, user: CurrentUser, db: Db) -> WorkspaceOut:
    demo.forbid_guest(db, user.user_id)
    return workspaces.create_workspace(db, user, payload.name)


@router.get("/workspaces", response_model=Page[WorkspaceOut])
def list_workspaces(user: CurrentUser, db: Db, page: Paging) -> Page[WorkspaceOut]:
    """The caller's workspaces, newest first."""
    items, cursor = workspaces.list_workspaces(db, user.user_id, page)
    return Page(items=items, next_cursor=cursor)


@router.delete("/workspaces/{workspace_id}", status_code=status.HTTP_200_OK)
def delete_workspace(workspace_id: UUID, user: CurrentUser, db: Db) -> dict:
    ctx = verify_workspace_access(db, user.user_id, workspace_id, min_role="owner")
    workspaces.delete_workspace(db, ctx)
    return {"status": "deleted", "workspace_id": str(workspace_id)}


@router.get("/workspaces/{workspace_id}/stores", response_model=Page[StoreOut])
def list_stores(workspace_id: UUID, user: CurrentUser, db: Db, page: Paging) -> Page[StoreOut]:
    """The workspace's stores, oldest first, so a returning user lands back on their store."""
    verify_workspace_access(db, user.user_id, workspace_id, min_role="viewer")
    items, cursor = workspaces.list_stores(db, workspace_id, page)
    return Page(items=items, next_cursor=cursor)


@router.post("/stores", response_model=StoreOut, status_code=status.HTTP_201_CREATED)
def create_store(payload: StoreCreate, user: CurrentUser, db: Db) -> StoreOut:
    verify_workspace_access(db, user.user_id, payload.workspace_id, min_role="editor")
    return workspaces.create_store(db, user.user_id, payload)


@router.get("/stores/{store_id}", response_model=StoreOut)
def get_store(store_id: UUID, request: Request, response: Response, user: CurrentUser, db: Db):
    """The store, with an ETag of its version: send it back as If-Match when editing, or as
    If-None-Match to get 304 Not Modified when nothing changed."""
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    store = workspaces.get_store(db, store_id)
    etag = etag_for(store.version, store.data_version)
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if not_modified(request, etag):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    response.headers.update(headers)
    return StoreOut.model_validate(store)


@router.patch("/stores/{store_id}", response_model=StoreOut)
def update_store(
    store_id: UUID, payload: StoreUpdate, request: Request, response: Response, user: CurrentUser, db: Db
) -> StoreOut:
    """Rename a store or change its reporting timezone. Requires the version being edited
    (`version` in the body or If-Match); a stale version gets 409 `edit_conflict` with the
    current store in `details.current`."""
    ctx = verify_store_access(db, user.user_id, store_id, min_role="editor")
    store = workspaces.update_store(db, ctx, store_id, payload, if_match_version(request))
    response.headers["ETag"] = etag_for(store.version, store.data_version)
    return store


@router.get("/workspaces/{workspace_id}/members", response_model=Page[MemberOut])
def list_members(workspace_id: UUID, user: CurrentUser, db: Db, page: Paging) -> Page[MemberOut]:
    verify_workspace_access(db, user.user_id, workspace_id, min_role="viewer")
    items, cursor = team.list_members(db, workspace_id, page)
    return Page(items=items, next_cursor=cursor)


@router.patch("/workspaces/{workspace_id}/members/{member_id}", response_model=MemberOut)
def change_member_role(
    workspace_id: UUID, member_id: str, payload: RoleUpdate, user: CurrentUser, db: Db
) -> MemberOut:
    ctx = verify_workspace_access(db, user.user_id, workspace_id, min_role="owner")
    return team.change_role(db, ctx, member_id, payload.role)


@router.delete("/workspaces/{workspace_id}/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(workspace_id: UUID, member_id: str, user: CurrentUser, db: Db) -> Response:
    """Owners remove members; anyone may remove themselves to leave the workspace."""
    ctx = verify_workspace_access(db, user.user_id, workspace_id, min_role="viewer")
    team.remove_member(db, ctx, member_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/workspaces/{workspace_id}/invitations", response_model=InvitationOut, status_code=status.HTTP_201_CREATED
)
def invite(
    workspace_id: UUID,
    payload: InvitationCreate,
    user: CurrentUser,
    db: Db,
    settings: Annotated[Settings, Depends(get_settings)],
) -> InvitationOut:
    """Invite an email address as editor or viewer. The invitation is emailed; the response
    also carries `accept_url` so an owner can share the link directly."""
    ctx = verify_workspace_access(db, user.user_id, workspace_id, min_role="owner")
    return team.create_invitation(db, ctx, payload, settings)


@router.get("/workspaces/{workspace_id}/invitations", response_model=Page[InvitationOut])
def list_invitations(workspace_id: UUID, user: CurrentUser, db: Db, page: Paging) -> Page[InvitationOut]:
    verify_workspace_access(db, user.user_id, workspace_id, min_role="owner")
    items, cursor = team.list_invitations(db, workspace_id, page)
    return Page(items=items, next_cursor=cursor)


@router.delete(
    "/workspaces/{workspace_id}/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT
)
def revoke_invitation(workspace_id: UUID, invitation_id: UUID, user: CurrentUser, db: Db) -> Response:
    ctx = verify_workspace_access(db, user.user_id, workspace_id, min_role="owner")
    team.revoke_invitation(db, ctx, invitation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/invitations/accept", response_model=InvitationAccepted)
def accept_invitation(payload: InvitationAccept, user: CurrentUser, db: Db) -> InvitationAccepted:
    """Join the workspace an invitation is for. The signed-in account must have the invited
    email address."""
    return team.accept_invitation(db, user, payload.token)
