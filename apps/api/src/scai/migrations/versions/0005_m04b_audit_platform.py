"""M04b — audit foundation (Prompt 10): platform audit log, retention setting and purge.

- ``tenant_settings.audit_retention_days``: default 7 years, minimum 1 year (PRD §11.2).
- ``platform_audit_event``: security and operator events that belong to no tenant (for example a
  valid token from an unknown organization, or a retention purge). The runtime role may insert but
  never read, change or delete it; only platform security reads it.
- ``audit_event`` keeps its append-only guard, now a dedicated trigger: rows can be deleted only
  by the retention purge (``app_purge_expired_audit``), only once they are older than the tenant's
  retention period, and never updated. The runtime role cannot run the purge.
- An index for newest-first paging of the audit log.

The other M04 tables (idempotency_key, outbox_event, inbox_event, number_sequence, fx_rate) arrive
with the prompts that first use them (decision recorded in the ERD migration order).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTOR_TYPES = "('user', 'supplier_user', 'system', 'ai_agent', 'integration')"
SOURCES = "('web', 'api', 'portal', 'worker', 'integration', 'ai', 'cli')"


def upgrade() -> None:
    op.execute(
        "ALTER TABLE tenant_settings ADD COLUMN audit_retention_days integer NOT NULL "
        "DEFAULT 2555 CHECK (audit_retention_days BETWEEN 365 AND 36500)"
    )

    op.execute(
        f"""
        CREATE TABLE platform_audit_event (
          id uuid PRIMARY KEY,
          tenant_id uuid NULL REFERENCES tenant(id),
          created_at timestamptz NOT NULL DEFAULT now(),
          occurred_at timestamptz NOT NULL,
          actor_type text NOT NULL CHECK (actor_type IN {ACTOR_TYPES}),
          actor_id uuid NULL,
          on_behalf_of_user_id uuid NULL,
          action text NOT NULL CHECK (action ~ '^[a-z_]+(\\.[a-z_]+)+$'),
          resource_type text NOT NULL,
          resource_id uuid NULL,
          outcome text NOT NULL CHECK (outcome IN ('success', 'denied', 'failed')),
          reason_code text NULL,
          correlation_id text NOT NULL,
          source text NOT NULL CHECK (source IN {SOURCES}),
          ip_hash text NULL,
          change_summary jsonb NULL
        )
        """
    )
    op.execute(
        "CREATE INDEX platform_audit_event_time_ix ON platform_audit_event (occurred_at DESC)"
    )
    op.execute("REVOKE ALL ON platform_audit_event FROM scai_app")
    op.execute("GRANT INSERT ON platform_audit_event TO scai_app")
    op.execute(
        "CREATE TRIGGER platform_audit_event_append_only BEFORE UPDATE OR DELETE "
        "ON platform_audit_event FOR EACH ROW EXECUTE FUNCTION app_forbid_update_delete()"
    )

    # audit_event: the generic append-only trigger becomes one that also allows the retention
    # purge. A DELETE passes only when all three hold: it runs as the schema owner (the purge
    # function is SECURITY DEFINER; scai_app has no DELETE grant anyway), the purge flag is set for
    # this transaction, and the row is older than its tenant's retention period.
    op.execute("DROP TRIGGER audit_event_append_only ON audit_event")
    op.execute(
        """
        CREATE FUNCTION app_audit_event_guard() RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
          retention integer;
        BEGIN
          IF TG_OP = 'DELETE'
             AND current_setting('app.audit_retention_purge', true) = 'on'
             AND current_user = (SELECT tableowner FROM pg_tables
                                 WHERE schemaname = TG_TABLE_SCHEMA AND tablename = TG_TABLE_NAME)
          THEN
            SELECT s.audit_retention_days INTO retention
              FROM tenant_settings s WHERE s.tenant_id = OLD.tenant_id;
            IF OLD.occurred_at < now() - make_interval(days => coalesce(retention, 2555)) THEN
              RETURN OLD;
            END IF;
            RAISE EXCEPTION 'audit_event % is within its retention period', OLD.id
              USING ERRCODE = 'object_not_in_prerequisite_state';
          END IF;
          RAISE EXCEPTION '%.% is append-only: % is not allowed',
            TG_TABLE_SCHEMA, TG_TABLE_NAME, TG_OP
            USING ERRCODE = 'object_not_in_prerequisite_state';
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER audit_event_append_only BEFORE UPDATE OR DELETE ON audit_event "
        "FOR EACH ROW EXECUTE FUNCTION app_audit_event_guard()"
    )

    # Retention purge. Dry run unless apply is true; returns how many rows are (or were) expired.
    # Owned by the schema owner and not executable by the runtime role.
    op.execute(
        """
        CREATE FUNCTION app_purge_expired_audit(p_tenant uuid, p_apply boolean, p_limit integer)
        RETURNS bigint
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
        DECLARE
          retention integer;
          affected bigint;
        BEGIN
          SELECT audit_retention_days INTO retention
            FROM tenant_settings WHERE tenant_id = p_tenant;
          IF retention IS NULL THEN
            RAISE EXCEPTION 'tenant % has no settings', p_tenant;
          END IF;
          IF NOT p_apply THEN
            SELECT count(*) INTO affected FROM audit_event
             WHERE tenant_id = p_tenant
               AND occurred_at < now() - make_interval(days => retention);
            RETURN affected;
          END IF;
          PERFORM set_config('app.audit_retention_purge', 'on', true);
          DELETE FROM audit_event
           WHERE id IN (SELECT id FROM audit_event
                         WHERE tenant_id = p_tenant
                           AND occurred_at < now() - make_interval(days => retention)
                         ORDER BY occurred_at
                         LIMIT p_limit);
          GET DIAGNOSTICS affected = ROW_COUNT;
          PERFORM set_config('app.audit_retention_purge', 'off', true);
          RETURN affected;
        END
        $$
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION app_purge_expired_audit(uuid, boolean, integer) "
        "FROM PUBLIC, scai_app"
    )
    op.execute("REVOKE ALL ON FUNCTION app_audit_event_guard() FROM PUBLIC, scai_app")

    # Newest-first paging (GET /audit-events orders by id, which is time-ordered UUIDv7).
    op.execute("CREATE INDEX audit_event_page_ix ON audit_event (tenant_id, id DESC)")


def downgrade() -> None:
    op.execute("DROP INDEX audit_event_page_ix")
    op.execute("DROP FUNCTION app_purge_expired_audit(uuid, boolean, integer)")
    op.execute("DROP TRIGGER audit_event_append_only ON audit_event")
    op.execute("DROP FUNCTION app_audit_event_guard()")
    op.execute(
        "CREATE TRIGGER audit_event_append_only BEFORE UPDATE OR DELETE ON audit_event "
        "FOR EACH ROW EXECUTE FUNCTION app_forbid_update_delete()"
    )
    op.execute("DROP TABLE platform_audit_event")
    op.execute("ALTER TABLE tenant_settings DROP COLUMN audit_retention_days")
