"""M09 — warehouses and locations (Prompt 13).

Tables: ``warehouse`` (belongs to a site, and through it to a legal entity) and ``location``
(zone → aisle → rack → bin; intermediate levels optional, FR-WH-01).

Decisions at the Prompt 13 review:

- a location code is unique among its siblings; the derived ``full_path_code`` (for example
  ``CHI1-A-03-R2-B05``) is unique within the warehouse (FR-WH-02). ``-`` separates path
  segments, so location codes may not contain it;
- each warehouse gets receiving, quarantine and transit system locations on creation
  (FR-WH-04); they are top-level stockable bins that cannot be deleted or deactivated;
- a location that inventory has used (``referenced_at``, set by the inventory module from
  Prompt 14) is never deleted, renamed or moved; it can only be deactivated (FR-WH-03);
- attributes are generic key/value pairs; typed capacity fields wait for a requirement.

Composite foreign keys keep a parent, and a warehouse's default locations, inside the same
warehouse. The warehouse → location keys are DEFERRABLE because the two reference each other.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-24
"""

from collections.abc import Sequence

from alembic import op
from scai.migrations.helpers import STANDARD_COLUMNS, enable_tenant_rls

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WAREHOUSE_CODE_CHECK = "~ '^[A-Za-z0-9._]{1,32}$'"
LOCATION_CODE_CHECK = "~ '^[A-Za-z0-9._]{1,32}$'"

# (code, description, risk). Keep in sync with scai.platform.security.permissions.Permission.
PERMISSIONS: list[tuple[str, str, str]] = [
    ("warehouse:read", "Read warehouses and their locations", "read"),
    ("warehouse:manage", "Create warehouses, change, deactivate and archive them", "write"),
    ("location:manage", "Create, change, deactivate and delete locations", "write"),
]
_READERS = (
    "catalog_manager",
    "buyer",
    "planner",
    "warehouse_operator",
    "approver",
    "document_reviewer",
    "executive",
    "auditor",
)
GRANTS: dict[str, list[str]] = {
    "tenant_admin": ["warehouse:read", "warehouse:manage", "location:manage"],
    **{role: ["warehouse:read"] for role in _READERS},
}

_DEFAULT_LOCATION_FKS = (
    ("warehouse_receiving_fk", "default_receiving_location_id"),
    ("warehouse_quarantine_fk", "default_quarantine_location_id"),
    ("warehouse_transit_fk", "transit_location_id"),
)


def _q(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE warehouse (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          site_id uuid NOT NULL,
          code text NOT NULL CHECK (code {WAREHOUSE_CODE_CHECK}),
          name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
          timezone text NOT NULL CHECK (length(timezone) BETWEEN 1 AND 64),
          status text NOT NULL DEFAULT 'active'
            CHECK (status IN ('active', 'inactive', 'archived')),
          default_receiving_location_id uuid NULL,
          default_quarantine_location_id uuid NULL,
          transit_location_id uuid NULL,
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          FOREIGN KEY (tenant_id, site_id) REFERENCES site (tenant_id, id)
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX warehouse_code_uq ON warehouse (tenant_id, lower(code))")
    op.execute("CREATE INDEX warehouse_site_ix ON warehouse (tenant_id, site_id)")

    op.execute(
        f"""
        CREATE TABLE location (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          warehouse_id uuid NOT NULL,
          parent_id uuid NULL,
          level text NOT NULL CHECK (level IN ('zone', 'aisle', 'rack', 'bin')),
          code text NOT NULL CHECK (code {LOCATION_CODE_CHECK}),
          full_path_code text NOT NULL CHECK (length(full_path_code) BETWEEN 1 AND 200),
          name text NULL CHECK (length(name) BETWEEN 1 AND 200),
          system_type text NULL CHECK (system_type IN ('receiving', 'quarantine', 'transit')),
          is_stockable boolean NOT NULL,
          is_active boolean NOT NULL DEFAULT true,
          attributes jsonb NOT NULL DEFAULT '{{}}'::jsonb
            CHECK (jsonb_typeof(attributes) = 'object'),
          referenced_at timestamptz NULL,
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          UNIQUE (tenant_id, warehouse_id, id),
          FOREIGN KEY (tenant_id, warehouse_id) REFERENCES warehouse (tenant_id, id),
          FOREIGN KEY (tenant_id, warehouse_id, parent_id)
            REFERENCES location (tenant_id, warehouse_id, id),
          CHECK (parent_id IS NULL OR parent_id <> id),
          CHECK (system_type IS NULL OR (parent_id IS NULL AND level = 'bin' AND is_stockable))
        )
        """
    )
    # Siblings: a top-level location has parent_id NULL, so NULLs must collide too.
    op.execute(
        "CREATE UNIQUE INDEX location_sibling_code_uq ON location "
        "(tenant_id, warehouse_id, parent_id, lower(code)) NULLS NOT DISTINCT"
    )
    op.execute(
        "CREATE UNIQUE INDEX location_path_uq ON location "
        "(tenant_id, warehouse_id, lower(full_path_code))"
    )
    op.execute(
        "CREATE UNIQUE INDEX location_system_type_uq ON location "
        "(tenant_id, warehouse_id, system_type) WHERE system_type IS NOT NULL"
    )
    op.execute("CREATE INDEX location_parent_ix ON location (tenant_id, warehouse_id, parent_id)")
    op.execute(
        "CREATE INDEX location_path_trgm_ix ON location USING gin (full_path_code gin_trgm_ops)"
    )

    for name, column in _DEFAULT_LOCATION_FKS:
        op.execute(
            f"ALTER TABLE warehouse ADD CONSTRAINT {name} "
            f"FOREIGN KEY (tenant_id, id, {column}) "
            "REFERENCES location (tenant_id, warehouse_id, id) DEFERRABLE INITIALLY DEFERRED"
        )

    enable_tenant_rls("warehouse")
    enable_tenant_rls("location")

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
    # Warehouse-scoped role assignments point at warehouses that are about to disappear.
    op.execute("DELETE FROM role_assignment WHERE scope_type = 'warehouse'")
    for name, _ in _DEFAULT_LOCATION_FKS:
        op.execute(f"ALTER TABLE warehouse DROP CONSTRAINT {name}")
    op.execute("DROP TABLE location")
    op.execute("DROP TABLE warehouse")
