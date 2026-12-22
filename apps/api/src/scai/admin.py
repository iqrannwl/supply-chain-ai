"""``scai-admin``: platform-operator commands that work across tenants.

Runs as the schema owner (``SCAI_MIGRATION_DATABASE_URL``), which is exempt from row-level
security, so it must only ever be run by an operator, never by the API. Every change is recorded in
the tenant's audit log with ``actor_type='system'`` and ``source='cli'``. (A dedicated, audited
``scai_platform`` login role replaces the owner connection before production; see the security
doc.)

Examples::

    scai-admin provision-tenant --slug acme --name "Acme Distribution" --org-id acme \\
        --issuer http://localhost:58080/realms/scai --admin-subject <idp sub> \\
        --admin-email admin@acme.example --admin-name "Acme Admin"
    scai-admin seed-dev          # synthetic demo tenants matching the local Keycloak realm
"""

import argparse
import json
import os
import sys
import uuid
from dataclasses import dataclass
from typing import Any

import psycopg

from scai.config import POSTGRES_SCHEME
from scai.shared.ids import uuid7

DEV_ISSUER_DEFAULT = "http://localhost:58080/realms/scai"


def _connect() -> psycopg.Connection[Any]:
    url = os.environ.get("SCAI_MIGRATION_DATABASE_URL")
    if not url:
        sys.exit(
            "SCAI_MIGRATION_DATABASE_URL is not set (run through `make` or `uv run --env-file`)"
        )
    return psycopg.connect(url.replace(POSTGRES_SCHEME, "postgresql://", 1))


def _audit(
    conn: psycopg.Connection[Any],
    tenant_id: uuid.UUID,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None,
    summary: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        "INSERT INTO audit_event (id, tenant_id, occurred_at, actor_type, action, resource_type,"
        " resource_id, outcome, correlation_id, source, change_summary)"
        " VALUES (%s, %s, now(), 'system', %s, %s, %s, 'success', %s, 'cli', %s)",
        (
            uuid7(),
            tenant_id,
            action,
            resource_type,
            resource_id,
            uuid.uuid4().hex,
            json.dumps(summary) if summary else None,
        ),
    )


@dataclass(frozen=True)
class Member:
    subject: str
    email: str
    name: str
    roles: tuple[tuple[str, str, str | None], ...]  # (role code, scope type, scope code)


def _ensure_user(conn: psycopg.Connection[Any], issuer: str, member: Member) -> uuid.UUID:
    row = conn.execute(
        "SELECT id FROM app_user WHERE idp_issuer = %s AND idp_subject = %s",
        (issuer, member.subject),
    ).fetchone()
    if row:
        return uuid.UUID(str(row[0]))
    user_id = uuid7()
    conn.execute(
        "INSERT INTO app_user (id, idp_issuer, idp_subject, email, display_name)"
        " VALUES (%s, %s, %s, %s, %s)",
        (user_id, issuer, member.subject, member.email, member.name),
    )
    return user_id


def _scope_id(
    conn: psycopg.Connection[Any], tenant_id: uuid.UUID, scope_type: str, code: str | None
) -> uuid.UUID | None:
    if scope_type == "tenant":
        return None
    table = {"legal_entity": "legal_entity", "site": "site"}.get(scope_type)
    if table is None or code is None:
        sys.exit(f"unsupported scope {scope_type}:{code}")
    row = conn.execute(
        f"SELECT id FROM {table} WHERE tenant_id = %s AND lower(code) = lower(%s)",  # noqa: S608
        (tenant_id, code),
    ).fetchone()
    if row is None:
        sys.exit(f"no {scope_type} with code {code!r} in this tenant")
    return uuid.UUID(str(row[0]))


def add_member(
    conn: psycopg.Connection[Any], tenant_id: uuid.UUID, issuer: str, member: Member
) -> uuid.UUID:
    user_id = _ensure_user(conn, issuer, member)
    row = conn.execute(
        "SELECT id FROM membership WHERE tenant_id = %s AND user_id = %s", (tenant_id, user_id)
    ).fetchone()
    if row:
        membership_id = uuid.UUID(str(row[0]))
    else:
        membership_id = uuid7()
        conn.execute(
            "INSERT INTO membership (id, tenant_id, user_id, kind, status)"
            " VALUES (%s, %s, %s, 'internal', 'active')",
            (membership_id, tenant_id, user_id),
        )
        _audit(
            conn,
            tenant_id,
            "membership.created",
            "membership",
            membership_id,
            {"email": member.email},
        )
    for role_code, scope_type, scope_code in member.roles:
        scope_id = _scope_id(conn, tenant_id, scope_type, scope_code)
        inserted = conn.execute(
            "INSERT INTO role_assignment (id, tenant_id, membership_id, role_id, scope_type,"
            " scope_id) SELECT %s, %s, %s, r.id, %s, %s FROM role r"
            " WHERE r.tenant_id IS NULL AND r.code = %s AND r.audience = 'internal'"
            " ON CONFLICT DO NOTHING RETURNING id",
            (uuid7(), tenant_id, membership_id, scope_type, scope_id, role_code),
        ).fetchone()
        if inserted:
            _audit(
                conn,
                tenant_id,
                "role.assigned",
                "membership",
                membership_id,
                {
                    "role": role_code,
                    "scope_type": scope_type,
                    "scope_id": str(scope_id) if scope_id else None,
                },
            )
    return membership_id


def provision_tenant(
    conn: psycopg.Connection[Any],
    *,
    slug: str,
    name: str,
    org_id: str,
    issuer: str,
    currency: str,
    timezone: str,
    region: str,
) -> tuple[uuid.UUID, bool]:
    """Create an active tenant mapped to an IdP organization. Returns (id, created)."""
    row = conn.execute("SELECT id FROM tenant WHERE slug = %s", (slug,)).fetchone()
    if row:
        return uuid.UUID(str(row[0])), False
    tenant_id = uuid7()
    conn.execute(
        "INSERT INTO tenant (id, name, slug, status, default_currency, default_timezone,"
        " data_region) VALUES (%s, %s, %s, 'active', %s, %s, %s)",
        (tenant_id, name, slug, currency, timezone, region),
    )
    conn.execute(
        "INSERT INTO tenant_settings (id, tenant_id) VALUES (%s, %s)", (uuid7(), tenant_id)
    )
    conn.execute(
        "INSERT INTO organization (id, tenant_id, name, idp_issuer, idp_org_id)"
        " VALUES (%s, %s, %s, %s, %s)",
        (uuid7(), tenant_id, name, issuer, org_id),
    )
    _audit(
        conn,
        tenant_id,
        "tenant.provisioned",
        "tenant",
        tenant_id,
        {"slug": slug, "idp_org_id": org_id},
    )
    return tenant_id, True


def _ensure_org_unit(
    conn: psycopg.Connection[Any], tenant_id: uuid.UUID, table: str, values: dict[str, Any]
) -> uuid.UUID:
    row = conn.execute(
        f"SELECT id FROM {table} WHERE tenant_id = %s AND lower(code) = lower(%s)",  # noqa: S608
        (tenant_id, values["code"]),
    ).fetchone()
    if row:
        return uuid.UUID(str(row[0]))
    unit_id = uuid7()
    columns = ", ".join(["id", "tenant_id", *values])
    marks = ", ".join(["%s"] * (len(values) + 2))
    conn.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({marks})",  # noqa: S608
        (unit_id, tenant_id, *values.values()),
    )
    return unit_id


# Synthetic demo data (CLAUDE.md rule 12). Subjects match infrastructure/docker/keycloak/realm.
DEV_TENANTS: list[dict[str, Any]] = [
    {
        "slug": "acme",
        "name": "Acme Distribution (demo)",
        "org_id": "acme",
        "currency": "USD",
        "timezone": "America/Chicago",
        "legal_entities": [
            ("ACME-US", "Acme Distribution Inc.", "USD"),
            ("ACME-DE", "Acme Distribution GmbH", "EUR"),
        ],
        "sites": [
            ("CHI", "ACME-US", "Chicago DC", "America/Chicago"),
            ("HAM", "ACME-DE", "Hamburg DC", "Europe/Berlin"),
        ],
        "members": [
            Member(
                "6f1d3c3e-0d6a-4c7b-9d43-1a0000000001",
                "admin@acme.example",
                "Ada Admin",
                (("tenant_admin", "tenant", None),),
            ),
            Member(
                "6f1d3c3e-0d6a-4c7b-9d43-1a0000000002",
                "buyer@acme.example",
                "Ben Buyer",
                (("buyer", "legal_entity", "ACME-US"),),
            ),
            Member(
                "6f1d3c3e-0d6a-4c7b-9d43-1a0000000003",
                "auditor@acme.example",
                "Ava Auditor",
                (("auditor", "tenant", None),),
            ),
        ],
    },
    {
        "slug": "globex",
        "name": "Globex Supply (demo)",
        "org_id": "globex",
        "currency": "EUR",
        "timezone": "Europe/Berlin",
        "legal_entities": [("GLX-NL", "Globex Supply B.V.", "EUR")],
        "sites": [("RTM", "GLX-NL", "Rotterdam DC", "Europe/Amsterdam")],
        "members": [
            Member(
                "6f1d3c3e-0d6a-4c7b-9d43-1a0000000004",
                "admin@globex.example",
                "Gil Admin",
                (("tenant_admin", "tenant", None),),
            ),
        ],
    },
]


def seed_dev(conn: psycopg.Connection[Any], issuer: str) -> None:
    for spec in DEV_TENANTS:
        tenant_id, created = provision_tenant(
            conn,
            slug=spec["slug"],
            name=spec["name"],
            org_id=spec["org_id"],
            issuer=issuer,
            currency=spec["currency"],
            timezone=spec["timezone"],
            region="local",
        )
        les = {
            code: _ensure_org_unit(
                conn, tenant_id, "legal_entity", {"code": code, "name": name, "base_currency": cur}
            )
            for code, name, cur in spec["legal_entities"]
        }
        for code, le_code, name, tz in spec["sites"]:
            _ensure_org_unit(
                conn,
                tenant_id,
                "site",
                {"code": code, "legal_entity_id": les[le_code], "name": name, "timezone": tz},
            )
        for member in spec["members"]:
            add_member(conn, tenant_id, issuer, member)
        print(f"{'created' if created else 'exists '} tenant {spec['slug']} ({tenant_id})")  # noqa: T201


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="scai-admin", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("provision-tenant", help="create a tenant and its first tenant_admin")
    p.add_argument("--slug", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--org-id", required=True, help="organization id in the IdP's token claim")
    p.add_argument("--issuer", required=True, help="IdP issuer URL, exactly as in tokens")
    p.add_argument("--currency", default="USD")
    p.add_argument("--timezone", default="UTC")
    p.add_argument("--region", default="local")
    p.add_argument("--admin-subject", required=True, help="the admin's `sub` at the IdP")
    p.add_argument("--admin-email", required=True)
    p.add_argument("--admin-name", required=True)
    s = sub.add_parser("seed-dev", help="synthetic demo tenants for the local Keycloak realm")
    s.add_argument("--issuer", default=os.environ.get("SCAI_AUTH_ISSUER", DEV_ISSUER_DEFAULT))
    args = parser.parse_args(argv)

    with _connect() as conn:
        if args.command == "provision-tenant":
            tenant_id, created = provision_tenant(
                conn,
                slug=args.slug,
                name=args.name,
                org_id=args.org_id,
                issuer=args.issuer,
                currency=args.currency,
                timezone=args.timezone,
                region=args.region,
            )
            add_member(
                conn,
                tenant_id,
                args.issuer,
                Member(
                    args.admin_subject,
                    args.admin_email,
                    args.admin_name,
                    (("tenant_admin", "tenant", None),),
                ),
            )
            print(f"{'created' if created else 'exists'} tenant {args.slug} ({tenant_id})")  # noqa: T201
        else:
            if os.environ.get("SCAI_ENVIRONMENT", "local") not in ("local", "test"):
                sys.exit("seed-dev only runs in local or test environments")
            seed_dev(conn, args.issuer)
