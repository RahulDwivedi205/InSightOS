"""Mechanical grounding check for model-written answers (PRD §8: numeric output values must match
tool output, after defined rounding).

Every number in the answer must be one the tools returned, written to any precision that rounds
from it. Dates are checked separately: an ISO date must be one that appears in the tool calls or
results. Anything else is reported as unsupported, and the caller regenerates once or falls back
to the deterministic engine.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

# ISO dates are removed before numbers are read, so 2026-12-01 is not read as 2026, 12, 1.
_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
# A number as people write it: optional sign, thousands separators, decimals.
_NUMBER = re.compile(r"(?<![\w.])[-−+]?\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|(?<![\w.])[-−+]?\d+(?:\.\d+)?")
# Phrases whose numbers are fixed wording, not data (e.g. "80% interval").
_FIXED_NUMBERS = {80.0, 100.0}


def _walk_numbers(value: Any, out: set[float], list_lengths: list[int]) -> None:
    if isinstance(value, bool):
        return
    if isinstance(value, int | float):
        out.add(float(value))
    elif isinstance(value, dict):
        for v in value.values():
            _walk_numbers(v, out, list_lengths)
    elif isinstance(value, list | tuple):
        out.add(float(len(value)))  # "3 alerts", "top 5 products"
        list_lengths.append(len(value))
        for v in value:
            _walk_numbers(v, out, list_lengths)
    elif isinstance(value, str):
        for d in _ISO_DATE.findall(value):
            out.add(float(d[:4]))  # "in 2026"


def _walk_dates(value: Any, out: set[str]) -> None:
    if isinstance(value, dict):
        for v in value.values():
            _walk_dates(v, out)
    elif isinstance(value, list | tuple):
        for v in value:
            _walk_dates(v, out)
    elif isinstance(value, str):
        out.update(_ISO_DATE.findall(value))


def allowed_values(sources: Iterable[Any]) -> tuple[set[float], set[str]]:
    """Numbers and ISO dates the answer may use, from tool inputs and the model-facing results."""
    numbers: set[float] = set(_FIXED_NUMBERS)
    dates: set[str] = set()
    list_lengths: list[int] = []
    for src in sources:
        _walk_numbers(src, numbers, list_lengths)
        _walk_dates(src, dates)
    # Rank positions ("1.", "2.", "3.") within the longest list a tool returned.
    numbers.update(float(i) for i in range(1, min(max(list_lengths, default=0), 50) + 1))
    return numbers, dates


def _decimals(token: str) -> int:
    return len(token.split(".", 1)[1]) if "." in token else 0


def _matches(token: str, allowed: set[float]) -> bool:
    cleaned = token.replace(",", "").replace("−", "-").lstrip("+")
    try:
        value = abs(float(cleaned))
    except ValueError:
        return True
    # Written to `places` decimals, the answer may round the source value either way at .5.
    tolerance = 0.5 * 10 ** -_decimals(cleaned) + 1e-9
    return any(abs(abs(candidate) - value) <= tolerance for candidate in allowed)


def unsupported_claims(answer: str, sources: Iterable[Any], question: str = "") -> list[str]:
    """Numbers and dates in `answer` that no tool call or result supports. Empty means grounded.

    Numbers the user wrote in the question count as supported (e.g. "next 14 days")."""
    numbers, dates = allowed_values(sources)
    for token in _NUMBER.findall(_ISO_DATE.sub(" ", question)):
        try:
            numbers.add(abs(float(token.replace(",", "").replace("−", "-"))))
        except ValueError:
            pass
    problems: list[str] = []
    for d in _ISO_DATE.findall(answer):
        if d not in dates and d not in question:
            problems.append(d)
    text = _ISO_DATE.sub(" ", answer)
    for token in _NUMBER.findall(text):
        if not _matches(token, numbers):
            problems.append(token)
    return problems
