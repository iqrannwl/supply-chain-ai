"""Core table definitions for queries. The schema itself is owned by migration M03."""

from sqlalchemy import Column, DateTime, Table, Text, Uuid

from scai.platform.columns import standard_columns
from scai.platform.database import metadata

app_user = Table(
    "app_user",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("idp_issuer", Text, nullable=False),
    Column("idp_subject", Text, nullable=False),
    Column("email", Text, nullable=False),
    Column("display_name", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("last_login_at", DateTime(timezone=True), nullable=True),
    *standard_columns(),
)

membership = Table(
    "membership",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("kind", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("deactivated_at", DateTime(timezone=True), nullable=True),
    Column("sessions_revoked_at", DateTime(timezone=True), nullable=True),
    *standard_columns(),
)

role = Table(
    "role",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=True),
    Column("code", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("audience", Text, nullable=False),
    *standard_columns(),
)

permission = Table(
    "permission",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("code", Text, nullable=False),
    Column("description", Text, nullable=False),
    Column("risk", Text, nullable=False),
)

role_permission = Table(
    "role_permission",
    metadata,
    Column("role_id", Uuid, primary_key=True),
    Column("permission_id", Uuid, primary_key=True),
)

role_assignment = Table(
    "role_assignment",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("membership_id", Uuid, nullable=False),
    Column("role_id", Uuid, nullable=False),
    Column("scope_type", Text, nullable=False),
    Column("scope_id", Uuid, nullable=True),
    *standard_columns(),
)
