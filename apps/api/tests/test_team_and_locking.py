"""Invitations and roles, optimistic locking on store edits, blank names, and pagination."""

from urllib.parse import parse_qs, urlparse

from app.services.email import OUTBOX
from tests.conftest import bearer

OWNER = bearer("owner-1", "owner@example.com")
ALICE = bearer("alice-1", "alice@example.com")
MALLORY = bearer("mallory-1", "mallory@example.com")


def _workspace_and_store(api):
    ws = api.post("/api/v1/workspaces", json={"name": "Team"}, headers=OWNER).json()["id"]
    store = api.post(
        "/api/v1/stores",
        json={"workspace_id": ws, "name": "Shop", "currency": "INR", "timezone": "Asia/Kolkata"},
        headers=OWNER,
    ).json()
    return ws, store


def _ensure_user(api, headers):
    # A user row is created on first workspace creation; give invitees an account with an email.
    api.post("/api/v1/workspaces", json={"name": "own"}, headers=headers)


def _invite(api, ws, email="alice@example.com", role="editor"):
    r = api.post(f"/api/v1/workspaces/{ws}/invitations", json={"email": email, "role": role}, headers=OWNER)
    assert r.status_code == 201, r.text
    return r.json()


def _token(invitation: dict) -> str:
    return parse_qs(urlparse(invitation["accept_url"]).fragment)["token"][0]


def _set_email(admin_sessions, user_id, email):
    from app.models import User

    with admin_sessions() as s:
        s.get(User, user_id).email = email
        s.commit()


# --- invitations and roles ---------------------------------------------------------------


def test_invite_accept_and_role_is_enforced(api, admin_sessions):
    ws, store = _workspace_and_store(api)
    _ensure_user(api, ALICE)
    _set_email(admin_sessions, "alice-1", "alice@example.com")

    inv = _invite(api, ws, "Alice@Example.com", "viewer")
    assert inv["email"] == "alice@example.com" and inv["status"] == "pending"
    assert OUTBOX[-1].to == "alice@example.com" and inv["accept_url"] in OUTBOX[-1].text

    # Before accepting, Alice can't see the store.
    assert api.get(f"/api/v1/stores/{store['id']}", headers=ALICE).status_code == 404

    accepted = api.post("/api/v1/invitations/accept", json={"token": _token(inv)}, headers=ALICE)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["workspace"]["role"] == "viewer"
    assert accepted.json()["store_id"] == store["id"]

    # A viewer reads but cannot edit.
    assert api.get(f"/api/v1/stores/{store['id']}", headers=ALICE).status_code == 200
    edit = api.patch(f"/api/v1/stores/{store['id']}", json={"name": "Mine", "version": 1}, headers=ALICE)
    assert edit.status_code == 403

    # The owner promotes her to editor; now the edit works.
    r = api.patch(f"/api/v1/workspaces/{ws}/members/alice-1", json={"role": "editor"}, headers=OWNER)
    assert r.status_code == 200 and r.json()["role"] == "editor"
    edit = api.patch(f"/api/v1/stores/{store['id']}", json={"name": "Mine", "version": 1}, headers=ALICE)
    assert edit.status_code == 200

    members = api.get(f"/api/v1/workspaces/{ws}/members", headers=ALICE).json()["items"]
    assert {(m["user_id"], m["role"]) for m in members} == {("owner-1", "owner"), ("alice-1", "editor")}
    assert api.get(f"/api/v1/workspaces/{ws}/invitations", headers=OWNER).json()["items"] == []


def test_only_owners_invite_and_the_invited_address_must_accept(api, admin_sessions):
    ws, _ = _workspace_and_store(api)
    _ensure_user(api, MALLORY)
    _set_email(admin_sessions, "mallory-1", "mallory@example.com")
    inv = _invite(api, ws)

    stolen = api.post("/api/v1/invitations/accept", json={"token": _token(inv)}, headers=MALLORY)
    # Same answer as a made-up token: the link doesn't reveal whom it was for.
    assert stolen.status_code == 404 and stolen.json()["code"] == "invitation_not_found"
    assert api.post(
        f"/api/v1/workspaces/{ws}/invitations", json={"email": "x@example.com"}, headers=MALLORY
    ).status_code == 404  # not a member at all
    bad = api.post("/api/v1/invitations/accept", json={"token": "not-a-real-token"}, headers=MALLORY)
    assert bad.status_code == 404


def test_revoked_and_replaced_invitations_stop_working(api, admin_sessions):
    ws, _ = _workspace_and_store(api)
    _ensure_user(api, ALICE)
    _set_email(admin_sessions, "alice-1", "alice@example.com")

    first = _invite(api, ws)
    second = _invite(api, ws)  # re-invite replaces the first link
    r = api.post("/api/v1/invitations/accept", json={"token": _token(first)}, headers=ALICE)
    assert r.status_code == 410

    assert api.delete(f"/api/v1/workspaces/{ws}/invitations/{second['id']}", headers=OWNER).status_code == 204
    r = api.post("/api/v1/invitations/accept", json={"token": _token(second)}, headers=ALICE)
    assert r.status_code == 410 and r.json()["code"] == "invitation_expired"


def test_cannot_invite_an_existing_member(api, admin_sessions):
    ws, _ = _workspace_and_store(api)
    _set_email(admin_sessions, "owner-1", "owner@example.com")
    r = api.post(f"/api/v1/workspaces/{ws}/invitations", json={"email": "owner@example.com"}, headers=OWNER)
    assert r.status_code == 409 and r.json()["code"] == "already_member"


def test_workspace_always_keeps_an_owner(api, admin_sessions):
    ws, _ = _workspace_and_store(api)
    demote = api.patch(f"/api/v1/workspaces/{ws}/members/owner-1", json={"role": "viewer"}, headers=OWNER)
    assert demote.status_code == 409 and demote.json()["code"] == "last_owner"
    leave = api.delete(f"/api/v1/workspaces/{ws}/members/owner-1", headers=OWNER)
    assert leave.status_code == 409


def test_members_can_leave_but_not_remove_others(api, admin_sessions):
    ws, _ = _workspace_and_store(api)
    _ensure_user(api, ALICE)
    _set_email(admin_sessions, "alice-1", "alice@example.com")
    api.post("/api/v1/invitations/accept", json={"token": _token(_invite(api, ws))}, headers=ALICE)

    assert api.delete(f"/api/v1/workspaces/{ws}/members/owner-1", headers=ALICE).status_code == 403
    assert api.delete(f"/api/v1/workspaces/{ws}/members/alice-1", headers=ALICE).status_code == 204
    assert api.get(f"/api/v1/workspaces/{ws}/members", headers=ALICE).status_code == 404


# --- optimistic locking --------------------------------------------------------------------


def test_second_editor_with_a_stale_version_gets_a_conflict(api):
    _, store = _workspace_and_store(api)
    url = f"/api/v1/stores/{store['id']}"
    assert store["version"] == 1

    first = api.patch(url, json={"name": "Edited by A", "version": 1}, headers=OWNER)
    assert first.status_code == 200 and first.json()["version"] == 2

    second = api.patch(url, json={"name": "Edited by B", "version": 1}, headers=OWNER)
    assert second.status_code == 409
    body = second.json()
    assert body["code"] == "edit_conflict"
    assert body["details"]["current"]["name"] == "Edited by A"
    assert body["details"]["current"]["version"] == 2
    assert api.get(url, headers=OWNER).json()["name"] == "Edited by A"  # nothing overwritten


def test_edit_needs_a_version_and_accepts_if_match(api):
    _, store = _workspace_and_store(api)
    url = f"/api/v1/stores/{store['id']}"
    missing = api.patch(url, json={"name": "X"}, headers=OWNER)
    assert missing.status_code == 428 and missing.json()["code"] == "precondition_required"

    got = api.get(url, headers=OWNER)
    etag = got.headers["ETag"]
    ok = api.patch(url, json={"name": "Via header"}, headers={**OWNER, "If-Match": '"1"'})
    assert ok.status_code == 200 and ok.headers["ETag"] != etag
    stale = api.patch(url, json={"name": "Again"}, headers={**OWNER, "If-Match": '"1"'})
    assert stale.status_code == 409


def test_store_get_supports_conditional_requests(api):
    _, store = _workspace_and_store(api)
    url = f"/api/v1/stores/{store['id']}"
    first = api.get(url, headers=OWNER)
    etag = first.headers["ETag"]
    assert api.get(url, headers={**OWNER, "If-None-Match": etag}).status_code == 304
    api.patch(url, json={"name": "Changed", "version": 1}, headers=OWNER)
    assert api.get(url, headers={**OWNER, "If-None-Match": etag}).status_code == 200


# --- names ----------------------------------------------------------------------------------


def test_store_cannot_be_renamed_to_blank(api):
    _, store = _workspace_and_store(api)
    url = f"/api/v1/stores/{store['id']}"
    for blank in ("", "   ", "\t\n"):
        r = api.patch(url, json={"name": blank, "version": 1}, headers=OWNER)
        assert r.status_code == 422, blank
        assert r.json()["details"][0]["field"] == "name"
    trimmed = api.patch(url, json={"name": "  Spaced  ", "version": 1}, headers=OWNER)
    assert trimmed.json()["name"] == "Spaced"


def test_blank_workspace_and_store_names_are_refused(api):
    assert api.post("/api/v1/workspaces", json={"name": "  "}, headers=OWNER).status_code == 422
    ws = api.post("/api/v1/workspaces", json={"name": "W"}, headers=OWNER).json()["id"]
    r = api.post(
        "/api/v1/stores",
        json={"workspace_id": ws, "name": " ", "currency": "INR", "timezone": "UTC"},
        headers=OWNER,
    )
    assert r.status_code == 422


# --- pagination -----------------------------------------------------------------------------


def test_lists_are_paginated_with_cursors(api):
    created = [api.post("/api/v1/workspaces", json={"name": f"W{i}"}, headers=OWNER).json()["id"] for i in range(5)]
    seen, cursor, pages = [], None, 0
    while True:
        url = "/api/v1/workspaces?limit=2" + (f"&cursor={cursor}" if cursor else "")
        page = api.get(url, headers=OWNER).json()
        seen += [w["id"] for w in page["items"]]
        pages += 1
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert pages == 3
    assert seen == list(reversed(created))  # newest first, no repeats, none missing


def test_bad_cursor_and_limit_are_refused(api):
    assert api.get("/api/v1/workspaces?cursor=garbage!!", headers=OWNER).json()["code"] == "invalid_cursor"
    assert api.get("/api/v1/workspaces?limit=1000", headers=OWNER).status_code == 422


def test_concurrent_editors_cannot_both_win(api, db_engines):
    """Both editors read version 1 before either saves. The version check is in the UPDATE
    itself, so the second save fails even though its in-memory copy still says version 1."""
    from uuid import UUID

    from sqlalchemy.orm import sessionmaker

    from app.auth.tenant import TenantContext
    from app.core.errors import AppError
    from app.db.session import bind_user_context, set_tenant_context
    from app.models import Store
    from app.schemas.workspace import StoreUpdate
    from app.services.workspaces import update_store

    ws, store = _workspace_and_store(api)
    sessions = sessionmaker(bind=db_engines[0], autoflush=False)
    ctx = TenantContext(user_id="owner-1", workspace_id=UUID(ws), role="owner", store_id=UUID(store["id"]))
    a, b = sessions(), sessions()
    for s in (a, b):
        bind_user_context(s, "owner-1")
        set_tenant_context(s, UUID(ws))
        assert s.get(Store, UUID(store["id"])).version == 1  # both have read version 1

    update_store(a, ctx, UUID(store["id"]), StoreUpdate(name="A wins", version=1), None)
    try:
        update_store(b, ctx, UUID(store["id"]), StoreUpdate(name="B loses", version=1), None)
        raise AssertionError("the second editor overwrote the first")
    except AppError as exc:
        assert exc.status_code == 409 and exc.code == "edit_conflict"
        assert exc.details["current"]["name"] == "A wins"
    finally:
        a.close()
        b.close()
    assert api.get(f"/api/v1/stores/{store['id']}", headers=OWNER).json()["name"] == "A wins"
