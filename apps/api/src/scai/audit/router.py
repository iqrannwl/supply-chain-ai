"""Audit log endpoints (endpoint catalogue §1: GET /audit-events)."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response
from pydantic import AwareDatetime

from scai.audit import service
from scai.audit.schemas import (
    AuditEventOut,
    AuditEventPage,
    AuditFilter,
    ExportFormat,
    Outcome,
    Source,
)
from scai.identity.dependencies import Ctx
from scai.platform.pagination import Cursor, Limit, decode_cursor, page_info

router = APIRouter(prefix="/api/v1", tags=["audit"])
_ACCESS = {"x-permission": "audit:read", "x-access": "read", "x-scope": "T"}
ActionFilter = Annotated[
    str | None,
    Query(
        pattern=r"^[a-z_]+(\.[a-z_]+)*(\.\*)?$",
        max_length=100,
        description="Exact action code, or a prefix such as `auth.*`",
    ),
]
ResourceType = Annotated[str | None, Query(pattern=r"^[a-z_]{1,64}$")]


def _filter(
    actor_id: uuid.UUID | None,
    action: str | None,
    resource_type: str | None,
    resource_id: uuid.UUID | None,
    outcome: Outcome | None,
    source: Source | None,
    occurred_from: datetime | None,
    occurred_to: datetime | None,
) -> AuditFilter:
    return AuditFilter(
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        source=source,
        occurred_from=occurred_from,
        occurred_to=occurred_to,
    )


@router.get("/audit-events", openapi_extra=_ACCESS)
async def list_audit_events(
    ctx: Ctx,
    actor_id: uuid.UUID | None = None,
    action: ActionFilter = None,
    resource_type: ResourceType = None,
    resource_id: uuid.UUID | None = None,
    outcome: Outcome | None = None,
    source: Source | None = None,
    occurred_from: AwareDatetime | None = None,
    occurred_to: AwareDatetime | None = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> AuditEventPage:
    """Newest first. Times must include a timezone offset; `occurred_to` is exclusive."""
    f = _filter(
        actor_id, action, resource_type, resource_id, outcome, source, occurred_from, occurred_to
    )
    rows = await service.list_events(ctx, f, before=decode_cursor(cursor), limit=limit)
    data = [AuditEventOut.model_validate(r._mapping) for r in rows[:limit]]
    return AuditEventPage(
        data=data, page=page_info([d.id for d in data], limit, has_more=len(rows) > limit)
    )


_EXPORT_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "description": "The events as CSV or newline-delimited JSON (attachment)",
        "content": {"text/csv": {}, "application/x-ndjson": {}},
    }
}


@router.get(
    "/audit-events:export",
    openapi_extra=_ACCESS,
    response_class=Response,
    responses=_EXPORT_RESPONSES,
)
async def export_audit_events(
    ctx: Ctx,
    occurred_from: AwareDatetime,
    occurred_to: AwareDatetime,
    format: ExportFormat = "csv",
    actor_id: uuid.UUID | None = None,
    action: ActionFilter = None,
    resource_type: ResourceType = None,
    resource_id: uuid.UUID | None = None,
    outcome: Outcome | None = None,
    source: Source | None = None,
) -> Response:
    """At most 366 days and 50,000 events per export. Every export is itself audited."""
    f = _filter(
        actor_id, action, resource_type, resource_id, outcome, source, occurred_from, occurred_to
    )
    body, rows = await service.export_events(ctx, f, format)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    media = "text/csv; charset=utf-8" if format == "csv" else "application/x-ndjson"
    return Response(
        content=body,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="audit-events-{stamp}.{format}"',
            "Cache-Control": "no-store",
            "X-Row-Count": str(rows),
        },
    )


@router.get("/audit-events/{event_id}", openapi_extra=_ACCESS)
async def get_audit_event(ctx: Ctx, event_id: uuid.UUID) -> AuditEventOut:
    return AuditEventOut.model_validate((await service.get_event(ctx, event_id))._mapping)
