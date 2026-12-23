"""Core table definitions for the catalog. The schema itself is owned by migration M07."""

from sqlalchemy import ARRAY, Boolean, Column, DateTime, Numeric, SmallInteger, Table, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB

from scai.platform.columns import standard_columns
from scai.platform.database import metadata

uom = Table(
    "uom",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("code", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("decimal_places", SmallInteger, nullable=False),
    Column("status", Text, nullable=False),
    *standard_columns(),
)

category = Table(
    "category",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("parent_id", Uuid, nullable=True),
    Column("code", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("path", Text, nullable=False),
    Column("depth", SmallInteger, nullable=False),
    Column("attribute_schema", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    *standard_columns(),
)

product = Table(
    "product",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("sku", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("description", Text, nullable=True),
    Column("category_id", Uuid, nullable=False),
    Column("base_uom_id", Uuid, nullable=False),
    Column("status", Text, nullable=False),
    Column("attributes", JSONB, nullable=False),
    Column("standard_cost", Numeric(20, 6, asdecimal=True), nullable=True),
    Column("standard_cost_currency", Text, nullable=True),
    Column("external_ref", Text, nullable=True),
    *standard_columns(),
)

product_uom = Table(
    "product_uom",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("product_id", Uuid, nullable=False),
    Column("uom_id", Uuid, nullable=False),
    Column("factor_to_base", Numeric(20, 10, asdecimal=True), nullable=False),
    Column("is_base", Boolean, nullable=False),
    Column("purpose", ARRAY(Text), nullable=False),
    Column("locked_at", DateTime(timezone=True), nullable=True),
    *standard_columns(),
)

product_barcode = Table(
    "product_barcode",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("product_id", Uuid, nullable=False),
    Column("barcode", Text, nullable=False),
    Column("barcode_type", Text, nullable=False),
    Column("product_uom_id", Uuid, nullable=True),
    *standard_columns(),
)
