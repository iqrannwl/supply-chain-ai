"""M07 — product catalog (Prompt 11), plus the platform tables it is the first to use.

Catalog: ``uom``, ``category``, ``product`` (one stockable SKU per row, choice C-02),
``product_uom`` and ``product_barcode``. Platform: ``idempotency_key`` (API standards §6.1) and
``outbox_event`` (events §3: written in the same transaction as the change; the relay that
publishes to RabbitMQ arrives with the first consumer).

Permissions ``catalog:read`` (every internal role), ``catalog:manage``, ``product:create`` and
``product:update`` (catalog_manager), following PRD §4.3. The ``embedding`` column waits for the
embedding model choice (Prompt 21); supplier cross-references arrive with suppliers (Prompt 12).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op
from scai.migrations.helpers import STANDARD_COLUMNS, enable_tenant_rls

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CODE_CHECK = "~ '^[A-Za-z0-9._/-]{1,64}$'"  # choice C-08

# (code, description, risk). Keep in sync with scai.platform.security.permissions.Permission.
PERMISSIONS: list[tuple[str, str, str]] = [
    ("catalog:read", "Read products, categories and units of measure", "read"),
    ("catalog:manage", "Create and change categories and units of measure", "write"),
    ("product:create", "Create products", "write"),
    ("product:update", "Change products, their units, barcodes and status", "write"),
]
GRANTS: dict[str, list[str]] = {
    "catalog_manager": ["catalog:read", "catalog:manage", "product:create", "product:update"],
    **{
        role: ["catalog:read"]
        for role in (
            "tenant_admin",
            "buyer",
            "planner",
            "warehouse_operator",
            "approver",
            "document_reviewer",
            "executive",
            "auditor",
        )
    },
}


def _q(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE uom (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          code text NOT NULL CHECK (code {CODE_CHECK}),
          name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
          decimal_places smallint NOT NULL CHECK (decimal_places BETWEEN 0 AND 6),
          status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id)
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX uom_code_uq ON uom (tenant_id, lower(code))")

    op.execute(
        f"""
        CREATE TABLE category (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          parent_id uuid NULL,
          code text NOT NULL CHECK (code {CODE_CHECK}),
          name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
          path text NOT NULL CHECK (path ~ '^(/[0-9a-f-]{{36}})+/$'),
          depth smallint NOT NULL CHECK (depth BETWEEN 0 AND 5),
          attribute_schema jsonb NOT NULL DEFAULT '[]'::jsonb
            CHECK (jsonb_typeof(attribute_schema) = 'array'),
          status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          FOREIGN KEY (tenant_id, parent_id) REFERENCES category (tenant_id, id),
          CHECK (parent_id IS NULL OR parent_id <> id)
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX category_code_uq ON category (tenant_id, lower(code))")
    op.execute("CREATE INDEX category_path_ix ON category (tenant_id, path text_pattern_ops)")
    op.execute("CREATE INDEX category_parent_ix ON category (tenant_id, parent_id)")

    op.execute(
        f"""
        CREATE TABLE product (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          sku text NOT NULL CHECK (sku {CODE_CHECK}),
          name text NOT NULL CHECK (length(name) BETWEEN 1 AND 300),
          description text NULL CHECK (length(description) <= 4000),
          category_id uuid NOT NULL,
          base_uom_id uuid NOT NULL,
          status text NOT NULL DEFAULT 'active'
            CHECK (status IN ('active', 'inactive', 'archived')),
          attributes jsonb NOT NULL DEFAULT '{{}}'::jsonb
            CHECK (jsonb_typeof(attributes) = 'object'),
          standard_cost numeric(20, 6) NULL CHECK (standard_cost >= 0),
          standard_cost_currency char(3) NULL CHECK (standard_cost_currency ~ '^[A-Z]{{3}}$'),
          external_ref text NULL CHECK (length(external_ref) <= 200),
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          FOREIGN KEY (tenant_id, category_id) REFERENCES category (tenant_id, id),
          FOREIGN KEY (tenant_id, base_uom_id) REFERENCES uom (tenant_id, id),
          CHECK ((standard_cost IS NULL) = (standard_cost_currency IS NULL))
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX product_sku_uq ON product (tenant_id, lower(sku))")
    op.execute("CREATE INDEX product_category_ix ON product (tenant_id, category_id)")
    op.execute("CREATE INDEX product_status_ix ON product (tenant_id, status)")
    op.execute("CREATE INDEX product_updated_ix ON product (tenant_id, updated_at DESC, id DESC)")
    op.execute("CREATE INDEX product_name_sort_ix ON product (tenant_id, lower(name), id)")
    op.execute("CREATE INDEX product_sku_sort_ix ON product (tenant_id, lower(sku), id)")
    op.execute("CREATE INDEX product_name_trgm_ix ON product USING gin (name gin_trgm_ops)")
    op.execute("CREATE INDEX product_sku_trgm_ix ON product USING gin (sku gin_trgm_ops)")
    op.execute("CREATE INDEX product_attributes_ix ON product USING gin (attributes)")

    op.execute(
        f"""
        CREATE TABLE product_uom (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          product_id uuid NOT NULL,
          uom_id uuid NOT NULL,
          factor_to_base numeric(20, 10) NOT NULL CHECK (factor_to_base > 0),
          is_base boolean NOT NULL DEFAULT false,
          purpose text[] NOT NULL DEFAULT ARRAY['stock', 'purchase', 'sales']
            CHECK (purpose <@ ARRAY['stock', 'purchase', 'sales'] AND cardinality(purpose) > 0),
          locked_at timestamptz NULL,
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          UNIQUE (tenant_id, product_id, uom_id),
          FOREIGN KEY (tenant_id, product_id) REFERENCES product (tenant_id, id),
          FOREIGN KEY (tenant_id, uom_id) REFERENCES uom (tenant_id, id),
          CHECK (NOT is_base OR factor_to_base = 1)
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX product_uom_base_uq ON product_uom (tenant_id, product_id) "
        "WHERE is_base"
    )
    op.execute("CREATE INDEX product_uom_uom_ix ON product_uom (tenant_id, uom_id)")

    op.execute(
        f"""
        CREATE TABLE product_barcode (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          product_id uuid NOT NULL,
          barcode text NOT NULL CHECK (barcode ~ '^[A-Za-z0-9._/-]{{1,64}}$'),
          barcode_type text NOT NULL
            CHECK (barcode_type IN ('ean13', 'upc', 'gtin14', 'code128', 'internal')),
          product_uom_id uuid NULL,
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          UNIQUE (tenant_id, barcode),
          FOREIGN KEY (tenant_id, product_id) REFERENCES product (tenant_id, id),
          FOREIGN KEY (tenant_id, product_uom_id) REFERENCES product_uom (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX product_barcode_product_ix ON product_barcode (tenant_id, product_id)")

    for table in ("uom", "category", "product", "product_uom", "product_barcode"):
        enable_tenant_rls(table)

    # ---- platform: idempotency keys (API standards §6.1) ----
    op.execute(
        """
        CREATE TABLE idempotency_key (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          principal_id uuid NOT NULL,
          key text NOT NULL CHECK (key ~ '^[\\x21-\\x7e]{1,128}$'),
          request_hash text NOT NULL,
          status text NOT NULL CHECK (status IN ('in_progress', 'completed')),
          response_status integer NULL,
          response_body jsonb NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          expires_at timestamptz NOT NULL DEFAULT now() + interval '24 hours',
          UNIQUE (tenant_id, principal_id, key)
        )
        """
    )
    op.execute("CREATE INDEX idempotency_key_expiry_ix ON idempotency_key (expires_at)")
    enable_tenant_rls("idempotency_key")

    # ---- platform: transactional outbox (events §3) ----
    op.execute(
        """
        CREATE TABLE outbox_event (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          occurred_at timestamptz NOT NULL,
          event_type text NOT NULL CHECK (event_type ~ '^[a-z_]+(\\.[a-z_]+)+$'),
          schema_version integer NOT NULL CHECK (schema_version >= 1),
          aggregate_type text NOT NULL,
          aggregate_id uuid NOT NULL,
          aggregate_version integer NOT NULL,
          correlation_id text NOT NULL,
          causation_id text NULL,
          payload jsonb NOT NULL,
          published_at timestamptz NULL
        )
        """
    )
    op.execute(
        "CREATE INDEX outbox_event_unpublished_ix ON outbox_event (occurred_at) "
        "WHERE published_at IS NULL"
    )
    op.execute(
        "CREATE INDEX outbox_event_aggregate_ix ON outbox_event "
        "(tenant_id, aggregate_type, aggregate_id, aggregate_version)"
    )
    enable_tenant_rls("outbox_event")
    # The API only appends; publishing (setting published_at) is the relay's job.
    op.execute("REVOKE SELECT, UPDATE, DELETE, TRUNCATE ON outbox_event FROM scai_app")

    # ---- permissions ----
    values = ", ".join(f"(gen_random_uuid(), {_q(c)}, {_q(d)}, {_q(r)})" for c, d, r in PERMISSIONS)
    op.execute(f"INSERT INTO permission (id, code, description, risk) VALUES {values}")  # noqa: S608
    for role, perms in GRANTS.items():
        codes = ", ".join(_q(p) for p in perms)
        op.execute(
            "INSERT INTO role_permission (role_id, permission_id) "  # noqa: S608
            "SELECT r.id, p.id FROM role r, permission p "
            f"WHERE r.tenant_id IS NULL AND r.code = {_q(role)} AND p.code IN ({codes})"
        )


def downgrade() -> None:
    codes = ", ".join(_q(c) for c, _, _ in PERMISSIONS)
    op.execute(
        "DELETE FROM role_permission WHERE permission_id IN "  # noqa: S608
        f"(SELECT id FROM permission WHERE code IN ({codes}))"
    )
    op.execute(f"DELETE FROM permission WHERE code IN ({codes})")  # noqa: S608
    for table in (
        "outbox_event",
        "idempotency_key",
        "product_barcode",
        "product_uom",
        "product",
        "category",
        "uom",
    ):
        op.execute(f"DROP TABLE {table}")
