"""Accounts and sessions: sign-up, password checks, token pairs and their rotation, password
change and reset, email verification. Routes add rate limits and send the emails returned
here after responding.

Access tokens are 15-minute JWTs. Refresh tokens are random strings stored only as SHA-256
hashes, one row per signed-in device. Each refresh revokes the presented token and issues a
new one; a token that was already rotated away coming back (outside a short grace window for
two tabs refreshing at once) is treated as theft and every session of that user is revoked.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import email_tokens
from app.auth.passwords import burn_time, hash_password, needs_rehash, verify_password
from app.auth.tokens import hash_refresh_token, issue_access_token, new_refresh_token
from app.core.config import Settings
from app.core.errors import AppError
from app.models import AuthSession, User
from app.schemas.auth import TokensOut, UserOut
from app.services.email import EmailMessage, password_reset_message, verification_message

ROTATION_GRACE = timedelta(seconds=30)
EMAIL_TAKEN = AppError(409, "email_taken", "An account with this email already exists. Log in instead.")
BAD_REFRESH = AppError(401, "invalid_refresh_token", "Your session has ended. Log in again.")


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # SQLite returns naive UTC


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        email_verified=user.email_verified_at is not None,
        created_at=user.created_at,
        is_guest=bool(user.is_guest),
        guest_expires_at=user.guest_expires_at,
    )


def _link(settings: Settings, page: str, token: str) -> str:
    # The token rides in the URL fragment, which browsers never send to servers or in Referer.
    return f"{settings.app_base_url.rstrip('/')}/{page}#token={token}"


def _verification(db: Session, user: User, settings: Settings) -> EmailMessage:
    assert user.email is not None
    token = email_tokens.issue(db, user, email_tokens.VERIFY_EMAIL)
    return verification_message(user.email, _link(settings, "verify-email", token))


def start_session(
    db: Session, user: User, settings: Settings, user_agent: str | None
) -> tuple[TokensOut, AuthSession]:
    """Issue a token pair for a new device session (caller commits)."""
    db.execute(  # housekeeping: drop this user's expired sessions
        delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.expires_at < _now()),
        execution_options={"synchronize_session": False},
    )
    refresh = new_refresh_token()
    expires = _now() + timedelta(days=settings.auth_refresh_token_days)
    if user.is_guest and user.guest_expires_at is not None:  # a guest's session ends with the guest
        expires = min(expires, _aware(user.guest_expires_at))
    row = AuthSession(
        id=uuid.uuid4(),
        user_id=user.id,
        token_hash=hash_refresh_token(refresh),
        expires_at=expires,
        user_agent=(user_agent or "")[:256] or None,
    )
    db.add(row)
    access, ttl = issue_access_token(user.id, user.email, settings)
    return TokensOut(access_token=access, refresh_token=refresh, expires_in=ttl, user=user_out(user)), row


def revoke_all(db: Session, user_id: str) -> None:
    db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=_now()),
        execution_options={"synchronize_session": False},
    )


def signup(
    db: Session, email: str, password: str, display_name: str | None, settings: Settings, user_agent: str | None
) -> tuple[TokensOut, EmailMessage]:
    """Create the account and sign it in; returns the tokens and the verification email."""
    if db.execute(select(User.id).where(User.email == email)).first():
        raise EMAIL_TAKEN
    name = (display_name or "").strip() or email.split("@")[0]
    user = User(
        id=str(uuid.uuid4()),
        email=email,
        display_name=name[:120],
        password_hash=hash_password(password),
        last_login_at=_now(),
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:  # same email signed up concurrently
        db.rollback()
        raise EMAIL_TAKEN from exc
    tokens, _ = start_session(db, user, settings, user_agent)
    message = _verification(db, user, settings)
    db.commit()
    return tokens, message


def authenticate(db: Session, email: str, password: str) -> User | None:
    """The user if the password matches, else None (taking the same time either way)."""
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user is None:
        burn_time(password)
        return None
    return user if verify_password(user.password_hash, password) else None


def sign_in(db: Session, user: User, password: str, settings: Settings, user_agent: str | None) -> TokensOut:
    if user.password_hash and needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = _now()
    tokens, _ = start_session(db, user, settings, user_agent)
    db.commit()
    return tokens


def rotate_refresh_token(db: Session, refresh_token: str, settings: Settings, user_agent: str | None) -> TokensOut:
    session = db.execute(
        select(AuthSession)
        .where(AuthSession.token_hash == hash_refresh_token(refresh_token))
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
        revoke_all(db, session.user_id)  # a rotated-out token came back: assume it was stolen
        db.commit()
        raise BAD_REFRESH
    if _aware(session.expires_at) <= now:
        raise BAD_REFRESH
    user = db.get(User, session.user_id)
    if user is None:
        raise BAD_REFRESH
    tokens, new_session = start_session(db, user, settings, user_agent)
    session.revoked_at = now
    session.replaced_by = new_session.id
    db.commit()
    return tokens


def logout(db: Session, refresh_token: str) -> None:
    db.execute(
        update(AuthSession)
        .where(AuthSession.token_hash == hash_refresh_token(refresh_token), AuthSession.revoked_at.is_(None))
        .values(revoked_at=_now()),
        execution_options={"synchronize_session": False},
    )
    db.commit()


def get_user(db: Session, user_id: str) -> User | None:
    return db.get(User, user_id)


def change_password(
    db: Session, user_id: str, current: str, new: str, settings: Settings, user_agent: str | None
) -> TokensOut:
    """Change the password and sign every other device out."""
    row = db.get(User, user_id)
    if row is None or not verify_password(row.password_hash, current):
        raise AppError(400, "wrong_password", "Your current password is incorrect.")
    row.password_hash = hash_password(new)
    revoke_all(db, row.id)
    tokens, _ = start_session(db, row, settings, user_agent)
    db.commit()
    return tokens


def password_reset_email(db: Session, email: str, settings: Settings) -> EmailMessage | None:
    """A reset link for the account with this address, or None if there is none."""
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user is None or not user.email:
        return None
    token = email_tokens.issue(db, user, email_tokens.PASSWORD_RESET)
    db.commit()
    return password_reset_message(user.email, _link(settings, "reset-password", token))


def reset_password(db: Session, token: str, new: str, settings: Settings, user_agent: str | None) -> TokensOut:
    """Set a new password from an emailed link, sign every device out, sign this one in."""
    user = email_tokens.consume(db, token, email_tokens.PASSWORD_RESET)
    if user is None:
        raise AppError(400, "invalid_reset_link", "This reset link has expired or was already used. Ask for a new one.")
    user.password_hash = hash_password(new)
    if user.email_verified_at is None:  # opening the emailed link proves the address
        user.email_verified_at = _now()
    user.last_login_at = _now()
    revoke_all(db, user.id)
    tokens, _ = start_session(db, user, settings, user_agent)
    db.commit()
    return tokens


def verify_email(db: Session, token: str) -> UserOut:
    user = email_tokens.consume(db, token, email_tokens.VERIFY_EMAIL)
    if user is None:
        raise AppError(
            400, "invalid_verification_link", "This link has expired or was already used. Send a new one from the app."
        )
    if user.email_verified_at is None:
        user.email_verified_at = _now()
    db.commit()
    return user_out(user)


def new_verification_email(db: Session, user: User, settings: Settings) -> EmailMessage:
    message = _verification(db, user, settings)
    db.commit()
    return message
