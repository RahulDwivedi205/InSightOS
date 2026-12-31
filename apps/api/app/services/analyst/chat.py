"""Analyst conversations: sessions, messages, answers and feedback. Each session belongs to
the user who started it; other members of the workspace cannot read it."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.identity import AuthenticatedUser
from app.core.config import Settings
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate
from app.models import ChatMessage, ChatSession, Feedback, Store, User
from app.services.analyst.service import answer_question

HISTORY_MESSAGES = 12


def _session_out(s: ChatSession) -> dict:
    return {"id": str(s.id), "store_id": str(s.store_id), "title": s.title, "created_at": s.created_at.isoformat()}


def _message_out(m: ChatMessage) -> dict:
    return {
        "id": str(m.id),
        "role": m.role,
        "content": m.content,
        "evidence": m.citations,
        "trace_id": m.trace_id,
        "created_at": m.created_at.isoformat(),
    }


def create_session(db: Session, user: AuthenticatedUser, workspace_id: UUID, store_id: UUID, title: str) -> dict:
    if db.get(User, user.user_id) is None:
        db.add(User(id=user.user_id, display_name=user.email))
        db.flush()
    session = ChatSession(workspace_id=workspace_id, store_id=store_id, user_id=user.user_id, title=title.strip())
    db.add(session)
    db.commit()
    db.refresh(session)
    return _session_out(session)


def list_sessions(db: Session, store_id: UUID, user_id: str, page: PageParams) -> tuple[list[dict], str | None]:
    stmt = select(ChatSession).where(ChatSession.store_id == store_id, ChatSession.user_id == user_id)
    rows, cursor = paginate(db, stmt, page, sort=ChatSession.created_at, id_col=ChatSession.id)
    return [_session_out(s) for s in rows], cursor


def get_session(db: Session, session_id: UUID) -> ChatSession:
    session = db.get(ChatSession, session_id)
    if session is None:
        raise AppError(status_code=404, code="resource_not_found", message="Chat session not found.")
    return session


def ensure_owner(session: ChatSession, user_id: str) -> None:
    if session.user_id != user_id:  # 404, not 403: don't reveal other people's sessions
        raise AppError(status_code=404, code="resource_not_found", message="Chat session not found.")


def list_messages(db: Session, session_id: UUID, page: PageParams) -> tuple[list[dict], str | None]:
    """Oldest first, as the conversation reads."""
    stmt = select(ChatMessage).where(ChatMessage.session_id == session_id)
    rows, cursor = paginate(db, stmt, page, sort=ChatMessage.created_at, id_col=ChatMessage.id, descending=False)
    return [_message_out(m) for m in rows], cursor


def _history(db: Session, session_id: UUID) -> list[tuple[str, str]]:
    """Earlier (question, answer) pairs, oldest first, so follow-up questions have context."""
    earlier = db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.desc())
        .limit(HISTORY_MESSAGES)
    ).scalars().all()
    history: list[tuple[str, str]] = []
    pending_answer: str | None = None
    for m in earlier:  # newest first: pair each assistant answer with the question before it
        if m.role == "assistant":
            pending_answer = m.content
        elif m.role == "user" and pending_answer is not None:
            history.append((m.content, pending_answer))
            pending_answer = None
    history.reverse()
    return history


def ask(db: Session, session: ChatSession, question: str, settings: Settings, *, allow_llm: bool = True) -> dict:
    store = db.get(Store, session.store_id)
    if store is None:
        raise AppError(status_code=404, code="resource_not_found", message="Store not found.")
    history = _history(db, session.id)
    common = {"workspace_id": session.workspace_id, "store_id": session.store_id, "session_id": session.id}
    db.add(ChatMessage(**common, role="user", content=question, citations=[]))
    db.flush()

    result = answer_question(db, store, question, settings, history=history, allow_llm=allow_llm)

    answer = ChatMessage(
        **common, role="assistant", content=result["answer"], citations=result["evidence"], trace_id=result["trace_id"]
    )
    db.add(answer)
    db.commit()
    db.refresh(answer)
    return {
        "message_id": str(answer.id),
        "answer": result["answer"],
        "evidence": result["evidence"],
        "limitations": result["limitations"],
        "status": result["status"],
        "trace_id": result["trace_id"],
        "engine": result.get("engine", "rules"),
        "model": result.get("model"),
    }


def get_message(db: Session, message_id: UUID) -> ChatMessage:
    msg = db.get(ChatMessage, message_id)
    if msg is None:
        raise AppError(status_code=404, code="resource_not_found", message="Message not found.")
    return msg


def record_feedback(db: Session, msg: ChatMessage, user_id: str, rating: int, reason: str | None) -> dict:
    fb = Feedback(
        workspace_id=msg.workspace_id, store_id=msg.store_id, user_id=user_id,
        message_id=msg.id, rating=rating, reason=reason,
    )
    db.add(fb)
    db.commit()
    db.refresh(fb)
    return {"id": str(fb.id), "rating": fb.rating}
