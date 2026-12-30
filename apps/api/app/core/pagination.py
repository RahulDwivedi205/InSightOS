"""Cursor (keyset) pagination for every list endpoint.

Request:  ?limit=50&cursor=<next_cursor from the previous page>
Response: {"items": [...], "next_cursor": "<opaque>" | null}

The cursor encodes the sort value and id of the last item, and the next page continues
strictly after it. Unlike offsets, rows inserted meanwhile never shift a page, and a deep page
costs the same as the first.
"""

import base64
import json
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any, Generic, TypeVar

from fastapi import Query
from pydantic import BaseModel
from sqlalchemy import Select, and_, or_
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.core.errors import AppError

T = TypeVar("T")
DEFAULT_LIMIT = 50
MAX_LIMIT = 100


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None = None


@dataclass(frozen=True)
class PageParams:
    limit: int = DEFAULT_LIMIT
    cursor: str | None = None


def page_params(
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT, description="Items per page.")] = DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query(max_length=512, description="next_cursor of the previous page.")] = None,
) -> PageParams:
    return PageParams(limit=limit, cursor=cursor)


def _encode(value: Any, row_id: Any) -> str:
    raw = json.dumps([value.isoformat() if isinstance(value, date | datetime) else value, str(row_id)])
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _parse(column: InstrumentedAttribute, raw: Any) -> Any:
    python_type = column.type.python_type
    if python_type is datetime:
        return datetime.fromisoformat(raw)
    if python_type is date:
        return date.fromisoformat(raw)
    if python_type is uuid.UUID:
        return uuid.UUID(raw)
    return python_type(raw)


def _decode(cursor: str, sort: InstrumentedAttribute, id_col: InstrumentedAttribute) -> tuple[Any, Any]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        value, row_id = json.loads(base64.urlsafe_b64decode(padded))
        return _parse(sort, value), _parse(id_col, row_id)
    except (ValueError, TypeError) as exc:
        raise AppError(400, "invalid_cursor", "The cursor is not valid. Start again from the first page.") from exc


def paginate(
    db: Session,
    stmt: Select,
    params: PageParams,
    *,
    sort: InstrumentedAttribute,
    id_col: InstrumentedAttribute,
    descending: bool = True,
    row_key: Callable[[Any], tuple[Any, Any]] | None = None,
    scalars: bool = True,
) -> tuple[Sequence[Any], str | None]:
    """Run `stmt` ordered by (sort, id) for one page; return (rows, next_cursor).

    `row_key` gives (sort value, id) for a row when rows are tuples (scalars=False)."""
    if params.cursor:
        value, row_id = _decode(params.cursor, sort, id_col)
        if descending:
            stmt = stmt.where(or_(sort < value, and_(sort == value, id_col < row_id)))
        else:
            stmt = stmt.where(or_(sort > value, and_(sort == value, id_col > row_id)))
    order = (sort.desc(), id_col.desc()) if descending else (sort.asc(), id_col.asc())
    result = db.execute(stmt.order_by(*order).limit(params.limit + 1))
    rows = list(result.scalars() if scalars else result.all())
    if len(rows) <= params.limit:
        return rows, None
    rows = rows[: params.limit]
    last = rows[-1]
    key = row_key(last) if row_key else (getattr(last, sort.key), getattr(last, id_col.key))
    return rows, _encode(*key)
