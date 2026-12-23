"""Transactional outbox (events §3). Domain events are written in the same transaction as the
change, so an event exists exactly when its change committed. Publishing to RabbitMQ is done by a
relay that arrives with the first consumer; until then events accumulate unpublished.

Each event type must be registered with its JSON Schema (``register``); payloads carry ids and a
few non-sensitive fields only (no prices, no personal data, no secrets).
"""

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Column, DateTime, Integer, Table, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB, insert

from scai.platform.database import metadata
from scai.platform.security.context import RequestContext
from scai.shared.ids import uuid7

outbox_event = Table(
    "outbox_event",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("event_type", Text, nullable=False),
    Column("schema_version", Integer, nullable=False),
    Column("aggregate_type", Text, nullable=False),
    Column("aggregate_id", Uuid, nullable=False),
    Column("aggregate_version", Integer, nullable=False),
    Column("correlation_id", Text, nullable=False),
    Column("causation_id", Text, nullable=True),
    Column("payload", JSONB, nullable=False),
    Column("published_at", DateTime(timezone=True), nullable=True),
)


@dataclass(frozen=True)
class EventType:
    name: str
    version: int
    schema_path: Path

    def schema(self) -> dict[str, Any]:
        loaded: dict[str, Any] = json.loads(self.schema_path.read_text())
        return loaded


REGISTRY: dict[str, EventType] = {}


def register(name: str, version: int, schema_path: Path) -> EventType:
    if not schema_path.is_file():
        raise FileNotFoundError(schema_path)
    event = EventType(name, version, schema_path)
    REGISTRY[name] = event
    return event


async def emit(
    ctx: RequestContext,
    event: EventType,
    *,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    aggregate_version: int,
    payload: dict[str, Any],
) -> None:
    if REGISTRY.get(event.name) is not event:
        raise ValueError(f"event type {event.name!r} is not registered")
    await ctx.db.execute(
        insert(outbox_event).values(
            id=uuid7(),
            tenant_id=ctx.principal.tenant_id,
            occurred_at=datetime.now(UTC),
            event_type=event.name,
            schema_version=event.version,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            aggregate_version=aggregate_version,
            correlation_id=ctx.correlation_id,
            payload=payload,
        )
    )
