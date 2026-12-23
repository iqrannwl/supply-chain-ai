"""Reading and exporting the tenant audit log (Prompt 10).

Only tenant-wide ``audit:read`` (tenant_admin, auditor) may read it: audit events cross every
legal entity and site, so a scoped grant is not enough. Reading is not itself audited (it would
double the log on every page view); exports are.
"""

import csv
import io
import json
import uuid
from datetime import timedelta
from typing import Any

from scai.audit import recorder
from scai.audit import repository as repo
from scai.audit.schemas import EXPORT_COLUMNS, AuditEventOut, AuditFilter, ExportFormat
from scai.platform.database import DbRow
from scai.platform.security.authz import ForbiddenError, not_found, require_permission
from scai.platform.security.context import RequestContext
from scai.platform.security.permissions import Permission
from scai.platform.security.principal import ResourceScope
from scai.shared.errors import ApiError, ErrorCode, FieldError

MAX_EXPORT_ROWS = 50_000
MAX_EXPORT_SPAN = timedelta(days=366)
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _validation(field: str, message: str) -> ApiError:
    return ApiError(
        400,
        ErrorCode.VALIDATION_ERROR,
        "Validation error",
        errors=[FieldError(field=field, code=ErrorCode.VALIDATION_ERROR, message=message)],
    )


def _require_reader(ctx: RequestContext) -> None:
    require_permission(ctx.principal, Permission.AUDIT_READ)
    if not ctx.principal.allows(Permission.AUDIT_READ, ResourceScope()):
        raise ForbiddenError(Permission.AUDIT_READ, "the audit log needs tenant-wide audit:read")


def _check_range(f: AuditFilter) -> None:
    if f.occurred_from and f.occurred_to and f.occurred_from >= f.occurred_to:
        raise _validation("occurred_to", "must be later than occurred_from")


async def list_events(
    ctx: RequestContext, f: AuditFilter, *, before: uuid.UUID | None, limit: int
) -> list[DbRow]:
    _require_reader(ctx)
    _check_range(f)
    return await repo.list_events(ctx, f, before=before, limit=limit)


async def get_event(ctx: RequestContext, event_id: uuid.UUID) -> DbRow:
    _require_reader(ctx)
    row = await repo.find_event(ctx, event_id)
    if row is None:
        raise not_found("audit_event", event_id)
    return row


def _cell(value: Any) -> str:
    if value is None:
        return ""
    text = json.dumps(value, sort_keys=True) if isinstance(value, dict) else str(value)
    # Spreadsheet formula injection: a cell starting with = + - @ would run as a formula.
    return "'" + text if text.startswith(_FORMULA_START) else text


def _render(rows: list[AuditEventOut], fmt: ExportFormat) -> str:
    if fmt == "ndjson":
        return "".join(row.model_dump_json() + "\n" for row in rows)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(EXPORT_COLUMNS)
    for row in rows:
        data = row.model_dump(mode="json")
        writer.writerow([_cell(data[column]) for column in EXPORT_COLUMNS])
    return buffer.getvalue()


async def export_events(ctx: RequestContext, f: AuditFilter, fmt: ExportFormat) -> tuple[str, int]:
    """Synchronous export of one time range, newest first. Larger exports must be split; an
    asynchronous export to object storage arrives with tenant data export (Prompt 40/43)."""
    _require_reader(ctx)
    if f.occurred_from is None or f.occurred_to is None:
        raise _validation("occurred_from", "occurred_from and occurred_to are required for export")
    _check_range(f)
    if f.occurred_to - f.occurred_from > MAX_EXPORT_SPAN:
        raise _validation("occurred_to", "export at most 366 days at a time")
    rows = await repo.list_events(ctx, f, before=None, limit=MAX_EXPORT_ROWS)
    if len(rows) > MAX_EXPORT_ROWS:
        raise _validation(
            "occurred_from", f"more than {MAX_EXPORT_ROWS} events; export a shorter range"
        )
    events = [AuditEventOut.model_validate(r._mapping) for r in rows]
    await recorder.record(
        ctx,
        "audit.exported",
        "audit_event",
        None,
        change_summary={"format": fmt, "rows": len(events), "filters": f.as_summary()},
    )
    return _render(events, fmt), len(events)
