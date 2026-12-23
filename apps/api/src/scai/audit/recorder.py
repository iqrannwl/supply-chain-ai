"""The central audit service (Prompt 10). Every module records through these functions.

- ``record`` — a request by a signed-in user or supplier user (actor from the principal).
- ``record_for_job`` — a background worker, AI run or integration acting from a sealed
  ``JobContext`` (actor type and on-behalf-of user come from the sealed context).
- ``record_platform`` — security or operator events that belong to no tenant, or that must not be
  visible to tenant admins; written to ``platform_audit_event``.

Each function writes in the caller's transaction, so an audited change and its audit record commit
or roll back together. The action must be in ``scai.audit.catalog``; ``change_summary`` passes
through ``scai.audit.redaction`` so secrets and oversized payloads never reach the table.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from scai.audit.catalog import lookup
from scai.audit.redaction import safe_summary
from scai.audit.tables import audit_event, platform_audit_event
from scai.platform.security.context import RequestContext, Source
from scai.shared.ids import uuid7
from scai.shared.job_context import ActorType, JobContext

Outcome = Literal["success", "denied", "failed"]

_JOB_SOURCES: dict[str, Source] = {
    "ai_agent": "ai",
    "integration": "integration",
}


@dataclass(frozen=True)
class Actor:
    type: ActorType
    id: uuid.UUID | None = None
    on_behalf_of_user_id: uuid.UUID | None = None


SYSTEM = Actor("system")


def _row(
    *,
    tenant_id: uuid.UUID | None,
    actor: Actor,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None,
    outcome: Outcome,
    reason_code: str | None,
    correlation_id: str,
    source: Source,
    ip_hash: str | None,
    change_summary: dict[str, Any] | None,
) -> dict[str, Any]:
    lookup(action)  # raises for an action that is not in the catalogue
    return {
        "id": uuid7(),
        "tenant_id": tenant_id,
        "created_at": datetime.now(UTC),
        "occurred_at": datetime.now(UTC),
        "actor_type": actor.type,
        "actor_id": actor.id,
        "on_behalf_of_user_id": actor.on_behalf_of_user_id,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "outcome": outcome,
        "reason_code": reason_code,
        "correlation_id": correlation_id[:128],
        "source": source,
        "ip_hash": ip_hash,
        "change_summary": safe_summary(change_summary),
    }


def actor_of(ctx: RequestContext) -> Actor:
    principal = ctx.principal
    return Actor("supplier_user" if principal.kind == "supplier" else "user", principal.user_id)


async def record_event(
    connection: AsyncConnection,
    *,
    tenant_id: uuid.UUID,
    actor: Actor,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None,
    correlation_id: str,
    source: Source,
    outcome: Outcome = "success",
    reason_code: str | None = None,
    ip_hash: str | None = None,
    change_summary: dict[str, Any] | None = None,
) -> None:
    """Lowest level: ``connection`` must be in a ``tenant_transaction`` for ``tenant_id``."""
    await connection.execute(
        insert(audit_event).values(
            _row(
                tenant_id=tenant_id,
                actor=actor,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                outcome=outcome,
                reason_code=reason_code,
                correlation_id=correlation_id,
                source=source,
                ip_hash=ip_hash,
                change_summary=change_summary,
            )
        )
    )


async def record(
    ctx: RequestContext,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None,
    *,
    outcome: Outcome = "success",
    reason_code: str | None = None,
    change_summary: dict[str, Any] | None = None,
    connection: AsyncConnection | None = None,
) -> None:
    await record_event(
        connection or ctx.db,
        tenant_id=ctx.principal.tenant_id,
        actor=actor_of(ctx),
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        reason_code=reason_code,
        correlation_id=ctx.correlation_id,
        source=ctx.source,
        ip_hash=ctx.ip_hash,
        change_summary=change_summary,
    )


async def record_for_job(
    connection: AsyncConnection,
    job: JobContext,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None,
    *,
    outcome: Outcome = "success",
    reason_code: str | None = None,
    change_summary: dict[str, Any] | None = None,
) -> None:
    """``connection`` must be a ``tenant_transaction`` for ``job.tenant_id``."""
    await record_event(
        connection,
        tenant_id=job.tenant_id,
        actor=Actor(job.actor_type, job.actor_id, job.on_behalf_of_user_id),
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        reason_code=reason_code,
        correlation_id=job.correlation_id,
        source=_JOB_SOURCES.get(job.actor_type, "worker"),
        change_summary=change_summary,
    )


async def record_platform(
    connection: AsyncConnection,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None,
    *,
    correlation_id: str,
    source: Source,
    actor: Actor = SYSTEM,
    tenant_id: uuid.UUID | None = None,
    outcome: Outcome = "success",
    reason_code: str | None = None,
    ip_hash: str | None = None,
    change_summary: dict[str, Any] | None = None,
) -> None:
    await connection.execute(
        insert(platform_audit_event).values(
            _row(
                tenant_id=tenant_id,
                actor=actor,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                outcome=outcome,
                reason_code=reason_code,
                correlation_id=correlation_id,
                source=source,
                ip_hash=ip_hash,
                change_summary=change_summary,
            )
        )
    )
