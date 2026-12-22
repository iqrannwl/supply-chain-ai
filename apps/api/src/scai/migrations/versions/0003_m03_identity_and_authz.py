"""M03 — identity and authorization: users, memberships, invitations, roles, permissions,
role assignments and teams; seeds system roles (Prompt 9).

Permissions seeded here cover tenancy, identity and audit only. Each later module's migration adds
its own permissions and grants them to roles, following the PRD §4.3 permission matrix.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op
from scai.migrations.helpers import STANDARD_COLUMNS, enable_tenant_rls, read_only_for_app

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ZERO_UUID = "00000000-0000-0000-0000-000000000000"

# (code, description, risk). Keep in sync with scai.platform.security.permissions.Permission.
PERMISSIONS: list[tuple[str, str, str]] = [
    ("tenant:read", "Read tenant profile and non-secret settings", "read"),
    ("tenant:configure", "Change tenant settings", "admin"),
    ("org:read", "Read legal entities and sites", "read"),
    ("org:manage", "Create, change and archive legal entities and sites", "admin"),
    ("user:read", "List tenant members", "read"),
    ("user:invite", "Invite and revoke invitations", "admin"),
    ("user:manage", "Deactivate and reactivate members, revoke sessions", "admin"),
    ("role:read", "Read roles and role assignments", "read"),
    ("role:assign", "Grant and remove role assignments", "admin"),
    ("team:read", "Read approver teams", "read"),
    ("team:manage", "Create and change approver teams", "admin"),
    ("audit:read", "Read the tenant audit log", "read"),
]

INTERNAL_BASE = ["tenant:read", "org:read"]

# (code, name, audience, permissions) — PRD §4.1/§4.3. Approval authority comes from policy, and a
# tenant admin has no implicit right to approve purchases.
ROLES: list[tuple[str, str, str, list[str]]] = [
    (
        "tenant_admin",
        "Tenant administrator",
        "internal",
        [
            *INTERNAL_BASE,
            "tenant:configure",
            "org:manage",
            "user:read",
            "user:invite",
            "user:manage",
            "role:read",
            "role:assign",
            "team:read",
            "team:manage",
            "audit:read",
        ],
    ),
    ("catalog_manager", "Catalog manager", "internal", INTERNAL_BASE),
    ("buyer", "Buyer", "internal", INTERNAL_BASE),
    ("planner", "Planner", "internal", INTERNAL_BASE),
    ("warehouse_operator", "Warehouse operator", "internal", INTERNAL_BASE),
    ("approver", "Approver", "internal", INTERNAL_BASE),
    ("document_reviewer", "Document reviewer", "internal", INTERNAL_BASE),
    ("executive", "Executive", "internal", INTERNAL_BASE),
    (
        "auditor",
        "Auditor",
        "internal",
        [*INTERNAL_BASE, "user:read", "role:read", "team:read", "audit:read"],
    ),
    ("supplier_user", "Supplier user", "supplier", []),
]


def _q(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def upgrade() -> None:
    # Global person identity from the IdP. The runtime role may only refresh profile fields.
    op.execute(
        f"""
        CREATE TABLE app_user (
          id uuid PRIMARY KEY,
          idp_issuer text NOT NULL,
          idp_subject text NOT NULL,
          email text NOT NULL CHECK (length(email) BETWEEN 3 AND 320),
          display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 200),
          status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
          last_login_at timestamptz NULL,
          {STANDARD_COLUMNS},
          UNIQUE (idp_issuer, idp_subject)
        )
        """
    )
    op.execute("CREATE INDEX app_user_email_ix ON app_user (lower(email))")
    read_only_for_app("app_user")
    op.execute(
        "GRANT UPDATE (email, display_name, last_login_at, updated_at) ON app_user TO scai_app"
    )

    op.execute(
        f"""
        CREATE TABLE membership (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          user_id uuid NOT NULL REFERENCES app_user(id),
          kind text NOT NULL CHECK (kind IN ('internal', 'supplier')),
          status text NOT NULL CHECK (status IN ('invited', 'active', 'deactivated')),
          deactivated_at timestamptz NULL,
          sessions_revoked_at timestamptz NULL,
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          UNIQUE (tenant_id, user_id),
          CHECK ((status = 'deactivated') = (deactivated_at IS NOT NULL))
        )
        """
    )
    op.execute("CREATE INDEX membership_user_ix ON membership (user_id)")
    enable_tenant_rls("membership")

    op.execute(
        f"""
        CREATE TABLE invitation (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          email text NOT NULL,
          kind text NOT NULL CHECK (kind IN ('internal', 'supplier')),
          supplier_id uuid NULL,
          proposed_roles jsonb NOT NULL DEFAULT '[]'::jsonb,
          token_hash text NOT NULL UNIQUE,
          expires_at timestamptz NOT NULL,
          status text NOT NULL CHECK (status IN
            ('pending', 'accepted', 'expired', 'revoked', 'failed')),
          accepted_membership_id uuid NULL,
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          CHECK ((kind = 'supplier') = (supplier_id IS NOT NULL)),
          FOREIGN KEY (tenant_id, accepted_membership_id) REFERENCES membership (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX invitation_email_ix ON invitation (tenant_id, lower(email))")
    enable_tenant_rls("invitation")

    # System roles have tenant_id NULL; custom roles (future) belong to one tenant.
    op.execute(
        f"""
        CREATE TABLE role (
          id uuid PRIMARY KEY,
          tenant_id uuid NULL REFERENCES tenant(id),
          code text NOT NULL CHECK (code ~ '^[a-z][a-z0-9_]{{1,62}}$'),
          name text NOT NULL,
          audience text NOT NULL CHECK (audience IN ('internal', 'supplier')),
          {STANDARD_COLUMNS}
        )
        """
    )
    op.execute(
        f"CREATE UNIQUE INDEX role_code_uq ON role (coalesce(tenant_id, '{ZERO_UUID}'::uuid), code)"
    )
    op.execute("ALTER TABLE role ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_or_system ON role "
        "USING (tenant_id IS NULL OR tenant_id = app_current_tenant())"
    )
    read_only_for_app("role")

    op.execute(
        """
        CREATE TABLE permission (
          id uuid PRIMARY KEY,
          code text NOT NULL UNIQUE CHECK (code ~ '^[a-z_]+:[a-z_]+$'),
          description text NOT NULL,
          risk text NOT NULL CHECK (risk IN ('read', 'write', 'admin'))
        )
        """
    )
    read_only_for_app("permission")

    op.execute(
        """
        CREATE TABLE role_permission (
          role_id uuid NOT NULL REFERENCES role(id),
          permission_id uuid NOT NULL REFERENCES permission(id),
          PRIMARY KEY (role_id, permission_id)
        )
        """
    )
    read_only_for_app("role_permission")

    op.execute(
        f"""
        CREATE TABLE role_assignment (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          membership_id uuid NOT NULL,
          role_id uuid NOT NULL REFERENCES role(id),
          scope_type text NOT NULL CHECK (scope_type IN
            ('tenant', 'legal_entity', 'site', 'warehouse')),
          scope_id uuid NULL,
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id),
          CHECK ((scope_type = 'tenant') = (scope_id IS NULL)),
          FOREIGN KEY (tenant_id, membership_id) REFERENCES membership (tenant_id, id)
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX role_assignment_uq ON role_assignment "
        f"(tenant_id, membership_id, role_id, scope_type, coalesce(scope_id, '{ZERO_UUID}'::uuid))"
    )
    enable_tenant_rls("role_assignment")

    op.execute(
        f"""
        CREATE TABLE team (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          code text NOT NULL CHECK (code ~ '^[A-Za-z0-9._/-]{{1,64}}$'),
          name text NOT NULL,
          status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
          {STANDARD_COLUMNS},
          UNIQUE (tenant_id, id)
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX team_code_uq ON team (tenant_id, lower(code))")
    enable_tenant_rls("team")

    op.execute(
        """
        CREATE TABLE team_member (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL REFERENCES tenant(id),
          team_id uuid NOT NULL,
          membership_id uuid NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          created_by uuid NULL,
          UNIQUE (tenant_id, id),
          UNIQUE (tenant_id, team_id, membership_id),
          FOREIGN KEY (tenant_id, team_id) REFERENCES team (tenant_id, id),
          FOREIGN KEY (tenant_id, membership_id) REFERENCES membership (tenant_id, id)
        )
        """
    )
    enable_tenant_rls("team_member")

    # Login resolution happens before the tenant is known, so it cannot run under RLS as scai_app.
    # This narrow SECURITY DEFINER function (owned by the schema owner) maps a verified token's
    # issuer, subject and organization to one membership and returns nothing else.
    op.execute(
        """
        CREATE FUNCTION app_resolve_login(p_issuer text, p_subject text, p_org_id text)
        RETURNS TABLE (
          tenant_id uuid, tenant_status text, require_mfa boolean,
          user_id uuid, user_status text,
          membership_id uuid, membership_kind text, membership_status text,
          sessions_revoked_at timestamptz
        )
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
          SELECT t.id, t.status, coalesce(ts.require_mfa, false),
                 u.id, u.status,
                 m.id, m.kind, m.status, m.sessions_revoked_at
          FROM organization o
          JOIN tenant t ON t.id = o.tenant_id
          JOIN app_user u ON u.idp_issuer = p_issuer AND u.idp_subject = p_subject
          JOIN membership m ON m.tenant_id = t.id AND m.user_id = u.id
          LEFT JOIN tenant_settings ts ON ts.tenant_id = t.id
          WHERE o.idp_issuer = p_issuer AND o.idp_org_id = p_org_id
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION app_resolve_login(text, text, text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_resolve_login(text, text, text) TO scai_app")

    _seed_roles()


def _seed_roles() -> None:
    # Values come from the constants above, never from input.
    values = ", ".join(f"(gen_random_uuid(), {_q(c)}, {_q(d)}, {_q(r)})" for c, d, r in PERMISSIONS)
    op.execute(f"INSERT INTO permission (id, code, description, risk) VALUES {values}")  # noqa: S608
    for code, name, audience, perms in ROLES:
        op.execute(
            "INSERT INTO role (id, tenant_id, code, name, audience) "  # noqa: S608
            f"VALUES (gen_random_uuid(), NULL, {_q(code)}, {_q(name)}, {_q(audience)})"
        )
        if perms:
            codes = ", ".join(_q(p) for p in perms)
            op.execute(
                "INSERT INTO role_permission (role_id, permission_id) "  # noqa: S608
                "SELECT r.id, p.id FROM role r, permission p "
                f"WHERE r.tenant_id IS NULL AND r.code = {_q(code)} AND p.code IN ({codes})"
            )


def downgrade() -> None:
    op.execute("DROP FUNCTION app_resolve_login(text, text, text)")
    for table in (
        "team_member",
        "team",
        "role_assignment",
        "role_permission",
        "permission",
        "role",
        "invitation",
        "membership",
        "app_user",
    ):
        op.execute(f"DROP TABLE {table}")
