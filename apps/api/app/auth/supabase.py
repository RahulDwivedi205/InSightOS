from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import bind_user_context, get_db

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    email: str | None = None


def verify_supabase_token(token: str, settings: Settings) -> AuthenticatedUser:
    """Verify a Supabase Auth JWT using JWKS (RS256/ES256) or HS256 secret."""
    try:
        header = jwt.get_unverified_header(token)
        alg = header.get("alg", "HS256")

        if alg in ("RS256", "ES256") and settings.supabase_jwks_url:
            jwk_client = PyJWKClient(settings.supabase_jwks_url)
            signing_key = jwk_client.get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=[alg],
                audience=settings.supabase_jwt_audience,
            )
        elif settings.supabase_jwt_secret:
            payload = jwt.decode(
                token,
                settings.supabase_jwt_secret,
                algorithms=["HS256"],
                audience=settings.supabase_jwt_audience,
            )
        else:
            raise AppError(
                status_code=503,
                code="auth_not_configured",
                message="Authentication verification is not configured.",
            )
    except AppError:
        raise
    except jwt.PyJWTError as exc:
        raise AppError(
            status_code=401,
            code="invalid_token",
            message="Missing or invalid authentication token.",
        ) from exc

    sub = payload.get("sub")
    if not sub:
        raise AppError(
            status_code=401,
            code="invalid_token",
            message="Token missing subject claim.",
        )

    return AuthenticatedUser(user_id=str(sub), email=payload.get("email"))


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    settings: Annotated[Settings, Depends(get_settings)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthenticatedUser:
    if credentials is None or not credentials.credentials:
        raise AppError(
            status_code=401,
            code="missing_auth",
            message="Authentication credentials were not provided.",
        )
    user = verify_supabase_token(credentials.credentials, settings)
    # Same request-scoped session the route receives (FastAPI caches dependencies per
    # request), so every query in the route runs under this user's RLS context.
    bind_user_context(db, user.user_id)
    return user
