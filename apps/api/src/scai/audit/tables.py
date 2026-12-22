"""Core table definition for the append-only audit log (migration M04a)."""

from sqlalchemy import Column, DateTime, Table, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB

from scai.platform.database import metadata

audit_event = Table(
    "audit_event",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("actor_type", Text, nullable=False),
    Column("actor_id", Uuid, nullable=True),
    Column("on_behalf_of_user_id", Uuid, nullable=True),
    Column("action", Text, nullable=False),
    Column("resource_type", Text, nullable=False),
    Column("resource_id", Uuid, nullable=True),
    Column("outcome", Text, nullable=False),
    Column("reason_code", Text, nullable=True),
    Column("correlation_id", Text, nullable=False),
    Column("source", Text, nullable=False),
    Column("ip_hash", Text, nullable=True),
    Column("change_summary", JSONB, nullable=True),
)
