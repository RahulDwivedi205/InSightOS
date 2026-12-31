from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.ratelimit import get_rate_limiter
from app.auth.tenant import verify_store_access
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.pagination import PageParams, page_params
from app.db.session import get_db
from app.services import demo
from app.services.analyst import chat

router = APIRouter(tags=["analyst"])

CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
Db = Annotated[Session, Depends(get_db)]
Paging = Annotated[PageParams, Depends(page_params)]


class SessionCreate(BaseModel):
    title: str = Field(default="Analyst Conversation", min_length=1, max_length=200)


class MessageCreate(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class FeedbackCreate(BaseModel):
    rating: int = Field(ge=-1, le=1)
    reason: str | None = Field(default=None, max_length=1000)


@router.post("/stores/{store_id}/chat/sessions", status_code=status.HTTP_201_CREATED)
def create_chat_session(store_id: UUID, payload: SessionCreate, user: CurrentUser, db: Db) -> dict:
    ctx = verify_store_access(db, user.user_id, store_id, min_role="viewer")
    return chat.create_session(db, user, ctx.workspace_id, store_id, payload.title)


@router.get("/stores/{store_id}/chat/sessions")
def list_chat_sessions(store_id: UUID, user: CurrentUser, db: Db, page: Paging) -> dict:
    """The caller's own conversations about this store, newest first: {items, next_cursor}."""
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    items, cursor = chat.list_sessions(db, store_id, user.user_id, page)
    return {"items": items, "next_cursor": cursor}


@router.get("/chat/sessions/{session_id}/messages")
def list_chat_messages(session_id: UUID, user: CurrentUser, db: Db, page: Paging) -> dict:
    """The conversation's messages, oldest first: {items, next_cursor}."""
    session = chat.get_session(db, session_id)
    verify_store_access(db, user.user_id, session.store_id, min_role="viewer")
    chat.ensure_owner(session, user.user_id)
    items, cursor = chat.list_messages(db, session_id, page)
    return {"items": items, "next_cursor": cursor}


def _limit_questions(settings: Settings, user_id: str) -> None:
    """Per-user caps so one account (or a stolen token) cannot spend the month's LLM budget."""
    limiter = get_rate_limiter(settings.auth_rate_limit_backend, settings.redis_url)
    for window, limit in ((60, settings.analyst_questions_per_minute), (3600, settings.analyst_questions_per_hour)):
        if limiter.hit(f"analyst:{user_id}:{window}", window) > limit:
            raise AppError(
                status_code=429,
                code="rate_limited",
                message="You're asking questions faster than InsightOS allows. Wait a minute and try again.",
                headers={"Retry-After": str(window)},
            )


@router.post("/chat/sessions/{session_id}/messages")
def post_chat_message(
    session_id: UUID,
    payload: MessageCreate,
    user: CurrentUser,
    db: Db,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    session = chat.get_session(db, session_id)
    verify_store_access(db, user.user_id, session.store_id, min_role="viewer")
    chat.ensure_owner(session, user.user_id)
    _limit_questions(settings, user.user_id)
    return chat.ask(db, session, payload.question, settings, allow_llm=not demo.is_guest(db, user.user_id))


@router.post("/chat/messages/{message_id}/feedback", status_code=status.HTTP_201_CREATED)
def record_message_feedback(message_id: UUID, payload: FeedbackCreate, user: CurrentUser, db: Db) -> dict:
    msg = chat.get_message(db, message_id)
    verify_store_access(db, user.user_id, msg.store_id, min_role="viewer")
    return chat.record_feedback(db, msg, user.user_id, payload.rating, payload.reason)
