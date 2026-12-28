"""Entry point for analyst questions: deterministic safety checks, then Claude, then the
rule-based engine whenever Claude cannot give a verified answer."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Store
from app.services.analyst.agent import (
    INJECTION_PATTERNS,
    UNAVAILABLE_DATA_RE,
    UNSUPPORTED_METRIC_RE,
    _store_today,
    run_grounded_analyst,
)
from app.services.analyst.llm import LLMUnavailable, answer_with_claude

logger = logging.getLogger("insightos.analyst")

UNVERIFIED_NOTE = (
    "The AI-written answer could not be verified against your data, so this answer comes from "
    "InsightOS's rule-based analyst."
)


def _rules(db: Session, store: Store, question: str, today: date) -> dict[str, Any]:
    return {**run_grounded_analyst(db, store, question, today=today), "engine": "rules", "model": None}


def answer_question(
    db: Session,
    store: Store,
    question: str,
    settings: Settings,
    *,
    history: list[tuple[str, str]] | None = None,
    today: date | None = None,
    client: Any = None,
) -> dict[str, Any]:
    today = today or _store_today(store)
    # Refusals and unsupported metrics never reach the model: they are answered the same way
    # every time, whatever the model would have said.
    q_lower = question.lower()
    if INJECTION_PATTERNS.search(question) or UNSUPPORTED_METRIC_RE.search(q_lower) or UNAVAILABLE_DATA_RE.search(q_lower):
        return _rules(db, store, question, today)
    try:
        return answer_with_claude(
            db, store, question, settings, today=today, history=history, client=client
        )
    except LLMUnavailable as exc:
        if exc.reason not in ("disabled", "no_credential", "no_data"):
            logger.info("analyst_fallback reason=%s", exc.reason)
        result = _rules(db, store, question, today)
        if exc.reason == "ungrounded":
            result["limitations"] = [*result["limitations"], UNVERIFIED_NOTE]
        return result
