"""Prompt 9 security tests against the real database (``make test-integration``).

Each run provisions two fresh synthetic tenants (A and B) with random slugs, so it does not depend
on or disturb the demo seed. Covers: unauthenticated and malformed tokens, cross-tenant reads and
writes, IDOR within a tenant, role escalation, stale sessions, deactivation, MFA, missing tenant
context, RLS, append-only audit and background-worker isolation.
"""

import asyncio
import os
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import errors
from scai import admin
from scai.config import ApiSettings
from scai.main import create_app
from scai.platform.database import create_engine, tenant_transaction
from scai.shared import job_context as jc
from sqlalchemy import text

pytestmark = pytest.mark.integration
TEST_ISSUER = "https://id.test.example/realms/scai"  # same as the tokens fixture's issuer
TokenFactory = Any  # the `tokens` fixture from tests/conftest.py


def _libpq(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.skip(f"{name} not set (run make test-integration)")
    return value


@dataclass
class Tenant:
    id: uuid.UUID
    org: str
    le: dict[str, uuid.UUID] = field(default_factory=dict)
    site: dict[str, uuid.UUID] = field(default_factory=dict)
    members: dict[str, tuple[str, uuid.UUID]] = field(default_factory=dict)  # name → (sub, mid)


def _provision(conn: psycopg.Connection[Any], label: str, members: dict[str, tuple]) -> Tenant:
    slug = f"t-{label}-{uuid.uuid4().hex[:8]}"
    tenant_id, _ = admin.provision_tenant(
        conn,
        slug=slug,
        name=f"Test {label}",
        org_id=slug,
        issuer=TEST_ISSUER,
        currency="USD",
        timezone="UTC",
        region="test",
    )
    t = Tenant(tenant_id, slug)
    for code in ("LE1", "LE2"):
        t.le[code] = admin._ensure_org_unit(
            conn, tenant_id, "legal_entity", {"code": code, "name": code, "base_currency": "USD"}
        )
    for code, le in (("S1", "LE1"), ("S2", "LE2")):
        t.site[code] = admin._ensure_org_unit(
            conn,
            tenant_id,
            "site",
            {"code": code, "legal_entity_id": t.le[le], "name": code, "timezone": "UTC"},
        )
    for name, roles in members.items():
        subject = f"{slug}-{name}"
        mid = admin.add_member(
            conn,
            tenant_id,
            TEST_ISSUER,
            admin.Member(subject, f"{name}@{slug}.example", name, roles),
        )
        t.members[name] = (subject, mid)
    return t


@dataclass
class World:
    a: Tenant
    b: Tenant
    app_url: str
    migrator_url: str


@pytest.fixture(scope="module")
def world(tokens: TokenFactory) -> World:
    assert tokens.issuer == TEST_ISSUER
    app_url = _env("SCAI_DATABASE_URL")
    migrator_url = _env("SCAI_MIGRATION_DATABASE_URL")
    with psycopg.connect(_libpq(migrator_url)) as conn:
        a = _provision(
            conn,
            "a",
            {
                "admin": (("tenant_admin", "tenant", None),),
                "admin2": (("tenant_admin", "tenant", None),),
                "le_admin": (("tenant_admin", "legal_entity", "LE1"),),
                "buyer": (("buyer", "legal_entity", "LE1"),),
                "site_user": (("planner", "site", "S2"),),
                "auditor": (("auditor", "tenant", None),),
                "target": (("planner", "tenant", None),),
            },
        )
        b = _provision(conn, "b", {"admin": (("tenant_admin", "tenant", None),)})
    return World(a, b, app_url, migrator_url)


@pytest.fixture(scope="module")
def api(world: World, tokens: TokenFactory) -> Iterator[TestClient]:
    settings = ApiSettings(
        log_format="text",
        database_url=world.app_url,  # type: ignore[arg-type]
        auth_issuer=TEST_ISSUER,
    )
    with TestClient(
        create_app(settings, token_keys=tokens.keys()), raise_server_exceptions=False
    ) as client:
        yield client


def auth(tokens: TokenFactory, t: Tenant, member: str, **kw: Any) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens.mint(t.members[member][0], t.org, **kw)}"}


def _sql(url: str, query: str, *params: Any) -> list[tuple[Any, ...]]:
    with psycopg.connect(_libpq(url)) as conn:
        return conn.execute(query, params).fetchall()  # type: ignore[arg-type]


# ---- authentication -------------------------------------------------------------------------


def test_me(api: TestClient, tokens: TokenFactory, world: World) -> None:
    r = api.get("/api/v1/me", headers=auth(tokens, world.a, "buyer"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tenant"]["id"] == str(world.a.id)
    assert body["roles"] == [
        {"role": "buyer", "scope": {"type": "legal_entity", "id": str(world.a.le["LE1"])}}
    ]
    perms = api.get("/api/v1/me/permissions", headers=auth(tokens, world.a, "buyer")).json()
    assert {p["permission"] for p in perms["data"]} == {"org:read", "tenant:read"}


@pytest.mark.parametrize("case", ["no_org", "unknown_subject", "other_org", "portal_audience"])
def test_token_must_map_to_an_active_membership(
    api: TestClient, tokens: TokenFactory, world: World, case: str
) -> None:
    subject = world.a.members["admin"][0]
    token = {
        "no_org": lambda: tokens.mint(subject, None),
        "unknown_subject": lambda: tokens.mint("nobody", world.a.org),
        # A's admin claiming B's organization: no membership there.
        "other_org": lambda: tokens.mint(subject, world.b.org),
        "portal_audience": lambda: tokens.mint(subject, world.a.org, audience="scai-portal"),
    }[case]()
    r = api.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401
    assert r.json()["code"] == "UNAUTHENTICATED"


def test_supplier_membership_cannot_use_internal_api(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    subject = f"{world.a.org}-supplier"
    with psycopg.connect(_libpq(world.migrator_url)) as conn:
        user_id = admin._ensure_user(
            conn, TEST_ISSUER, admin.Member(subject, "s@example.test", "Supplier", ())
        )
        conn.execute(
            "INSERT INTO membership (id, tenant_id, user_id, kind, status)"
            " VALUES (gen_random_uuid(), %s, %s, 'supplier', 'active')",
            (world.a.id, user_id),
        )
    headers = {"Authorization": f"Bearer {tokens.mint(subject, world.a.org)}"}
    assert api.get("/api/v1/me", headers=headers).status_code == 401


def test_every_endpoint_rejects_missing_and_bad_tokens(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    other_key_token = tokens.mint(world.a.members["admin"][0], world.a.org, kid="rotated-away")
    for route in api.app.routes:  # type: ignore[attr-defined]
        path = getattr(route, "path", "")
        if "x-permission" not in (getattr(route, "openapi_extra", None) or {}):
            continue  # health checks and the dev-only OpenAPI document are public
        concrete = (
            path.replace("{entity_id}", str(uuid.uuid4()))
            .replace("{site_id}", str(uuid.uuid4()))
            .replace("{membership_id}", str(uuid.uuid4()))
            .replace("{assignment_id}", str(uuid.uuid4()))
        )
        for method in route.methods:  # type: ignore[attr-defined]
            for headers in (
                {},
                {"Authorization": f"Bearer {other_key_token}"},
                {"Authorization": "Bearer not-a-jwt"},
            ):
                r = api.request(method, concrete, headers=headers, json={})
                assert r.status_code == 401, f"{method} {path} {headers} → {r.status_code}"


# ---- tenant isolation -----------------------------------------------------------------------


def test_cross_tenant_reads_and_writes_are_not_found(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    h = auth(tokens, world.a, "admin")
    b_le, b_site = world.b.le["LE1"], world.b.site["S1"]
    assert api.get(f"/api/v1/legal-entities/{b_le}", headers=h).status_code == 404
    assert api.get(f"/api/v1/sites/{b_site}", headers=h).status_code == 404
    r = api.patch(
        f"/api/v1/legal-entities/{b_le}",
        headers={**h, "If-Match": '"v1"'},
        json={"name": "hijacked"},
    )
    assert r.status_code == 404
    r = api.post(f"/api/v1/sites/{b_site}:archive", headers={**h, "If-Match": '"v1"'})
    assert r.status_code == 404
    r = api.post(
        "/api/v1/sites",
        headers=h,
        json={"legal_entity_id": str(b_le), "code": "X1", "name": "x", "timezone": "UTC"},
    )
    assert r.status_code == 400
    b_member = world.b.members["admin"][1]
    assert api.get(f"/api/v1/users/{b_member}/role-assignments", headers=h).status_code == 404
    r = api.post(
        f"/api/v1/users/{b_member}/role-assignments",
        headers=h,
        json={"role": "buyer", "scope_type": "tenant"},
    )
    assert r.status_code == 404
    listed = api.get("/api/v1/legal-entities", headers=h).json()["data"]
    assert {e["id"] for e in listed} == {str(i) for i in world.a.le.values()}
    users = api.get("/api/v1/users", headers=h).json()["data"]
    assert str(b_member) not in {u["membership_id"] for u in users}


def test_tenant_id_in_body_is_rejected(api: TestClient, tokens: TokenFactory, world: World) -> None:
    r = api.post(
        "/api/v1/legal-entities",
        headers=auth(tokens, world.a, "admin"),
        json={"code": "Z9", "name": "z", "base_currency": "USD", "tenant_id": str(world.b.id)},
    )
    assert r.status_code == 400
    assert r.json()["errors"][0]["code"] == "UNKNOWN_FIELD"


# ---- scope (IDOR within a tenant) and 403 vs 404 --------------------------------------------


def test_scoped_user_only_sees_records_in_scope(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    a = world.a
    buyer = auth(tokens, a, "buyer")  # buyer at LE1
    assert api.get(f"/api/v1/legal-entities/{a.le['LE1']}", headers=buyer).status_code == 200
    assert api.get(f"/api/v1/legal-entities/{a.le['LE2']}", headers=buyer).status_code == 404
    assert api.get(f"/api/v1/sites/{a.site['S2']}", headers=buyer).status_code == 404
    sites = api.get("/api/v1/sites", headers=buyer).json()["data"]
    assert [s["id"] for s in sites] == [str(a.site["S1"])]

    site_user = auth(tokens, a, "site_user")  # planner at site S2 (under LE2)
    les = api.get("/api/v1/legal-entities", headers=site_user).json()["data"]
    assert [e["id"] for e in les] == [str(a.le["LE2"])]  # parent of its site only
    sites = api.get("/api/v1/sites", headers=site_user).json()["data"]
    assert [s["id"] for s in sites] == [str(a.site["S2"])]


def test_visible_but_unauthorized_action_is_forbidden_and_audited(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    a = world.a
    r = api.patch(
        f"/api/v1/legal-entities/{a.le['LE1']}",
        headers={**auth(tokens, a, "buyer"), "If-Match": '"v1"'},
        json={"name": "x"},
    )
    assert r.status_code == 403
    rows = _sql(
        world.migrator_url,
        "SELECT outcome, change_summary->>'permission' FROM audit_event"
        " WHERE tenant_id = %s AND action = 'authz.denied' AND actor_id ="
        " (SELECT user_id FROM membership WHERE id = %s)",
        a.id,
        a.members["buyer"][1],
    )
    assert ("denied", "org:manage") in rows


def test_scoped_admin_cannot_manage_outside_scope(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    a = world.a
    h = auth(tokens, a, "le_admin")  # tenant_admin at LE1 only
    r = api.post(
        "/api/v1/sites",
        headers=h,
        json={"legal_entity_id": str(a.le["LE2"]), "code": "NOPE", "name": "x", "timezone": "UTC"},
    )
    assert r.status_code == 400  # LE2 is not even visible to this admin
    r = api.post(
        "/api/v1/legal-entities",
        headers=h,
        json={"code": "NEW", "name": "x", "base_currency": "USD"},
    )
    assert r.status_code == 403  # creating legal entities needs tenant-wide scope


def test_create_update_archive_with_versions(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    h = auth(tokens, world.a, "admin")
    le = api.post(
        "/api/v1/legal-entities",
        headers=h,
        json={"code": "LE9", "name": "Nine", "base_currency": "EUR"},
    )
    assert le.status_code == 201, le.text
    assert le.headers["ETag"] == '"v1"'
    le_id = le.json()["id"]
    dup = api.post(
        "/api/v1/legal-entities",
        headers=h,
        json={"code": "le9", "name": "dup", "base_currency": "EUR"},
    )
    assert dup.status_code == 409
    assert dup.json()["code"] == "DUPLICATE_CODE"
    site = api.post(
        "/api/v1/sites",
        headers=h,
        json={
            "legal_entity_id": le_id,
            "code": "S9",
            "name": "Nine DC",
            "timezone": "Europe/Paris",
        },
    )
    assert site.status_code == 201, site.text
    no_match = api.patch(f"/api/v1/legal-entities/{le_id}", headers=h, json={"name": "x"})
    assert no_match.status_code == 428
    stale = api.patch(
        f"/api/v1/legal-entities/{le_id}", headers={**h, "If-Match": '"v7"'}, json={"name": "x"}
    )
    assert stale.status_code == 412
    ok = api.patch(
        f"/api/v1/legal-entities/{le_id}",
        headers={**h, "If-Match": '"v1"'},
        json={"name": "Nine B.V."},
    )
    assert ok.status_code == 200
    assert ok.json()["version"] == 2
    blocked = api.post(f"/api/v1/legal-entities/{le_id}:archive", headers={**h, "If-Match": '"v2"'})
    assert blocked.status_code == 409  # still has an active site
    s = api.post(f"/api/v1/sites/{site.json()['id']}:archive", headers={**h, "If-Match": '"v1"'})
    assert s.status_code == 200
    assert s.json()["status"] == "archived"
    done = api.post(f"/api/v1/legal-entities/{le_id}:archive", headers={**h, "If-Match": '"v2"'})
    assert done.status_code == 200
    assert done.json()["status"] == "archived"
    actions = {
        r[0]
        for r in _sql(
            world.migrator_url,
            "SELECT action FROM audit_event WHERE tenant_id = %s AND resource_id = %s",
            world.a.id,
            uuid.UUID(le_id),
        )
    }
    assert actions == {
        "org.legal_entity_created",
        "org.legal_entity_updated",
        "org.legal_entity_archived",
    }


# ---- role escalation ------------------------------------------------------------------------


def _assign(api: TestClient, headers: dict[str, str], mid: uuid.UUID, **body: Any) -> Any:
    return api.post(f"/api/v1/users/{mid}/role-assignments", headers=headers, json=body)


def test_role_escalation_is_blocked(api: TestClient, tokens: TokenFactory, world: World) -> None:
    a = world.a
    buyer_mid, target_mid = a.members["buyer"][1], a.members["target"][1]
    # No role:assign at all.
    r = _assign(api, auth(tokens, a, "buyer"), buyer_mid, role="tenant_admin", scope_type="tenant")
    assert r.status_code == 403
    # Nobody grants themselves anything, admins included.
    r = _assign(
        api, auth(tokens, a, "admin"), a.members["admin"][1], role="buyer", scope_type="tenant"
    )
    assert r.status_code == 403
    assert r.json()["code"] == "SELF_GRANT_FORBIDDEN"
    # A legal-entity admin cannot grant tenant-wide roles or roles on another legal entity.
    le_admin = auth(tokens, a, "le_admin")
    r = _assign(api, le_admin, target_mid, role="tenant_admin", scope_type="tenant")
    assert r.status_code == 403
    r = _assign(
        api,
        le_admin,
        target_mid,
        role="buyer",
        scope_type="legal_entity",
        scope_id=str(a.le["LE2"]),
    )
    assert r.status_code == 403
    # Supplier roles never go to internal members.
    r = _assign(
        api, auth(tokens, a, "admin"), target_mid, role="supplier_user", scope_type="tenant"
    )
    assert r.status_code == 400
    # Allowed inside its scope, and idempotent.
    r = _assign(
        api, le_admin, target_mid, role="buyer", scope_type="site", scope_id=str(a.site["S1"])
    )
    assert r.status_code == 201, r.text
    again = _assign(
        api, le_admin, target_mid, role="buyer", scope_type="site", scope_id=str(a.site["S1"])
    )
    assert again.status_code == 200
    assert again.json()["id"] == r.json()["id"]
    # The auditor can read assignments but not change them.
    auditor = auth(tokens, a, "auditor")
    assert (
        api.get(f"/api/v1/users/{target_mid}/role-assignments", headers=auditor).status_code == 200
    )
    gone = api.delete(
        f"/api/v1/users/{target_mid}/role-assignments/{r.json()['id']}", headers=auditor
    )
    assert gone.status_code == 403
    gone = api.delete(
        f"/api/v1/users/{target_mid}/role-assignments/{r.json()['id']}", headers=le_admin
    )
    assert gone.status_code == 204


def test_last_tenant_admin_is_protected(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    with psycopg.connect(_libpq(world.migrator_url)) as conn:
        solo = _provision(
            conn,
            "solo",
            {"admin": (("tenant_admin", "tenant", None),), "other": (("buyer", "tenant", None),)},
        )
    h = auth(tokens, solo, "admin")
    mid = solo.members["admin"][1]
    assignments = api.get(f"/api/v1/users/{mid}/role-assignments", headers=h).json()["data"]
    r = api.delete(f"/api/v1/users/{mid}/role-assignments/{assignments[0]['id']}", headers=h)
    assert r.status_code == 409


# ---- sessions, deactivation, MFA ------------------------------------------------------------


def test_revoked_session_is_stale(api: TestClient, tokens: TokenFactory, world: World) -> None:
    a = world.a
    old = auth(tokens, a, "auditor", issued_at=time.time() - 60)
    assert api.get("/api/v1/me", headers=old).status_code == 200
    assert api.post("/api/v1/me:revoke-sessions", headers=old).status_code == 204
    r = api.get("/api/v1/me", headers=old)
    assert r.status_code == 401
    assert r.json()["detail"] == "Session has ended"
    fresh = auth(tokens, a, "auditor", issued_at=time.time() + 2)
    assert api.get("/api/v1/me", headers=fresh).status_code == 200


def test_deactivated_member_is_locked_out(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    a = world.a
    victim = auth(tokens, a, "site_user", issued_at=time.time() - 30)
    assert api.get("/api/v1/me", headers=victim).status_code == 200
    h = auth(tokens, a, "admin")
    mid = a.members["site_user"][1]
    me = api.get("/api/v1/users", headers=h).json()["data"]
    version = next(u["version"] for u in me if u["membership_id"] == str(mid))
    assert api.post(f"/api/v1/users/{mid}:deactivate", headers=h).status_code == 428
    r = api.post(f"/api/v1/users/{mid}:deactivate", headers={**h, "If-Match": f'"v{version}"'})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "deactivated"
    assert api.get("/api/v1/me", headers=victim).status_code == 401
    assert api.get("/api/v1/me", headers=auth(tokens, a, "site_user")).status_code == 401
    self_off = api.post(
        f"/api/v1/users/{a.members['admin'][1]}:deactivate", headers={**h, "If-Match": '"v1"'}
    )
    assert self_off.status_code == 403


def test_tenant_requiring_mfa(api: TestClient, tokens: TokenFactory, world: World) -> None:
    with psycopg.connect(_libpq(world.migrator_url)) as conn:
        conn.execute(
            "UPDATE tenant_settings SET require_mfa = true WHERE tenant_id = %s", (world.b.id,)
        )
    try:
        r = api.get("/api/v1/me", headers=auth(tokens, world.b, "admin", amr=["pwd"]))
        assert r.status_code == 401
        r = api.get("/api/v1/me", headers=auth(tokens, world.b, "admin", amr=["pwd", "otp"]))
        assert r.status_code == 200
    finally:
        with psycopg.connect(_libpq(world.migrator_url)) as conn:
            conn.execute(
                "UPDATE tenant_settings SET require_mfa = false WHERE tenant_id = %s", (world.b.id,)
            )


# ---- database layer -------------------------------------------------------------------------


def test_missing_tenant_context_fails_closed(world: World) -> None:
    with (
        pytest.raises(errors.InsufficientPrivilege, match="tenant context is not set"),
        psycopg.connect(_libpq(world.app_url)) as conn,
    ):
        conn.execute("SELECT * FROM legal_entity")


def test_rls_hides_and_blocks_other_tenants(world: World) -> None:
    with psycopg.connect(_libpq(world.app_url)) as conn:
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (str(world.a.id),))
        # No WHERE clause: RLS alone must hide tenant B.
        tenants = {r[0] for r in conn.execute("SELECT tenant_id FROM legal_entity").fetchall()}
        assert tenants == {world.a.id}
        with pytest.raises(errors.InsufficientPrivilege, match="row-level security"):
            conn.execute(
                "INSERT INTO legal_entity (id, tenant_id, code, name, base_currency)"
                " VALUES (gen_random_uuid(), %s, 'EVIL', 'x', 'USD')",
                (world.b.id,),
            )


def _as_app(world: World, statement: str) -> None:
    with psycopg.connect(_libpq(world.app_url)) as conn:
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (str(world.a.id),))
        conn.execute(statement)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO tenant (id, name, slug, status, default_currency, default_timezone,"
        " data_region) VALUES (gen_random_uuid(), 'x', 'evil-co', 'active', 'USD', 'UTC', 'x')",
        "UPDATE role SET code = 'x'",
        "INSERT INTO role_permission SELECT id, id FROM role LIMIT 1",
        "UPDATE app_user SET idp_subject = 'stolen'",
        "UPDATE audit_event SET outcome = 'success'",
        "DELETE FROM audit_event",
    ],
)
def test_runtime_role_cannot_change_protected_tables(world: World, statement: str) -> None:
    with pytest.raises(errors.InsufficientPrivilege):
        _as_app(world, statement)


def test_audit_trigger_blocks_even_the_owner(world: World) -> None:
    with (
        psycopg.connect(_libpq(world.migrator_url)) as conn,
        pytest.raises(errors.ObjectNotInPrerequisiteState),
    ):
        conn.execute("DELETE FROM audit_event WHERE tenant_id = %s", (world.a.id,))


# ---- background workers ---------------------------------------------------------------------


def test_worker_reads_only_the_tenant_in_its_signed_context(world: World) -> None:
    keys = jc.JobContextKeys(current=os.urandom(32))
    envelope = jc.seal(
        jc.JobContext(
            tenant_id=world.a.id,
            actor_type="system",
            actor_id=None,
            correlation_id="wf-1",
            purpose="test.read",
        ),
        keys,
    )
    # A payload field claiming tenant B is ignored: the context comes from the envelope only.
    payload = {"context": envelope, "tenant_id": str(world.b.id)}

    async def run() -> set[uuid.UUID]:
        ctx = jc.open_envelope(payload["context"], keys, expected_purpose="test.read")
        engine = create_engine(world.app_url)
        try:
            async with tenant_transaction(engine, ctx.tenant_id) as conn:
                rows = await conn.execute(text("SELECT tenant_id FROM legal_entity"))
                return {r[0] for r in rows}
        finally:
            await engine.dispose()

    assert asyncio.run(run()) == {world.a.id}
    forged = envelope.replace(envelope.split(".")[2], "A" * 43)
    with pytest.raises(jc.JobContextError):
        jc.open_envelope(forged, keys, expected_purpose="test.read")


def test_tenant_setting_does_not_leak_between_pooled_transactions(world: World) -> None:
    async def run() -> None:
        engine = create_engine(world.app_url)
        try:
            async with tenant_transaction(engine, world.a.id):
                pass
            async with engine.connect() as conn:  # same pooled connection, no tenant set
                value = await conn.scalar(text("SELECT current_setting('app.tenant_id', true)"))
                assert value in (None, "")
        finally:
            await engine.dispose()

    asyncio.run(run())
