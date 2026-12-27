from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth.identity import AuthenticatedUser
from app.auth.tokens import verify_access_token
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import bind_user_context, get_db

__all__ = ["AuthenticatedUser", "get_current_user"]

bearer_scheme = HTTPBearer(auto_error=False)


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
    user = verify_access_token(credentials.credentials, settings)
    # Same request-scoped session the route receives (FastAPI caches dependencies per
    # request), so every query in the route runs under this user's RLS context.
    bind_user_context(db, user.user_id)
    return user
