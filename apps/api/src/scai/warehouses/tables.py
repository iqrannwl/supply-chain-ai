"""Core table definitions for warehouses. The schema itself is owned by migration M09."""

from sqlalchemy import Boolean, Column, DateTime, Table, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB

from scai.platform.columns import standard_columns
from scai.platform.database import metadata

warehouse = Table(
    "warehouse",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("site_id", Uuid, nullable=False),
    Column("code", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("timezone", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("default_receiving_location_id", Uuid, nullable=True),
    Column("default_quarantine_location_id", Uuid, nullable=True),
    Column("transit_location_id", Uuid, nullable=True),
    *standard_columns(),
)

location = Table(
    "location",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("warehouse_id", Uuid, nullable=False),
    Column("parent_id", Uuid, nullable=True),
    Column("level", Text, nullable=False),
    Column("code", Text, nullable=False),
    Column("full_path_code", Text, nullable=False),
    Column("name", Text, nullable=True),
    Column("system_type", Text, nullable=True),
    Column("is_stockable", Boolean, nullable=False),
    Column("is_active", Boolean, nullable=False),
    Column("attributes", JSONB, nullable=False),
    Column("referenced_at", DateTime(timezone=True), nullable=True),
    *standard_columns(),
)
