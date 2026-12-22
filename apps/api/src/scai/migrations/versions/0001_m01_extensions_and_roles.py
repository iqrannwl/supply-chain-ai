"""M01 — extensions, role grants and shared database helpers (ERD migration order).

Roles and the database itself are created by infrastructure (locally:
infrastructure/docker/postgres/10-roles-and-database.sh); this migration checks they exist and sets
up everything that the schema owner controls.

Revision ID: 0001
Revises:
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Superuser-only in managed Postgres: the platform creates them; this is a no-op check then.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        """
        DO $$
        BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'scai_app')
             OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'scai_platform') THEN
            RAISE EXCEPTION 'roles scai_app and scai_platform must exist before migrating'
              USING HINT = 'Infrastructure creates them: docs/engineering/local-environment.md';
          END IF;
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'scai_app'
                     AND (rolsuper OR rolbypassrls)) THEN
            RAISE EXCEPTION 'scai_app must not be superuser or have BYPASSRLS';
          END IF;
        END
        $$
        """
    )

    # Runtime role: data access only. Tables created later by scai_migrator inherit these grants;
    # append-only tables revoke UPDATE/DELETE in their own migrations.
    op.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA public TO scai_app, scai_platform")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO scai_app"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO scai_app"
    )
    op.execute("ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC")
    op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT EXECUTE ON FUNCTIONS TO scai_app")

    # Tenant context for row-level security. Fails closed and loudly when no tenant is set.
    op.execute(
        """
        CREATE FUNCTION app_current_tenant() RETURNS uuid
        LANGUAGE plpgsql STABLE
        AS $$
        DECLARE
          value text := current_setting('app.tenant_id', true);
        BEGIN
          IF value IS NULL OR value = '' THEN
            RAISE EXCEPTION 'tenant context is not set' USING ERRCODE = 'insufficient_privilege';
          END IF;
          RETURN value::uuid;
        END
        $$
        """
    )

    # Second guard for immutable history tables (stock ledger, audit, approvals, AI tool calls):
    # attach as BEFORE UPDATE OR DELETE trigger in addition to revoking the privileges.
    op.execute(
        """
        CREATE FUNCTION app_forbid_update_delete() RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
          RAISE EXCEPTION '%.% is append-only: % is not allowed',
            TG_TABLE_SCHEMA, TG_TABLE_NAME, TG_OP
            USING ERRCODE = 'object_not_in_prerequisite_state';
        END
        $$
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_forbid_update_delete()")
    op.execute("DROP FUNCTION IF EXISTS app_current_tenant()")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE EXECUTE ON FUNCTIONS FROM scai_app"
    )
    op.execute("ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO PUBLIC")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE USAGE, SELECT ON SEQUENCES FROM scai_app"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        "REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM scai_app"
    )
    op.execute("REVOKE USAGE ON SCHEMA public FROM scai_app, scai_platform")
    # Extensions stay: they may be owned by the platform superuser.
