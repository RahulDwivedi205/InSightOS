"""Deterministic reporting-period extraction for analyst questions.

All returned periods are [start, end_exclusive) in store-local calendar dates. Dates a user
writes are inclusive ("December 1 to 7" includes the 7th), so end_exclusive is the day after.
Relative phrases ("last week") are anchored to the store's local `today`.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta

_MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9, "october": 10,
    "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}  # fmt: skip
_MONTH_RE = r"(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?"
_ORD = r"(?:st|nd|rd|th)?"
_SEP = r"\s*(?:-|–|—|to|through|until|and)\s*"

ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
# "December 1 to 7, 2026" / "Dec 1-7 2026"
SAME_MONTH_RANGE_RE = re.compile(
    rf"\b{_MONTH_RE}\s+(\d{{1,2}}){_ORD}{_SEP}(\d{{1,2}}){_ORD}\b(?:,?\s+(\d{{4}}))?",
    re.IGNORECASE,
)
# "December 1, 2026" / "Dec 1"
MONTH_DAY_RE = re.compile(
    rf"\b{_MONTH_RE}\s+(\d{{1,2}}){_ORD}\b(?:,?\s+(\d{{4}}))?", re.IGNORECASE
)
# "in November 2026" / "for November"
MONTH_ONLY_RE = re.compile(rf"\b(?:in|for|during)\s+{_MONTH_RE}(?:\s+(\d{{4}}))?\b", re.IGNORECASE)
LAST_N_DAYS_RE = re.compile(r"\b(?:last|past|previous)\s+(\d{1,3})\s+days?\b", re.IGNORECASE)


@dataclass(frozen=True)
class Period:
    start: date
    end_exclusive: date
    label: str

    @property
    def end_inclusive(self) -> date:
        return self.end_exclusive - timedelta(days=1)

    @property
    def days(self) -> int:
        return (self.end_exclusive - self.start).days

    def previous(self) -> "Period":
        """The immediately preceding period of equal length."""
        return Period(self.start - timedelta(days=self.days), self.start, "previous period")

    def describe(self) -> str:
        if self.days == 1:
            return self.start.isoformat()
        return f"{self.start.isoformat()} to {self.end_inclusive.isoformat()}"


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _infer_year(month: int, day: int, today: date) -> int:
    """A date written without a year means its most recent occurrence on or before today."""
    candidate = _safe_date(today.year, month, day)
    if candidate is not None and candidate > today:
        return today.year - 1
    return today.year


def _month_period(year: int, month: int, label: str) -> Period:
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return Period(start, end, label)


def _inclusive(d1: date, d2: date, label: str) -> Period | None:
    if d2 < d1:
        return None
    return Period(d1, d2 + timedelta(days=1), label)


def parse_period(question: str, today: date) -> Period | None:
    """Return the period the question names, or None if it names none."""
    q = question.lower()

    iso = ISO_DATE_RE.findall(question)
    if iso:
        try:
            dates = [date.fromisoformat(s) for s in iso[:2]]
        except ValueError:
            return None
        if len(dates) == 2:
            return _inclusive(dates[0], dates[1], "requested range")
        return Period(dates[0], dates[0] + timedelta(days=1), "requested day")

    m = SAME_MONTH_RANGE_RE.search(question)
    if m:
        month = _MONTHS[m.group(1).lower()]
        d1, d2 = int(m.group(2)), int(m.group(3))
        year = int(m.group(4)) if m.group(4) else _infer_year(month, d1, today)
        a, b = _safe_date(year, month, d1), _safe_date(year, month, d2)
        if a and b:
            return _inclusive(a, b, "requested range")

    md = MONTH_DAY_RE.findall(question)
    if md:
        parsed: list[date] = []
        for mon, day, yr in md[:2]:
            month = _MONTHS[mon.lower()]
            year = int(yr) if yr else _infer_year(month, int(day), today)
            d = _safe_date(year, month, int(day))
            if d:
                parsed.append(d)
        if len(parsed) == 2:
            return _inclusive(parsed[0], parsed[1], "requested range")
        if len(parsed) == 1:
            return Period(parsed[0], parsed[0] + timedelta(days=1), "requested day")

    mo = MONTH_ONLY_RE.search(question)
    if mo:
        month = _MONTHS[mo.group(1).lower()]
        year = int(mo.group(2)) if mo.group(2) else _infer_year(month, 1, today)
        return _month_period(year, month, "requested month")

    n = LAST_N_DAYS_RE.search(q)
    if n:
        days = int(n.group(1))
        if days >= 1:
            # Complete days only: the trailing N days ending yesterday.
            return Period(today - timedelta(days=days), today, f"last {days} days")

    if "yesterday" in q:
        return Period(today - timedelta(days=1), today, "yesterday")
    if "today" in q:
        return Period(today, today + timedelta(days=1), "today")
    if re.search(r"\b(?:last|previous|past)\s+week\b", q):
        this_monday = today - timedelta(days=today.weekday())
        return Period(this_monday - timedelta(days=7), this_monday, "last week")
    if re.search(r"\bthis\s+week\b", q):
        this_monday = today - timedelta(days=today.weekday())
        return Period(this_monday, today + timedelta(days=1), "this week")
    if re.search(r"\b(?:last|previous|past)\s+month\b", q):
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        return _month_period(last_prev.year, last_prev.month, "last month")
    if re.search(r"\bthis\s+month\b", q):
        return Period(today.replace(day=1), today + timedelta(days=1), "this month")

    return None
