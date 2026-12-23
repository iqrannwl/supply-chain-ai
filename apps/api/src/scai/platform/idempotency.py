"""Idempotency keys (API standards §6.1).

A key is scoped to (tenant, principal, key) and stored **in the same transaction** as the effect:

- first request: the key row is inserted, the command runs, the response is stored with it;
- a retry with the same key and the same request: the stored status and body are returned with
  ``Idempotent-Replayed: true`` and nothing runs again;
- the same key with a different request: ``422 IDEMPOTENCY_KEY_REUSED``;
- a retry while the first request is still running waits on the unique index, then replays;
- if the first request fails, its transaction (and the key) rolls back, so a retry runs normally.

Keys expire after 24 hours; an expired key is reused as if new.
"""

import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import Column, DateTime, Integer, Table, Text, Uuid, select, text, update
from sqlalchemy.dialects.postgresql import JSONB, insert

from scai.platform.concurrency import etag
from scai.platform.database import metadata
from scai.platform.security.context import RequestContext
from scai.shared.errors import ApiError, ErrorCode
from scai.shared.ids import uuid7

idempotency_key = Table(
    "idempotency_key",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("principal_id", Uuid, nullable=False),
    Column("key", Text, nullable=False),
    Column("request_hash", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("response_status", Integer, nullable=True),
    Column("response_body", JSONB, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
)

_KEY = re.compile(r"^[\x21-\x7e]{1,128}$")
IdempotencyKey = Annotated[
    str | None,
    Header(
        alias="Idempotency-Key",
        description="Client-generated key (≤ 128 printable characters); retries replay the result",
    ),
]


def request_hash(request: Request, payload: BaseModel | None) -> str:
    body = payload.model_dump(mode="json") if payload is not None else None
    canonical = json.dumps(
        [request.method, request.url.path, str(request.url.query), body],
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


async def _claim(ctx: RequestContext, key: str, digest: str) -> JSONResponse | None:
    """Returns a replay response, or None when this request should run."""
    if not _KEY.fullmatch(key):
        raise ApiError(
            400,
            ErrorCode.VALIDATION_ERROR,
            "Validation error",
            "Idempotency-Key must be 1-128 printable ASCII characters",
        )
    p = ctx.principal
    t = idempotency_key.c
    inserted = await ctx.db.execute(
        insert(idempotency_key)
        .values(
            id=uuid7(),
            tenant_id=p.tenant_id,
            principal_id=p.user_id,
            key=key,
            request_hash=digest,
            status="in_progress",
        )
        .on_conflict_do_nothing(index_elements=["tenant_id", "principal_id", "key"])
        .returning(t.id)
    )
    if inserted.first() is not None:
        return None
    row = (
        await ctx.db.execute(
            select(idempotency_key)
            .where(t.tenant_id == p.tenant_id, t.principal_id == p.user_id, t.key == key)
            .with_for_update()
        )
    ).one()
    expired = await ctx.db.execute(select(t.expires_at < text("now()")).where(t.id == row.id))
    if expired.scalar_one():
        await ctx.db.execute(
            update(idempotency_key)
            .where(t.id == row.id)
            .values(
                request_hash=digest,
                status="in_progress",
                response_status=None,
                response_body=None,
                created_at=text("now()"),
                expires_at=text("now() + interval '24 hours'"),
            )
        )
        return None
    if row.request_hash != digest:
        raise ApiError(
            422,
            ErrorCode.IDEMPOTENCY_KEY_REUSED,
            "Idempotency key reused",
            "this Idempotency-Key was already used for a different request",
        )
    if row.status != "completed":
        raise ApiError(
            409,
            ErrorCode.IDEMPOTENCY_IN_PROGRESS,
            "Request in progress",
            "a request with this Idempotency-Key is still running",
            retryable=True,
        )
    return _response(row.response_status, row.response_body, replayed=True)


def _response(status: int, body: Any, *, replayed: bool) -> JSONResponse:
    headers = {"Idempotent-Replayed": "true"} if replayed else {}
    if isinstance(body, dict) and isinstance(body.get("version"), int):
        headers["ETag"] = etag(body["version"])
    return JSONResponse(body, status_code=status, headers=headers)


async def run(
    ctx: RequestContext,
    request: Request,
    key: str | None,
    payload: BaseModel | None,
    status_code: int,
    produce: Callable[[], Awaitable[BaseModel]],
) -> JSONResponse:
    """Run a command once per key. Without a key the command simply runs."""
    digest = request_hash(request, payload)
    if key is not None:
        replay = await _claim(ctx, key, digest)
        if replay is not None:
            return replay
    body = (await produce()).model_dump(mode="json")
    if key is not None:
        t = idempotency_key.c
        await ctx.db.execute(
            update(idempotency_key)
            .where(
                t.tenant_id == ctx.principal.tenant_id,
                t.principal_id == ctx.principal.user_id,
                t.key == key,
            )
            .values(status="completed", response_status=status_code, response_body=body)
        )
    return _response(status_code, body, replayed=False)
