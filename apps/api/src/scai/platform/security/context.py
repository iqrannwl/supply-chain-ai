"""The per-request (or per-job) context every service receives: who, which tenant, and the
tenant-scoped database transaction. Services never read the tenant from anywhere else."""

from dataclasses import dataclass
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncConnection

from scai.platform.security.principal import Principal

Source = Literal["web", "api", "portal", "worker", "integration", "ai", "cli"]


@dataclass(frozen=True)
class RequestContext:
    principal: Principal
    db: AsyncConnection  # inside a transaction with app.tenant_id = principal.tenant_id
    correlation_id: str
    source: Source
    ip_hash: str | None = None
