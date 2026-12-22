"""SQL helpers shared by migrations. Keep them small and explicit: migrations must stay readable."""

from alembic import op

STANDARD_COLUMNS = """
  created_at timestamptz NOT NULL DEFAULT now(),
  created_by uuid NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid NULL,
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1)
"""


def enable_tenant_rls(table: str) -> None:
    """Row-level security for a tenant-owned table (ERD §1.3).

    ``app_current_tenant()`` raises when no tenant is set, so a query without tenant context fails
    loudly instead of returning nothing. RLS is enabled, not forced: the schema owner
    (scai_migrator) and SECURITY DEFINER functions it owns are exempt; scai_app never is.
    """
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        "USING (tenant_id = app_current_tenant()) "
        "WITH CHECK (tenant_id = app_current_tenant())"
    )


def make_append_only(table: str) -> None:
    """No UPDATE/DELETE for the runtime role, plus a trigger guard for everyone else."""
    op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM scai_app")
    op.execute(
        f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
        "FOR EACH ROW EXECUTE FUNCTION app_forbid_update_delete()"
    )


def read_only_for_app(table: str) -> None:
    """Global reference tables: the runtime role may read but never change them."""
    op.execute(f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON {table} FROM scai_app")
