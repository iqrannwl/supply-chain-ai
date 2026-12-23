"""M08 — suppliers and onboarding (Prompt 12).

Tables: ``supplier``, ``supplier_contact``, ``supplier_address``, ``supplier_category`` (approved
categories), ``supplier_product`` (cross-references, FR-CAT-04) and ``supplier_scorecard``
(per-period metrics, FR-SUP-05; filled by a later computation job).

Decisions at the Prompt 12 review:

- the supplier portal link is ``membership.supplier_id`` (no separate ``supplier_user_link``):
  a portal membership acts for at most one supplier, an internal one for none;
- identifier fields (tax and registration numbers) are defined per tenant in
  ``tenant_settings.supplier_identifier_fields`` — no country rules in code;
- approve/reject are simple commands gated by ``supplier:approve`` until the approval engine
  (Prompt 20) takes over.

``app_resolve_login`` also returns the membership's supplier and that supplier's status, so a
portal sign-in can be refused when the supplier is archived.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-24
"""

from collections.abc import Sequence

from alembic import op
from scai.migrations.helpers import STANDARD_COLUMNS, enable_tenant_rls

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CODE_CHECK = "~ '^[A-Za-z0-9._/-]{1,64}$'"
COUNTRY_CHECK = "~ '^[A-Z]{2}$'"
CURRENCY_CHECK = "~ '^[A-Z]{3}$'"
STATUSES = "('draft', 'pending_approval', 'approved', 'rejected', 'suspended', 'archived')"

# (code, description, risk). Keep in sync with scai.platform.security.permissions.Permission.
PERMISSIONS: list[tuple[str, str, str]] = [
    ("supplier:read", "Read suppliers, their contacts, addresses and cross-references", "read"),
    ("supplier:create", "Create suppliers", "write"),
    ("supplier:update", "Change suppliers, submit them for approval", "write"),
    ("supplier:manage_status", "Suspend and archive suppliers", "write"),
    ("supplier:approve", "Approve, reject and reinstate suppliers", "write"),
    ("supplier_profile:read", "Supplier portal: read the own supplier profile", "read"),
    ("supplier_profile:update", "Supplier portal: change own contacts and addresses", "write"),
]
_READERS = (
    "catalog_manager",
    "planner",
    "warehouse_operator",
    "document_reviewer",
    "executive",
    "auditor",
)
GRANTS: dict[str, list[str]] = {
    "buyer": ["supplier:read", "supplier:create", "supplier:update", "supplier:manage_status"],
    "tenant_admin": ["supplier:read", "supplier:manage_status", "supplier:approve"],
    "approver": ["supplier:read", "supplier:approve"],
    **{role: ["supplier:read"] for role in _READERS},
    "supplier_user": ["supplier_profile:read", "supplier_profile:update"],
}

LOGIN_COLUMNS = """
          tenant_id uuid, tenant_status text, require_mfa boolean,
          user_id uuid, user_status text,
          membership_id uuid, membership_kind text, membership_status text,
          sessions_revoked_at timestamptz"""


def _q(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _login_function(with_supplier: bool) -> str:
    extra_cols = ", supplier_id uuid, supplier_status text" if with_supplier else ""
    extra_select = ", m.supplier_id, s.status" if with_supplier else ""
    extra_join = (
        "LEFT JOIN supplier s ON s.tenant_id = m.tenant_id AND s.id = m.supplier_id"
        if with_supplier
        else ""
    )
    # Built only from the constants in this file, never from input.
    return f"""
        CREATE FUNCTION app_resolve_login(p_issuer text, p_subject text, p_org_id text)
        RETURNS TABLE ({LOGIN_COLUMNS}{extra_cols})
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
          SELECT t.id, t.status, coalesce(ts.require_mfa, false),
                 u.id, u.status,
                 m.id, m.kind, m.status, m.sessions_revoked_at{extra_select}
          FROM organization o
          JOIN tenant t ON t.id = o.tenant_id
          JOIN app_user u ON u.idp_issuer = p_issuer AND u.idp_subject = p_subject
          JOIN membership m ON m.tenant_id = t.id AND m.user_id = u.id
          LEFT JOIN tenant_settings ts ON ts.tenant_id = t.id
          {extra_join}
          WHERE o.idp_issuer = p_issuer AND o.idp_org_id = p_org_id
        $$
        """  # noqa: S608


def _replace_login_function(with_supplier: bool) -> None:
    op.execute("DROP FUNCTION app_resolve_login(text, text, text)")
    op.execute(_login_function(with_supplier))
    op.execute("REVOKE ALL ON FUNCTION app_resolve_login(text, text, text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_resolve_login(text, text, text) TO scai_app")


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE supplier (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          code text NOT NULL CHECK (code {CODE_CHECK}),
          legal_name text NOT NULL CHECK (length(legal_name) BETWEEN 1 AND 300),
          trading_name text NULL CHECK (length(trading_name) BETWEEN 1 AND 300),
          country char(2) NULL CHECK (country {COUNTRY_CHECK}),
          identifiers jsonb NOT NULL DEFAULT '{{}}'::jsonb
            CHECK (jsonb_typeof(identifiers) = 'object'),
          identifier_index text[] NOT NULL DEFAULT '{{}}',
          default_currency char(3) NOT NULL CHECK (default_currency {CURRENCY_CHECK}),
          payment_terms_text text NULL CHECK (length(payment_terms_text) <= 500),
          payment_terms_net_days integer NULL CHECK (payment_terms_net_days BETWEEN 0 AND 3650),
          incoterms text NULL CHECK (length(incoterms) <= 100),
          notes text NULL CHECK (length(notes) <= 4000),
          status text NOT NULL DEFAULT 'draft' CHECK (status IN {STATUSES}),
          status_reason text NULL CHECK (length(status_reason) <= 1000),
          duplicate_override_reason text NULL CHECK (length(duplicate_override_reason) <= 1000),
          submitted_by uuid NULL,
          submitted_at timestamptz NULL,
          decided_by uuid NULL,
          decided_at timestamptz NULL,
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          CHECK (status NOT IN ('rejected', 'suspended') OR status_reason IS NOT NULL)
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX supplier_code_uq ON supplier (tenant_id, lower(code))")
    op.execute("CREATE INDEX supplier_status_ix ON supplier (tenant_id, status)")
    op.execute("CREATE INDEX supplier_code_sort_ix ON supplier (tenant_id, lower(code), id)")
    op.execute("CREATE INDEX supplier_name_sort_ix ON supplier (tenant_id, lower(legal_name), id)")
    op.execute("CREATE INDEX supplier_name_trgm_ix ON supplier USING gin (legal_name gin_trgm_ops)")
    op.execute("CREATE INDEX supplier_identifier_ix ON supplier USING gin (identifier_index)")

    op.execute(
        f"""
        CREATE TABLE supplier_contact (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          supplier_id uuid NOT NULL,
          name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
          email text NULL CHECK (length(email) BETWEEN 3 AND 320 AND email LIKE '%@%'),
          phone text NULL CHECK (length(phone) BETWEEN 3 AND 50),
          role_title text NULL CHECK (length(role_title) <= 200),
          is_primary boolean NOT NULL DEFAULT false,
          status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          FOREIGN KEY (tenant_id, supplier_id) REFERENCES supplier (tenant_id, id)
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX supplier_contact_primary_uq ON supplier_contact "
        "(tenant_id, supplier_id) WHERE is_primary"
    )
    op.execute(
        "CREATE INDEX supplier_contact_supplier_ix ON supplier_contact (tenant_id, supplier_id)"
    )

    op.execute(
        f"""
        CREATE TABLE supplier_address (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          supplier_id uuid NOT NULL,
          type text NOT NULL CHECK (type IN ('remit', 'order', 'ship_from')),
          line1 text NOT NULL CHECK (length(line1) BETWEEN 1 AND 200),
          line2 text NULL CHECK (length(line2) <= 200),
          city text NOT NULL CHECK (length(city) BETWEEN 1 AND 100),
          region text NULL CHECK (length(region) <= 100),
          postal_code text NULL CHECK (length(postal_code) <= 20),
          country char(2) NOT NULL CHECK (country {COUNTRY_CHECK}),
          is_default boolean NOT NULL DEFAULT false,
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          FOREIGN KEY (tenant_id, supplier_id) REFERENCES supplier (tenant_id, id)
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX supplier_address_default_uq ON supplier_address "
        "(tenant_id, supplier_id, type) WHERE is_default"
    )
    op.execute(
        "CREATE INDEX supplier_address_supplier_ix ON supplier_address (tenant_id, supplier_id)"
    )

    op.execute(
        """
        CREATE TABLE supplier_category (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          supplier_id uuid NOT NULL,
          category_id uuid NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          created_by uuid NULL,
          UNIQUE (tenant_id, supplier_id, category_id),
          FOREIGN KEY (tenant_id, supplier_id) REFERENCES supplier (tenant_id, id),
          FOREIGN KEY (tenant_id, category_id) REFERENCES category (tenant_id, id)
        )
        """
    )
    op.execute(
        "CREATE INDEX supplier_category_category_ix ON supplier_category (tenant_id, category_id)"
    )

    op.execute(
        f"""
        CREATE TABLE supplier_product (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          supplier_id uuid NOT NULL,
          product_id uuid NOT NULL,
          supplier_sku text NOT NULL CHECK (supplier_sku {CODE_CHECK}),
          purchase_uom_id uuid NOT NULL,
          pack_size numeric(20, 6) NOT NULL DEFAULT 1 CHECK (pack_size > 0),
          moq numeric(20, 6) NULL CHECK (moq > 0),
          lead_time_days integer NULL CHECK (lead_time_days BETWEEN 0 AND 3650),
          last_quoted_unit_price numeric(20, 6) NULL CHECK (last_quoted_unit_price >= 0),
          last_quoted_currency char(3) NULL CHECK (last_quoted_currency {CURRENCY_CHECK}),
          last_quoted_at timestamptz NULL,
          is_preferred boolean NOT NULL DEFAULT false,
          status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          FOREIGN KEY (tenant_id, supplier_id) REFERENCES supplier (tenant_id, id),
          FOREIGN KEY (tenant_id, product_id) REFERENCES product (tenant_id, id),
          FOREIGN KEY (tenant_id, purchase_uom_id) REFERENCES uom (tenant_id, id),
          CHECK ((last_quoted_unit_price IS NULL) = (last_quoted_currency IS NULL))
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX supplier_product_sku_uq ON supplier_product "
        "(tenant_id, supplier_id, lower(supplier_sku))"
    )
    op.execute(
        "CREATE UNIQUE INDEX supplier_product_preferred_uq ON supplier_product "
        "(tenant_id, product_id) WHERE is_preferred"
    )
    op.execute(
        "CREATE INDEX supplier_product_product_ix ON supplier_product (tenant_id, product_id)"
    )

    op.execute(
        f"""
        CREATE TABLE supplier_scorecard (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          supplier_id uuid NOT NULL,
          period_start date NOT NULL,
          period_end date NOT NULL,
          on_time_delivery_pct numeric(7, 4) NULL CHECK (on_time_delivery_pct BETWEEN 0 AND 100),
          quantity_accuracy_pct numeric(7, 4) NULL
            CHECK (quantity_accuracy_pct BETWEEN 0 AND 100),
          quote_response_rate_pct numeric(7, 4) NULL
            CHECK (quote_response_rate_pct BETWEEN 0 AND 100),
          avg_lead_time_variance_days numeric(10, 2) NULL,
          deliveries_count integer NOT NULL DEFAULT 0 CHECK (deliveries_count >= 0),
          quote_requests_count integer NOT NULL DEFAULT 0 CHECK (quote_requests_count >= 0),
          computed_at timestamptz NOT NULL,
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          UNIQUE (tenant_id, supplier_id, period_start, period_end),
          FOREIGN KEY (tenant_id, supplier_id) REFERENCES supplier (tenant_id, id),
          CHECK (period_end >= period_start)
        )
        """
    )

    for table in (
        "supplier",
        "supplier_contact",
        "supplier_address",
        "supplier_category",
        "supplier_product",
        "supplier_scorecard",
    ):
        enable_tenant_rls(table)

    # ---- portal link and tenant-configured identifier fields ----
    op.execute("ALTER TABLE membership ADD COLUMN supplier_id uuid NULL")
    op.execute(
        "ALTER TABLE membership ADD CONSTRAINT membership_supplier_fk "
        "FOREIGN KEY (tenant_id, supplier_id) REFERENCES supplier (tenant_id, id)"
    )
    # Internal members never act for a supplier; a portal member without one is refused sign-in.
    op.execute(
        "ALTER TABLE membership ADD CONSTRAINT membership_supplier_kind_ck "
        "CHECK (kind = 'supplier' OR supplier_id IS NULL)"
    )
    op.execute(
        "CREATE INDEX membership_supplier_ix ON membership (tenant_id, supplier_id) "
        "WHERE supplier_id IS NOT NULL"
    )
    op.execute(
        "ALTER TABLE invitation ADD CONSTRAINT invitation_supplier_fk "
        "FOREIGN KEY (tenant_id, supplier_id) REFERENCES supplier (tenant_id, id)"
    )
    op.execute(
        "ALTER TABLE tenant_settings ADD COLUMN supplier_identifier_fields jsonb NOT NULL "
        "DEFAULT '[]'::jsonb CHECK (jsonb_typeof(supplier_identifier_fields) = 'array')"
    )
    _replace_login_function(with_supplier=True)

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
    _replace_login_function(with_supplier=False)
    op.execute("ALTER TABLE tenant_settings DROP COLUMN supplier_identifier_fields")
    op.execute("ALTER TABLE invitation DROP CONSTRAINT invitation_supplier_fk")
    op.execute("DROP INDEX membership_supplier_ix")
    op.execute("ALTER TABLE membership DROP CONSTRAINT membership_supplier_kind_ck")
    op.execute("ALTER TABLE membership DROP CONSTRAINT membership_supplier_fk")
    op.execute("ALTER TABLE membership DROP COLUMN supplier_id")
    for table in (
        "supplier_scorecard",
        "supplier_product",
        "supplier_category",
        "supplier_address",
        "supplier_contact",
        "supplier",
    ):
        op.execute(f"DROP TABLE {table}")
