"""Password reset and email verification through emailed single-use links."""

import re

import httpx
import pytest

from app.core.config import Settings
from app.services import email as email_service

PASSWORD = "correct horse battery"
NEW_PASSWORD = "a brand new passphrase"


@pytest.fixture(autouse=True)
def empty_outbox():
    email_service.OUTBOX.clear()
    yield
    email_service.OUTBOX.clear()


def token_from_last_email(subject_word: str) -> str:
    message = email_service.OUTBOX[-1]
    assert subject_word in message.subject
    match = re.search(r"#token=([\w-]+)", message.text)
    assert match, message.text
    return match.group(1)


def signup(api, email="reset@example.com"):
    res = api.post("/api/v1/auth/signup", json={"email": email, "password": PASSWORD})
    assert res.status_code == 201, res.text
    return res.json()


def test_signup_sends_verification_and_link_verifies(api):
    body = signup(api)
    assert body["user"]["email_verified"] is False
    token = token_from_last_email("Confirm")
    assert email_service.OUTBOX[-1].to == "reset@example.com"
    assert "http://localhost:3000/verify-email#token=" in email_service.OUTBOX[-1].text

    res = api.post("/api/v1/auth/email/verify", json={"token": token})
    assert res.status_code == 200 and res.json()["email_verified"] is True
    # Single use.
    again = api.post("/api/v1/auth/email/verify", json={"token": token})
    assert again.status_code == 400 and again.json()["code"] == "invalid_verification_link"

    me = api.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.json()["email_verified"] is True


def test_resend_verification_voids_the_old_link(api):
    body = signup(api)
    first = token_from_last_email("Confirm")
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    assert api.post("/api/v1/auth/email/resend-verification", headers=headers).json() == {"status": "sent"}
    second = token_from_last_email("Confirm")
    assert first != second
    assert api.post("/api/v1/auth/email/verify", json={"token": first}).status_code == 400
    assert api.post("/api/v1/auth/email/verify", json={"token": second}).status_code == 200
    assert api.post("/api/v1/auth/email/resend-verification", headers=headers).json() == {
        "status": "already_verified"
    }


def test_password_reset_flow_signs_out_other_devices(api):
    body = signup(api)
    old_refresh = body["refresh_token"]

    res = api.post("/api/v1/auth/password/forgot", json={"email": "  RESET@example.com "})
    assert res.status_code == 202 and res.json() == {"status": "sent"}
    token = token_from_last_email("Reset")
    assert "/reset-password#token=" in email_service.OUTBOX[-1].text

    reset = api.post("/api/v1/auth/password/reset", json={"token": token, "new_password": NEW_PASSWORD})
    assert reset.status_code == 200, reset.text
    assert reset.json()["user"]["email_verified"] is True  # the link proved the address

    # Old password no longer works, new one does; the other device's session is over.
    assert api.post("/api/v1/auth/login", json={"email": "reset@example.com", "password": PASSWORD}).status_code == 401
    assert api.post("/api/v1/auth/login", json={"email": "reset@example.com", "password": NEW_PASSWORD}).status_code == 200
    assert api.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh}).status_code == 401
    # The link works once.
    again = api.post("/api/v1/auth/password/reset", json={"token": token, "new_password": NEW_PASSWORD})
    assert again.status_code == 400 and again.json()["code"] == "invalid_reset_link"


def test_forgot_password_does_not_reveal_unknown_addresses(api):
    res = api.post("/api/v1/auth/password/forgot", json={"email": "nobody@example.com"})
    assert res.status_code == 202 and res.json() == {"status": "sent"}
    assert len(email_service.OUTBOX) == 0


def test_forgot_password_caps_mail_per_address(api):
    signup(api)
    email_service.OUTBOX.clear()
    for _ in range(5):
        assert api.post("/api/v1/auth/password/forgot", json={"email": "reset@example.com"}).status_code == 202
    assert len(email_service.OUTBOX) == 3


def test_expired_or_garbage_reset_token_is_rejected(api):
    res = api.post("/api/v1/auth/password/reset", json={"token": "not-a-real-token", "new_password": NEW_PASSWORD})
    assert res.status_code == 400


def test_resend_backend_posts_to_resend(monkeypatch):
    sent = {}

    def fake_post(url, headers, json, timeout):
        sent.update(url=url, headers=headers, json=json)
        return httpx.Response(200, json={"id": "email_123"})

    monkeypatch.setattr(email_service.httpx, "post", fake_post)
    settings = Settings(email_backend="resend", resend_api_key="re_test", email_from="InsightOS <hi@example.com>")
    msg = email_service.password_reset_message("a@example.com", "https://app.example.com/reset-password#token=x")
    assert email_service.send_email(settings, msg) is True
    assert sent["url"] == "https://api.resend.com/emails"
    assert sent["headers"] == {"Authorization": "Bearer re_test"}
    assert sent["json"]["to"] == ["a@example.com"] and sent["json"]["from"] == "InsightOS <hi@example.com>"


def test_resend_failure_is_logged_not_raised(monkeypatch):
    monkeypatch.setattr(email_service.httpx, "post", lambda *a, **k: httpx.Response(403, text="domain not verified"))
    settings = Settings(email_backend="resend", resend_api_key="re_test")
    msg = email_service.verification_message("a@example.com", "https://x/verify-email#token=y")
    assert email_service.send_email(settings, msg) is False
    assert email_service.send_email(Settings(email_backend="resend", resend_api_key=""), msg) is False
