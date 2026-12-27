"""InsightOS's own sign-in: accounts, token rotation, theft detection, and rate limits."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import select, update

from app.auth.tokens import AUDIENCE, ISSUER
from app.core.config import Settings
from app.models import AuthSession, User
from tests.conftest import TEST_JWT_SECRET

PASSWORD = "correct horse battery"


@pytest.fixture()
def client(api, admin_sessions):
    return api, admin_sessions


def _signup(c, email="Owner@Example.com", password=PASSWORD):
    return c.post("/api/v1/auth/signup", json={"email": email, "password": password})


def _bearer(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def test_signup_then_use_the_api(client):
    c, sf = client
    r = _signup(c)
    assert r.status_code == 201, r.text
    tokens = r.json()
    assert tokens["token_type"] == "bearer" and tokens["expires_in"] == 900
    assert tokens["user"]["email"] == "owner@example.com"  # normalized
    me = c.get("/api/v1/auth/me", headers=_bearer(tokens)).json()
    assert me["id"] == tokens["user"]["id"]
    ws = c.post("/api/v1/workspaces", json={"name": "Mine"}, headers=_bearer(tokens))
    assert ws.status_code == 201
    with sf() as db:
        user = db.execute(select(User).where(User.email == "owner@example.com")).scalar_one()
        assert user.password_hash.startswith("$argon2id$")
        assert PASSWORD not in user.password_hash
        session = db.execute(select(AuthSession)).scalar_one()
        assert session.token_hash != tokens["refresh_token"]  # only the hash is stored


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        ({"email": "not-an-email", "password": PASSWORD}, 422),
        ({"email": "a@example.com", "password": "short"}, 422),
        ({"email": "a@example.com", "password": "x" * 129}, 422),
    ],
)
def test_signup_validation(client, payload, status):
    c, _ = client
    assert c.post("/api/v1/auth/signup", json=payload).status_code == status


def test_duplicate_email_is_refused_case_insensitively(client):
    c, _ = client
    assert _signup(c, "owner@example.com").status_code == 201
    r = _signup(c, "OWNER@example.COM")
    assert r.status_code == 409 and r.json()["code"] == "email_taken"


def test_login_errors_do_not_reveal_which_emails_exist(client):
    c, _ = client
    _signup(c)
    wrong = c.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": "nope-nope"})
    unknown = c.post("/api/v1/auth/login", json={"email": "ghost@example.com", "password": PASSWORD})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["message"] == unknown.json()["message"]
    ok = c.post("/api/v1/auth/login", json={"email": " OWNER@example.com ", "password": PASSWORD})
    assert ok.status_code == 200


def test_repeated_failures_lock_the_account_for_a_while(client):
    c, _ = client
    _signup(c)
    for _ in range(10):
        c.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": "wrong-guess"})
    r = c.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD})
    assert r.status_code == 429 and r.json()["code"] == "too_many_attempts"


def test_refresh_rotates_and_detects_reuse(client):
    c, sf = client
    first = _signup(c).json()
    second = c.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert second.status_code == 200
    second = second.json()
    assert second["refresh_token"] != first["refresh_token"]

    # Another tab replays the old token right away: told to re-read, nothing revoked.
    race = c.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert race.status_code == 409 and race.json()["code"] == "refresh_token_rotated"

    # Replayed after the grace window: treated as theft, every session revoked.
    with sf() as db:
        db.execute(update(AuthSession).where(AuthSession.revoked_at.is_not(None)).values(
            revoked_at=datetime.now(UTC) - timedelta(minutes=5)
        ))
        db.commit()
    stolen = c.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert stolen.status_code == 401
    victim = c.post("/api/v1/auth/refresh", json={"refresh_token": second["refresh_token"]})
    assert victim.status_code == 401


def test_logout_ends_the_session(client):
    c, _ = client
    tokens = _signup(c).json()
    assert c.post("/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]}).status_code == 204
    assert c.post("/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]}).status_code == 204
    r = c.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 401


def test_logged_out_token_is_not_mistaken_for_theft(client):
    c, _ = client
    laptop = _signup(c).json()
    phone = c.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD}).json()
    c.post("/api/v1/auth/logout", json={"refresh_token": phone["refresh_token"]})
    assert c.post("/api/v1/auth/refresh", json={"refresh_token": phone["refresh_token"]}).status_code == 401
    # The laptop's session is untouched.
    assert c.post("/api/v1/auth/refresh", json={"refresh_token": laptop["refresh_token"]}).status_code == 200


def test_expired_refresh_token_is_refused(client):
    c, sf = client
    tokens = _signup(c).json()
    with sf() as db:
        db.execute(update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        db.commit()
    assert c.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401


def test_password_change_signs_out_other_devices(client):
    c, _ = client
    laptop = _signup(c).json()
    phone = c.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD}).json()
    bad = c.post(
        "/api/v1/auth/password",
        json={"current_password": "wrong-one", "new_password": "a brand new secret"},
        headers=_bearer(laptop),
    )
    assert bad.status_code == 400
    ok = c.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD, "new_password": "a brand new secret"},
        headers=_bearer(laptop),
    )
    assert ok.status_code == 200
    assert c.post("/api/v1/auth/refresh", json={"refresh_token": phone["refresh_token"]}).status_code == 401
    assert c.post("/api/v1/auth/refresh", json={"refresh_token": ok.json()["refresh_token"]}).status_code == 200
    old = c.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": PASSWORD})
    new = c.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": "a brand new secret"})
    assert old.status_code == 401 and new.status_code == 200


def _forge(claims: dict, secret: str = TEST_JWT_SECRET, alg: str = "HS256") -> dict:
    now = datetime.now(UTC)
    base = {"iss": ISSUER, "aud": AUDIENCE, "sub": "attacker", "typ": "access", "iat": now,
            "exp": now + timedelta(minutes=5)}
    return {"Authorization": f"Bearer {jwt.encode({**base, **claims}, secret, algorithm=alg)}"}


@pytest.mark.parametrize(
    "headers",
    [
        _forge({}, secret="a-different-secret-of-32-bytes-long!"),  # wrong key
        _forge({"exp": datetime.now(UTC) - timedelta(seconds=1)}),  # expired
        _forge({"aud": "authenticated"}),  # someone else's audience (old Supabase tokens)
        _forge({"iss": "elsewhere"}),
        _forge({"typ": "refresh"}),
        {"Authorization": "Bearer " + jwt.encode({"sub": "attacker"}, None, algorithm="none")},
        {"Authorization": "Bearer not-a-token"},
        {},
    ],
)
def test_bad_access_tokens_are_refused(client, headers):
    c, _ = client
    assert c.get("/api/v1/workspaces", headers=headers).status_code == 401


def test_production_refuses_to_start_without_a_strong_secret(monkeypatch):
    from app import main

    monkeypatch.setattr(main, "get_settings", lambda: Settings(api_env="production", auth_jwt_secret="short"))
    with pytest.raises(RuntimeError, match="AUTH_JWT_SECRET"):
        main.create_app()
