"""Keyset pagination on (created_at, id), newest first (spec 4.12).

The cursor is opaque to clients: ``<created_at isoformat>~<id>``. Ordering by the random
UUID alone would not be chronological; the id only breaks ties in the same microsecond.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Select, and_, or_

from app.core.errors import AppError


def encode(created: datetime, row_id: uuid.UUID) -> str:
    return f"{created.isoformat()}~{row_id}"


def apply[Q: Select](  # type: ignore[type-arg]
    query: Q, created_col: Any, id_col: Any, before: str | None, limit: int
) -> Q:
    query = query.order_by(created_col.desc(), id_col.desc()).limit(limit)
    if not before:
        return query
    try:
        stamp, raw_id = before.split("~", 1)
        created, row_id = datetime.fromisoformat(stamp), uuid.UUID(raw_id)
    except ValueError as exc:
        raise AppError("invalid_cursor", "Invalid pagination cursor", 422) from exc
    return query.where(or_(created_col < created, and_(created_col == created, id_col < row_id)))
