"""Sign-up, log-in, token refresh, log-out, password change and reset, email verification.

Access tokens are 15-minute JWTs sent as `Authorization: Bearer`. Refresh tokens are random
strings stored only as SHA-256 hashes, one row per signed-in device. Each refresh revokes the
presented token and issues a new one. Presenting a token that was already rotated away (outside
a short grace window for two tabs refreshing at once) is treated as theft: every session of that
user is revoked.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import email_tokens
from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.passwords import (
    MAX_LENGTH,
    MIN_LENGTH,
    burn_time,
    hash_password,
    needs_rehash,
    verify_password,
)
from app.auth.ratelimit import get_rate_limiter
from app.auth.tokens import hash_refresh_token, issue_access_token, new_refresh_token
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.models import AuthSession, User
from app.services.email import (
    EmailMessage,
    password_reset_message,
    send_email,
    verification_message,
)

router = APIRouter(prefix="/auth", tags=["auth"])

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ROTATION_GRACE = timedelta(seconds=30)
# Attempts per window. Per-IP caps volume; per-email caps guessing one account's password.
LOGIN_IP_LIMIT, LOGIN_EMAIL_FAILURES, LOGIN_WINDOW = 30, 10, 15 * 60
SIGNUP_IP_LIMIT, SIGNUP_WINDOW = 10, 60 * 60
REFRESH_IP_LIMIT, REFRESH_WINDOW = 120, 15 * 60
# Emailed links: per address caps mail sent to one inbox, per IP caps volume.
EMAIL_ADDRESS_LIMIT, EMAIL_IP_LIMIT, EMAIL_WINDOW = 3, 20, 60 * 60
RESET_IP_LIMIT, RESET_WINDOW = 30, 15 * 60

BAD_CREDENTIALS = AppError(401, "invalid_credentials", "Incorrect email or password.")
BAD_REFRESH = AppError(401, "invalid_refresh_token", "Your session has ended. Log in again.")


def _normalize_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise ValueError("Enter a valid email address.")
    return email


class SignupIn(BaseModel):
    email: str
    password: str = Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)
    display_name: str | None = Field(default=None, max_length=120)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return _normalize_email(v)


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(min_length=1, max_length=MAX_LENGTH)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=256)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=MAX_LENGTH)
    new_password: str = Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)


class PasswordForgotIn(BaseModel):
    email: str = Field(max_length=320)


class PasswordResetIn(BaseModel):
    token: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)


class EmailVerifyIn(BaseModel):
    token: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    id: str
    email: str | None
    display_name: str | None
    email_verified: bool = False
    created_at: datetime


class TokensOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # SQLite returns naive UTC


def _client_ip(request: Request) -> str:
    if get_settings().vercel:
        # Vercel puts the client's address in X-Forwarded-For and overwrites any value the
        # client sent, so it cannot be spoofed; request.client is Vercel's own proxy.
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if forwarded:
            return forwarded
    # Behind a proxy, run uvicorn with --proxy-headers so this is the real client address.
    return request.client.host if request.client else "unknown"


def _send_after_response(tasks: BackgroundTasks, settings: Settings, message: EmailMessage) -> None:
    if settings.vercel:
        # A function may be frozen as soon as its response is sent: send before responding.
        send_email(settings, message)
    else:
        tasks.add_task(send_email, settings, message)


def _limit(settings: Settings, key: str, limit: int, window: int) -> None:
    if get_rate_limiter(settings.auth_rate_limit_backend, settings.redis_url).hit(key, window) > limit:
        raise AppError(429, "too_many_attempts", "Too many attempts. Wait a few minutes and try again.")


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        email_verified=user.email_verified_at is not None,
        created_at=user.created_at,
    )


def _link(settings: Settings, page: str, token: str) -> str:
    # The token rides in the URL fragment, which browsers never send to servers or in Referer.
    return f"{settings.app_base_url.rstrip('/')}/{page}#token={token}"


def _queue_verification(db: Session, user: User, settings: Settings, tasks: BackgroundTasks) -> None:
    """Issue a verification link (caller commits) and send it after the response."""
    assert user.email is not None
    token = email_tokens.issue(db, user, email_tokens.VERIFY_EMAIL)
    _send_after_response(tasks, settings, verification_message(user.email, _link(settings, "verify-email", token)))


def _start_session(
    db: Session, user: User, settings: Settings, request: Request
) -> tuple[TokensOut, AuthSession]:
    """Issue a token pair for a new device session (caller commits)."""
    # Housekeeping: drop this user's expired sessions.
    db.execute(
        delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.expires_at < _now()),
        execution_options={"synchronize_session": False},
    )
    refresh = new_refresh_token()
    row = AuthSession(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=hash_refresh_token(refresh),
        expires_at=_now() + timedelta(days=settings.auth_refresh_token_days),
        user_agent=(request.headers.get("user-agent") or "")[:256] or None,
    )
    db.add(row)
    access, ttl = issue_access_token(user.id, user.email, settings)
    tokens = TokensOut(access_token=access, refresh_token=refresh, expires_in=ttl, user=_user_out(user))
    return tokens, row


def _revoke_all(db: Session, user_id: str) -> None:
    db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=_now()),
        execution_options={"synchronize_session": False},
    )


@router.post("/signup", response_model=TokensOut, status_code=status.HTTP_201_CREATED)
def signup(
    payload: SignupIn,
    request: Request,
    tasks: BackgroundTasks,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokensOut:
    _limit(settings, f"signup:ip:{_client_ip(request)}", SIGNUP_IP_LIMIT, SIGNUP_WINDOW)
    if db.execute(select(User.id).where(User.email == payload.email)).first():
        raise AppError(409, "email_taken", "An account with this email already exists. Log in instead.")
    name = (payload.display_name or "").strip() or payload.email.split("@")[0]
    user = User(
        id=str(uuid.uuid4()),
        email=payload.email,
        display_name=name[:120],
        password_hash=hash_password(payload.password),
        last_login_at=_now(),
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:  # same email signed up concurrently
        db.rollback()
        raise AppError(409, "email_taken", "An account with this email already exists. Log in instead.") from exc
    tokens, _ = _start_session(db, user, settings, request)
    _queue_verification(db, user, settings, tasks)
    db.commit()
    return tokens


@router.post("/login", response_model=TokensOut)
def login(
    payload: LoginIn,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokensOut:
    limiter = get_rate_limiter(settings.auth_rate_limit_backend, settings.redis_url)
    email = payload.email.strip().lower()
    _limit(settings, f"login:ip:{_client_ip(request)}", LOGIN_IP_LIMIT, LOGIN_WINDOW)
    failures_key = f"login:fail:{email}"
    if limiter.count(failures_key) >= LOGIN_EMAIL_FAILURES:
        raise AppError(429, "too_many_attempts", "Too many failed attempts. Wait 15 minutes and try again.")

    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user is None:
        burn_time(payload.password)
        limiter.hit(failures_key, LOGIN_WINDOW)
        raise BAD_CREDENTIALS
    if not verify_password(user.password_hash, payload.password):
        limiter.hit(failures_key, LOGIN_WINDOW)
        raise BAD_CREDENTIALS

    if user.password_hash and needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)
    user.last_login_at = _now()
    tokens, _ = _start_session(db, user, settings, request)
    db.commit()
    return tokens


@router.post("/refresh", response_model=TokensOut)
def refresh(
    payload: RefreshIn,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokensOut:
    _limit(settings, f"refresh:ip:{_client_ip(request)}", REFRESH_IP_LIMIT, REFRESH_WINDOW)
    session = db.execute(
        select(AuthSession)
        .where(AuthSession.token_hash == hash_refresh_token(payload.refresh_token))
        .with_for_update()  # two refreshes of one token: the second waits, then sees it revoked
    ).scalar_one_or_none()
    if session is None:
        raise BAD_REFRESH
    now = _now()
    if session.revoked_at is not None:
        if session.replaced_by is None:  # logged out, or signed out by a password change
            raise BAD_REFRESH
        if now - _aware(session.revoked_at) < ROTATION_GRACE:
            # Another tab refreshed first and saved the new token; the client re-reads it.
            raise AppError(409, "refresh_token_rotated", "This session was just refreshed elsewhere.")
        _revoke_all(db, session.user_id)  # a rotated-out token came back: assume it was stolen
        db.commit()
        raise BAD_REFRESH
    if _aware(session.expires_at) <= now:
        raise BAD_REFRESH
    user = db.get(User, session.user_id)
    if user is None:
        raise BAD_REFRESH

    tokens, new_session = _start_session(db, user, settings, request)
    session.revoked_at = now
    session.replaced_by = new_session.id
    db.commit()
    return tokens


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(payload: RefreshIn, db: Annotated[Session, Depends(get_db)]) -> Response:
    """Ends this device's session. Idempotent; the short-lived access token simply expires."""
    db.execute(
        update(AuthSession)
        .where(
            AuthSession.token_hash == hash_refresh_token(payload.refresh_token),
            AuthSession.revoked_at.is_(None),
        )
        .values(revoked_at=_now()),
        execution_options={"synchronize_session": False},
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
def me(
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> UserOut:
    row = db.get(User, user.user_id)
    if row is None:
        raise AppError(401, "invalid_token", "Missing or invalid authentication token.")
    return _user_out(row)


@router.post("/password", response_model=TokensOut)
def change_password(
    payload: PasswordChangeIn,
    request: Request,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokensOut:
    """Changes the password and signs every other device out."""
    row = db.get(User, user.user_id)
    _limit(settings, f"password:user:{user.user_id}", LOGIN_EMAIL_FAILURES, LOGIN_WINDOW)
    if row is None or not verify_password(row.password_hash, payload.current_password):
        raise AppError(400, "wrong_password", "Your current password is incorrect.")
    row.password_hash = hash_password(payload.new_password)
    _revoke_all(db, row.id)
    tokens, _ = _start_session(db, row, settings, request)
    db.commit()
    return tokens


@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(
    payload: PasswordForgotIn,
    request: Request,
    tasks: BackgroundTasks,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    """Emails a reset link if the address has an account. The reply is the same either way, so
    it never tells a caller which addresses are registered."""
    email = payload.email.strip().lower()
    _limit(settings, f"forgot:ip:{_client_ip(request)}", EMAIL_IP_LIMIT, EMAIL_WINDOW)
    limiter = get_rate_limiter(settings.auth_rate_limit_backend, settings.redis_url)
    if limiter.hit(f"forgot:email:{email}", EMAIL_WINDOW) <= EMAIL_ADDRESS_LIMIT:
        user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is not None and user.email:
            token = email_tokens.issue(db, user, email_tokens.PASSWORD_RESET)
            db.commit()
            link = _link(settings, "reset-password", token)
            _send_after_response(tasks, settings, password_reset_message(user.email, link))
    return {"status": "sent"}


@router.post("/password/reset", response_model=TokensOut)
def reset_password(
    payload: PasswordResetIn,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokensOut:
    """Sets a new password from an emailed link, signs every device out, and signs this one in."""
    _limit(settings, f"reset:ip:{_client_ip(request)}", RESET_IP_LIMIT, RESET_WINDOW)
    user = email_tokens.consume(db, payload.token, email_tokens.PASSWORD_RESET)
    if user is None:
        raise AppError(400, "invalid_reset_link", "This reset link has expired or was already used. Ask for a new one.")
    user.password_hash = hash_password(payload.new_password)
    if user.email_verified_at is None:  # opening the emailed link proves the address
        user.email_verified_at = _now()
    user.last_login_at = _now()
    _revoke_all(db, user.id)
    tokens, _ = _start_session(db, user, settings, request)
    db.commit()
    return tokens


@router.post("/email/verify", response_model=UserOut)
def verify_email(
    payload: EmailVerifyIn,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> UserOut:
    _limit(settings, f"verify:ip:{_client_ip(request)}", RESET_IP_LIMIT, RESET_WINDOW)
    user = email_tokens.consume(db, payload.token, email_tokens.VERIFY_EMAIL)
    if user is None:
        raise AppError(400, "invalid_verification_link", "This link has expired or was already used. Send a new one from the app.")
    if user.email_verified_at is None:
        user.email_verified_at = _now()
    db.commit()
    return _user_out(user)


@router.post("/email/resend-verification", status_code=status.HTTP_202_ACCEPTED)
def resend_verification(
    tasks: BackgroundTasks,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    row = db.get(User, user.user_id)
    if row is None or not row.email:
        raise AppError(400, "no_email", "This account has no email address.")
    if row.email_verified_at is not None:
        return {"status": "already_verified"}
    _limit(settings, f"verify:user:{row.id}", EMAIL_ADDRESS_LIMIT, EMAIL_WINDOW)
    _queue_verification(db, row, settings, tasks)
    db.commit()
    return {"status": "sent"}
