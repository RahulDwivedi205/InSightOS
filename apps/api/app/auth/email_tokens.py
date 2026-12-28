"""Single-use tokens for emailed links. Only a SHA-256 of each token is stored; the token
itself exists in the email alone. Issuing a new token for a purpose voids the user's earlier
unused ones, so only the latest link works."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import AuthToken, User

PASSWORD_RESET = "password_reset"
VERIFY_EMAIL = "verify_email"
LIFETIMES = {PASSWORD_RESET: timedelta(hours=1), VERIFY_EMAIL: timedelta(days=7)}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # SQLite returns naive UTC


def issue(db: Session, user: User, purpose: str) -> str:
    """Create a token for `user` (caller commits) and return it."""
    now = datetime.now(UTC)
    db.execute(
        update(AuthToken)
        .where(AuthToken.user_id == user.id, AuthToken.purpose == purpose, AuthToken.used_at.is_(None))
        .values(used_at=now),
        execution_options={"synchronize_session": False},
    )
    token = secrets.token_urlsafe(32)
    db.add(
        AuthToken(
            id=uuid.uuid4(),
            user_id=user.id,
            purpose=purpose,
            token_hash=_hash(token),
            expires_at=now + LIFETIMES[purpose],
        )
    )
    return token


def consume(db: Session, token: str, purpose: str) -> User | None:
    """Mark the token used and return its user, or None if it is unknown, used or expired."""
    row = db.execute(
        select(AuthToken)
        .where(AuthToken.token_hash == _hash(token), AuthToken.purpose == purpose)
        .with_for_update()
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    if row is None or row.used_at is not None or _aware(row.expires_at) <= now:
        return None
    row.used_at = now
    return db.get(User, row.user_id)
