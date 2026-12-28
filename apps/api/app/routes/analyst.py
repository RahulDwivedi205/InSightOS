from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.ratelimit import get_rate_limiter
from app.auth.tenant import verify_store_access
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.models import ChatMessage, ChatSession, Feedback, Store, User
from app.services.analyst.service import answer_question

router = APIRouter(tags=["analyst"])


class SessionCreate(BaseModel):
    title: str = Field(default="Analyst Conversation", min_length=1, max_length=200)


class MessageCreate(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class FeedbackCreate(BaseModel):
    rating: int = Field(ge=-1, le=1)
    reason: str | None = Field(default=None, max_length=1000)


@router.post("/stores/{store_id}/chat/sessions", status_code=status.HTTP_201_CREATED)
def create_chat_session(
    store_id: UUID,
    payload: SessionCreate,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    ctx = verify_store_access(db, user.user_id, store_id, min_role="viewer")
    if db.get(User, user.user_id) is None:
        db.add(User(id=user.user_id, display_name=user.email))
        db.flush()

    session = ChatSession(
        workspace_id=ctx.workspace_id,
        store_id=store_id,
        user_id=user.user_id,
        title=payload.title.strip(),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return {
        "id": str(session.id),
        "store_id": str(session.store_id),
        "title": session.title,
        "created_at": session.created_at.isoformat(),
    }


@router.get("/stores/{store_id}/chat/sessions")
def list_chat_sessions(
    store_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    verify_store_access(db, user.user_id, store_id, min_role="viewer")
    rows = (
        db.execute(
            select(ChatSession)
            .where(ChatSession.store_id == store_id, ChatSession.user_id == user.user_id)
            .order_by(ChatSession.created_at.desc())
        )
        .scalars()
        .all()
    )
    return {
        "items": [
            {
                "id": str(s.id),
                "title": s.title,
                "created_at": s.created_at.isoformat(),
            }
            for s in rows
        ]
    }


@router.get("/chat/sessions/{session_id}/messages")
def list_chat_messages(
    session_id: UUID,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    session = db.get(ChatSession, session_id)
    if session is None:
        raise AppError(status_code=404, code="resource_not_found", message="Chat session not found.")
    verify_store_access(db, user.user_id, session.store_id, min_role="viewer")

    rows = (
        db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.asc())
        )
        .scalars()
        .all()
    )
    return {
        "items": [
            {
                "id": str(m.id),
                "role": m.role,
                "content": m.content,
                "evidence": m.citations,
                "trace_id": m.trace_id,
                "created_at": m.created_at.isoformat(),
            }
            for m in rows
        ]
    }


def _limit_questions(settings: Settings, user_id: str) -> None:
    """Per-user caps so one account (or a stolen token) cannot spend the month's LLM budget."""
    limiter = get_rate_limiter(settings.auth_rate_limit_backend, settings.redis_url)
    for window, limit in ((60, settings.analyst_questions_per_minute), (3600, settings.analyst_questions_per_hour)):
        if limiter.hit(f"analyst:{user_id}:{window}", window) > limit:
            raise AppError(
                status_code=429,
                code="rate_limited",
                message="You're asking questions faster than InsightOS allows. Wait a minute and try again.",
            )


@router.post("/chat/sessions/{session_id}/messages")
def post_chat_message(
    session_id: UUID,
    payload: MessageCreate,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict:
    session = db.get(ChatSession, session_id)
    if session is None:
        raise AppError(status_code=404, code="resource_not_found", message="Chat session not found.")
    verify_store_access(db, user.user_id, session.store_id, min_role="viewer")
    if session.user_id != user.user_id:
        raise AppError(status_code=404, code="resource_not_found", message="Chat session not found.")
    _limit_questions(settings, user.user_id)
    store = db.get(Store, session.store_id)
    assert store is not None

    # Earlier turns of this conversation, oldest first, so follow-up questions have context.
    earlier = (
        db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session.id)
            .order_by(ChatMessage.created_at.desc())
            .limit(12)
        )
        .scalars()
        .all()
    )
    history: list[tuple[str, str]] = []
    pending_answer: str | None = None
    for m in earlier:  # newest first: pair each assistant answer with the question before it
        if m.role == "assistant":
            pending_answer = m.content
        elif m.role == "user" and pending_answer is not None:
            history.append((m.content, pending_answer))
            pending_answer = None
    history.reverse()

    user_msg = ChatMessage(
        workspace_id=session.workspace_id,
        store_id=session.store_id,
        session_id=session.id,
        role="user",
        content=payload.question,
        citations=[],
    )
    db.add(user_msg)
    db.flush()

    result = answer_question(db, store, payload.question, settings, history=history)

    assistant_msg = ChatMessage(
        workspace_id=session.workspace_id,
        store_id=session.store_id,
        session_id=session.id,
        role="assistant",
        content=result["answer"],
        citations=result["evidence"],
        trace_id=result["trace_id"],
    )
    db.add(assistant_msg)
    db.commit()
    db.refresh(assistant_msg)

    return {
        "message_id": str(assistant_msg.id),
        "answer": result["answer"],
        "evidence": result["evidence"],
        "limitations": result["limitations"],
        "status": result["status"],
        "trace_id": result["trace_id"],
        "engine": result.get("engine", "rules"),
        "model": result.get("model"),
    }


@router.post("/chat/messages/{message_id}/feedback", status_code=status.HTTP_201_CREATED)
def record_message_feedback(
    message_id: UUID,
    payload: FeedbackCreate,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    msg = db.get(ChatMessage, message_id)
    if msg is None:
        raise AppError(status_code=404, code="resource_not_found", message="Message not found.")
    verify_store_access(db, user.user_id, msg.store_id, min_role="viewer")

    fb = Feedback(
        workspace_id=msg.workspace_id,
        store_id=msg.store_id,
        user_id=user.user_id,
        message_id=msg.id,
        rating=payload.rating,
        reason=payload.reason,
    )
    db.add(fb)
    db.commit()
    db.refresh(fb)
    return {"id": str(fb.id), "rating": fb.rating}
