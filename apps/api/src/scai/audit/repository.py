"""Audit log queries. Always filtered by the caller's tenant (row-level security is the second
layer). Newest first, keyset-paged by the time-ordered UUIDv7 id."""

import uuid

from sqlalchemy import ColumnElement, select

from scai.audit.schemas import AuditFilter
from scai.audit.tables import audit_event
from scai.platform.database import DbRow
from scai.platform.security.context import RequestContext


def _conditions(ctx: RequestContext, f: AuditFilter) -> list[ColumnElement[bool]]:
    c = audit_event.c
    where: list[ColumnElement[bool]] = [c.tenant_id == ctx.principal.tenant_id]
    if f.actor_id is not None:
        where.append(c.actor_id == f.actor_id)
    if f.action is not None:
        if f.action.endswith(".*"):
            # Prefix match; the action format is ^[a-z_]+(\.[a-z_]+)+$, so no LIKE wildcards.
            where.append(c.action.startswith(f.action[:-1], autoescape=True))
        else:
            where.append(c.action == f.action)
    if f.resource_type is not None:
        where.append(c.resource_type == f.resource_type)
    if f.resource_id is not None:
        where.append(c.resource_id == f.resource_id)
    if f.outcome is not None:
        where.append(c.outcome == f.outcome)
    if f.source is not None:
        where.append(c.source == f.source)
    if f.occurred_from is not None:
        where.append(c.occurred_at >= f.occurred_from)
    if f.occurred_to is not None:
        where.append(c.occurred_at < f.occurred_to)
    return where


async def list_events(
    ctx: RequestContext, f: AuditFilter, *, before: uuid.UUID | None, limit: int
) -> list[DbRow]:
    """Returns up to ``limit + 1`` rows so the caller can tell whether there is another page."""
    where = _conditions(ctx, f)
    if before is not None:
        where.append(audit_event.c.id < before)
    query = select(audit_event).where(*where).order_by(audit_event.c.id.desc()).limit(limit + 1)
    return list((await ctx.db.execute(query)).all())


async def find_event(ctx: RequestContext, event_id: uuid.UUID) -> DbRow | None:
    query = select(audit_event).where(
        audit_event.c.tenant_id == ctx.principal.tenant_id, audit_event.c.id == event_id
    )
    return (await ctx.db.execute(query)).one_or_none()
