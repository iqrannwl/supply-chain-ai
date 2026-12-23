"""Core table definitions for suppliers. The schema itself is owned by migration M08."""

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Integer,
    Numeric,
    Table,
    Text,
    Uuid,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from scai.platform.columns import standard_columns
from scai.platform.database import metadata

supplier = Table(
    "supplier",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("code", Text, nullable=False),
    Column("legal_name", Text, nullable=False),
    Column("trading_name", Text, nullable=True),
    Column("country", Text, nullable=True),
    Column("identifiers", JSONB, nullable=False),
    Column("identifier_index", ARRAY(Text), nullable=False),
    Column("default_currency", Text, nullable=False),
    Column("payment_terms_text", Text, nullable=True),
    Column("payment_terms_net_days", Integer, nullable=True),
    Column("incoterms", Text, nullable=True),
    Column("notes", Text, nullable=True),
    Column("status", Text, nullable=False),
    Column("status_reason", Text, nullable=True),
    Column("duplicate_override_reason", Text, nullable=True),
    Column("submitted_by", Uuid, nullable=True),
    Column("submitted_at", DateTime(timezone=True), nullable=True),
    Column("decided_by", Uuid, nullable=True),
    Column("decided_at", DateTime(timezone=True), nullable=True),
    *standard_columns(),
)

supplier_contact = Table(
    "supplier_contact",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("supplier_id", Uuid, nullable=False),
    Column("name", Text, nullable=False),
    Column("email", Text, nullable=True),
    Column("phone", Text, nullable=True),
    Column("role_title", Text, nullable=True),
    Column("is_primary", Boolean, nullable=False),
    Column("status", Text, nullable=False),
    *standard_columns(),
)

supplier_address = Table(
    "supplier_address",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("supplier_id", Uuid, nullable=False),
    Column("type", Text, nullable=False),
    Column("line1", Text, nullable=False),
    Column("line2", Text, nullable=True),
    Column("city", Text, nullable=False),
    Column("region", Text, nullable=True),
    Column("postal_code", Text, nullable=True),
    Column("country", Text, nullable=False),
    Column("is_default", Boolean, nullable=False),
    *standard_columns(),
)

supplier_category = Table(
    "supplier_category",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("supplier_id", Uuid, nullable=False),
    Column("category_id", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("created_by", Uuid, nullable=True),
)

supplier_product = Table(
    "supplier_product",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("supplier_id", Uuid, nullable=False),
    Column("product_id", Uuid, nullable=False),
    Column("supplier_sku", Text, nullable=False),
    Column("purchase_uom_id", Uuid, nullable=False),
    Column("pack_size", Numeric(20, 6, asdecimal=True), nullable=False),
    Column("moq", Numeric(20, 6, asdecimal=True), nullable=True),
    Column("lead_time_days", Integer, nullable=True),
    Column("last_quoted_unit_price", Numeric(20, 6, asdecimal=True), nullable=True),
    Column("last_quoted_currency", Text, nullable=True),
    Column("last_quoted_at", DateTime(timezone=True), nullable=True),
    Column("is_preferred", Boolean, nullable=False),
    Column("status", Text, nullable=False),
    *standard_columns(),
)

supplier_scorecard = Table(
    "supplier_scorecard",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("supplier_id", Uuid, nullable=False),
    Column("period_start", Date, nullable=False),
    Column("period_end", Date, nullable=False),
    Column("on_time_delivery_pct", Numeric(7, 4, asdecimal=True), nullable=True),
    Column("quantity_accuracy_pct", Numeric(7, 4, asdecimal=True), nullable=True),
    Column("quote_response_rate_pct", Numeric(7, 4, asdecimal=True), nullable=True),
    Column("avg_lead_time_variance_days", Numeric(10, 2, asdecimal=True), nullable=True),
    Column("deliveries_count", Integer, nullable=False),
    Column("quote_requests_count", Integer, nullable=False),
    Column("computed_at", DateTime(timezone=True), nullable=False),
    *standard_columns(),
)
