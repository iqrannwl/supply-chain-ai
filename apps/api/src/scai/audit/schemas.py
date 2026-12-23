"""Audit log API models."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from scai.platform.pagination import PageInfo

Outcome = Literal["success", "denied", "failed"]
ActorType = Literal["user", "supplier_user", "system", "ai_agent", "integration"]
Source = Literal["web", "api", "portal", "worker", "integration", "ai", "cli"]
ExportFormat = Literal["csv", "ndjson"]


class AuditEventOut(BaseModel):
    id: uuid.UUID
    occurred_at: datetime
    actor_type: ActorType
    actor_id: uuid.UUID | None
    on_behalf_of_user_id: uuid.UUID | None
    action: str
    resource_type: str
    resource_id: uuid.UUID | None
    outcome: Outcome
    reason_code: str | None
    correlation_id: str
    source: Source
    ip_hash: str | None
    change_summary: dict[str, Any] | None


class AuditEventPage(BaseModel):
    data: list[AuditEventOut]
    page: PageInfo


@dataclass(frozen=True)
class AuditFilter:
    """``action`` is an exact code, or a prefix ending in ``.*`` (``auth.*``)."""

    actor_id: uuid.UUID | None = None
    action: str | None = None
    resource_type: str | None = None
    resource_id: uuid.UUID | None = None
    outcome: Outcome | None = None
    source: Source | None = None
    occurred_from: datetime | None = None
    occurred_to: datetime | None = None

    def as_summary(self) -> dict[str, str]:
        return {k: str(v) for k, v in self.__dict__.items() if v is not None}


EXPORT_COLUMNS = tuple(AuditEventOut.model_fields)
