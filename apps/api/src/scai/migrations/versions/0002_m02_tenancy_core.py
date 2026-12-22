"""M02 — tenancy core: tenant, tenant_settings, organization, legal_entity, site (Prompt 9).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op
from scai.migrations.helpers import STANDARD_COLUMNS, enable_tenant_rls, read_only_for_app

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CODE_CHECK = "code ~ '^[A-Za-z0-9._/-]{1,64}$'"
CURRENCY_CHECK = "~ '^[A-Z]{3}$'"


def upgrade() -> None:
    # Global: one row per customer account. Provisioned by platform operators only.
    op.execute(
        f"""
        CREATE TABLE tenant (
          id uuid PRIMARY KEY,
          name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
          slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9-]{{3,40}}$'),
          status text NOT NULL CHECK (status IN
            ('provisioning', 'active', 'suspended', 'exiting', 'deleted')),
          default_currency char(3) NOT NULL CHECK (default_currency {CURRENCY_CHECK}),
          default_timezone text NOT NULL,
          data_region text NOT NULL,
          {STANDARD_COLUMNS}
        )
        """
    )
    read_only_for_app("tenant")

    op.execute(
        f"""
        CREATE TABLE tenant_settings (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL UNIQUE REFERENCES tenant(id),
          allow_negative_available boolean NOT NULL DEFAULT false,
          require_mfa boolean NOT NULL DEFAULT false,
          adjustment_approval_limit_amount numeric(20,4) NULL,
          adjustment_approval_limit_currency char(3) NULL
            CHECK (adjustment_approval_limit_currency {CURRENCY_CHECK}),
          adjustment_approval_limit_qty numeric(20,6) NULL,
          over_receipt_tolerance_pct numeric(7,4) NOT NULL DEFAULT 0
            CHECK (over_receipt_tolerance_pct BETWEEN 0 AND 100),
          doc_confidence_threshold numeric(5,4) NOT NULL DEFAULT 0.85
            CHECK (doc_confidence_threshold BETWEEN 0 AND 1),
          ai_conversation_retention_days integer NOT NULL DEFAULT 90
            CHECK (ai_conversation_retention_days BETWEEN 1 AND 3650),
          document_retention_days integer NOT NULL DEFAULT 2555
            CHECK (document_retention_days >= 1),
          replenishment_defaults jsonb NOT NULL DEFAULT '{{}}'::jsonb,
          number_formats jsonb NOT NULL DEFAULT '{{}}'::jsonb,
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          CHECK ((adjustment_approval_limit_amount IS NULL)
                 = (adjustment_approval_limit_currency IS NULL))
        )
        """
    )
    enable_tenant_rls("tenant_settings")

    # Maps the identity provider's organization to exactly one tenant (C-01: one org per tenant).
    op.execute(
        f"""
        CREATE TABLE organization (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL UNIQUE REFERENCES tenant(id),
          name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
          idp_issuer text NOT NULL,
          idp_org_id text NOT NULL,
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          UNIQUE (idp_issuer, idp_org_id)
        )
        """
    )
    enable_tenant_rls("organization")

    op.execute(
        f"""
        CREATE TABLE legal_entity (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          code text NOT NULL CHECK ({CODE_CHECK}),
          name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
          base_currency char(3) NOT NULL CHECK (base_currency {CURRENCY_CHECK}),
          registration_fields jsonb NOT NULL DEFAULT '{{}}'::jsonb,
          status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id)
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX legal_entity_code_uq ON legal_entity (tenant_id, lower(code))")
    enable_tenant_rls("legal_entity")

    op.execute(
        f"""
        CREATE TABLE site (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          legal_entity_id uuid NOT NULL,
          code text NOT NULL CHECK ({CODE_CHECK}),
          name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
          timezone text NOT NULL,
          address jsonb NOT NULL DEFAULT '{{}}'::jsonb,
          status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          FOREIGN KEY (tenant_id, legal_entity_id) REFERENCES legal_entity (tenant_id, id)
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX site_code_uq ON site (tenant_id, lower(code))")
    op.execute("CREATE INDEX site_legal_entity_ix ON site (tenant_id, legal_entity_id)")
    enable_tenant_rls("site")


def downgrade() -> None:
    for table in ("site", "legal_entity", "organization", "tenant_settings", "tenant"):
        op.execute(f"DROP TABLE {table}")
