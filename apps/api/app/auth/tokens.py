"""Access tokens (short-lived JWTs) and refresh tokens (opaque, stored only as SHA-256)."""

import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta

import jwt

from app.auth.identity import AuthenticatedUser
from app.core.config import Settings
from app.core.errors import AppError

ISSUER = "insightos"
AUDIENCE = "insightos-api"
ALGORITHM = "HS256"
MIN_SECRET_BYTES = 32
# Local development only: create_app refuses to start in production without a real secret.
_DEV_SECRET = "insightos-local-development-secret-not-for-production"

logger = logging.getLogger("insightos.auth")
_warned = False


def signing_secret(settings: Settings) -> str:
    global _warned
    if settings.auth_jwt_secret:
        return settings.auth_jwt_secret
    if settings.api_env == "production":
        raise AppError(503, "auth_not_configured", "Sign-in is not configured on this server.")
    if not _warned:
        logger.warning("AUTH_JWT_SECRET is not set: using the insecure development secret.")
        _warned = True
    return _DEV_SECRET


def issue_access_token(user_id: str, email: str | None, settings: Settings) -> tuple[str, int]:
    now = datetime.now(UTC)
    ttl = settings.auth_access_token_minutes * 60
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": user_id,
        "email": email,
        "typ": "access",
        "iat": now,
        "exp": now + timedelta(seconds=ttl),
    }
    return jwt.encode(claims, signing_secret(settings), algorithm=ALGORITHM), ttl


def verify_access_token(token: str, settings: Settings) -> AuthenticatedUser:
    try:
        claims = jwt.decode(
            token,
            signing_secret(settings),
            algorithms=[ALGORITHM],  # pinned: never trust the token's own `alg`
            audience=AUDIENCE,
            issuer=ISSUER,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
    except jwt.PyJWTError as exc:
        raise AppError(401, "invalid_token", "Missing or invalid authentication token.") from exc
    if claims.get("typ") != "access" or not claims.get("sub"):
        raise AppError(401, "invalid_token", "Missing or invalid authentication token.")
    return AuthenticatedUser(user_id=str(claims["sub"]), email=claims.get("email"))


def new_refresh_token() -> str:
    return secrets.token_urlsafe(32)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
