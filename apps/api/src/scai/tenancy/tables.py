"""Core table definitions for queries. The schema itself is owned by migration M02."""

from sqlalchemy import Boolean, Column, Integer, Table, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB

from scai.platform.columns import standard_columns
from scai.platform.database import metadata

tenant = Table(
    "tenant",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("name", Text, nullable=False),
    Column("slug", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("default_currency", Text, nullable=False),
    Column("default_timezone", Text, nullable=False),
    Column("data_region", Text, nullable=False),
    *standard_columns(),
)

tenant_settings = Table(
    "tenant_settings",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("allow_negative_available", Boolean, nullable=False),
    Column("require_mfa", Boolean, nullable=False),
    Column("audit_retention_days", Integer, nullable=False),
    Column("supplier_identifier_fields", JSONB, nullable=False),
    *standard_columns(),
)

organization = Table(
    "organization",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("name", Text, nullable=False),
    Column("idp_issuer", Text, nullable=False),
    Column("idp_org_id", Text, nullable=False),
    *standard_columns(),
)

legal_entity = Table(
    "legal_entity",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("code", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("base_currency", Text, nullable=False),
    Column("registration_fields", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    *standard_columns(),
)

site = Table(
    "site",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("legal_entity_id", Uuid, nullable=False),
    Column("code", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("timezone", Text, nullable=False),
    Column("address", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    *standard_columns(),
)
