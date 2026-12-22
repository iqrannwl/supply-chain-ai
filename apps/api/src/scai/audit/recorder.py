"""Write audit events in the caller's transaction, so an audited change and its audit record commit
or roll back together. Never pass secrets, tokens or full payloads in ``change_summary``: field
names, ids and non-sensitive old/new values only (PRD §11.3)."""

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from scai.audit.tables import audit_event
from scai.platform.security.context import RequestContext
from scai.shared.ids import uuid7

Outcome = Literal["success", "denied", "failed"]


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
    principal = ctx.principal
    await (connection or ctx.db).execute(
        insert(audit_event).values(
            id=uuid7(),
            tenant_id=principal.tenant_id,
            occurred_at=datetime.now(UTC),
            actor_type="supplier_user" if principal.kind == "supplier" else "user",
            actor_id=principal.user_id,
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
    )
