"""M04a — audit_event (Prompt 9, ahead of the rest of M04 in Prompt 10).

Security-sensitive changes from Prompt 9 are audited in the same transaction as the change.
Prompt 10 adds the audit read API, platform audit, retention and the other M04 tables.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op
from scai.migrations.helpers import enable_tenant_rls, make_append_only

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE audit_event (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          created_at timestamptz NOT NULL DEFAULT now(),
          occurred_at timestamptz NOT NULL,
          actor_type text NOT NULL CHECK (actor_type IN
            ('user', 'supplier_user', 'system', 'ai_agent', 'integration')),
          actor_id uuid NULL,
          on_behalf_of_user_id uuid NULL,
          action text NOT NULL CHECK (action ~ '^[a-z_]+(\\.[a-z_]+)+$'),
          resource_type text NOT NULL,
          resource_id uuid NULL,
          outcome text NOT NULL CHECK (outcome IN ('success', 'denied', 'failed')),
          reason_code text NULL,
          correlation_id text NOT NULL,
          source text NOT NULL CHECK (source IN
            ('web', 'api', 'portal', 'worker', 'integration', 'ai', 'cli')),
          ip_hash text NULL,
          change_summary jsonb NULL,
          UNIQUE (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX audit_event_time_ix ON audit_event (tenant_id, occurred_at DESC)")
    op.execute(
        "CREATE INDEX audit_event_resource_ix ON audit_event "
        "(tenant_id, resource_type, resource_id)"
    )
    op.execute(
        "CREATE INDEX audit_event_actor_ix ON audit_event (tenant_id, actor_id, occurred_at)"
    )
    enable_tenant_rls("audit_event")
    make_append_only("audit_event")


def downgrade() -> None:
    op.execute("DROP TABLE audit_event")
