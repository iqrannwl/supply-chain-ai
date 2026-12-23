"""Cursor pagination (API standards §4). Rows are ordered by their UUIDv7 id, which is
time-ordered, so ``id > after`` is a stable keyset. The cursor only moves a caller within rows its
scope filter already allows; it carries no authority."""

import base64
import binascii
import json
import uuid
from typing import Annotated

from fastapi import Query
from pydantic import BaseModel, ConfigDict

from scai.shared.errors import ApiError, ErrorCode

Limit = Annotated[int, Query(ge=1, le=200)]
Cursor = Annotated[str | None, Query(max_length=200)]


class PageInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    next_cursor: str | None
    limit: int


def encode_cursor(last_id: uuid.UUID) -> str:
    raw = json.dumps({"after": str(last_id)}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def decode_cursor(cursor: str | None) -> uuid.UUID | None:
    if cursor is None:
        return None
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        return uuid.UUID(json.loads(raw)["after"])
    except (binascii.Error, ValueError, KeyError, TypeError):
        raise ApiError(400, ErrorCode.INVALID_CURSOR, "Invalid cursor") from None


def page_info(ids: list[uuid.UUID], limit: int, *, has_more: bool) -> PageInfo:
    return PageInfo(next_cursor=encode_cursor(ids[-1]) if has_more and ids else None, limit=limit)


def encode_keyset(sort_value: str | None, last_id: uuid.UUID) -> str:
    """Cursor for lists sorted by a column other than id: the last row's sort value and id."""
    raw = json.dumps({"k": sort_value, "after": str(last_id)}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def decode_keyset(cursor: str | None) -> tuple[str | None, uuid.UUID] | None:
    if cursor is None:
        return None
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        data = json.loads(raw)
        key = data["k"]
        if key is not None and not isinstance(key, str):
            raise TypeError
        return key, uuid.UUID(data["after"])
    except (binascii.Error, ValueError, KeyError, TypeError):
        raise ApiError(400, ErrorCode.INVALID_CURSOR, "Invalid cursor") from None
