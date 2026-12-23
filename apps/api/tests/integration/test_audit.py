"""Prompt 10 audit tests against the real database (``make test-integration``).

Fresh synthetic tenants per run. Covers: who may read the audit log, tenant isolation of reads,
filters and paging, audited 404s (TC-SEC-01), rejected sign-ins, tenant settings, export,
tamper resistance for the runtime role and the owner, retention purge and worker actors.
"""

import asyncio
import csv
import io
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import errors
from scai import admin
from scai.audit import recorder
from scai.platform.database import create_engine, tenant_transaction
from scai.shared import job_context as jc

from .support import World, _env, _libpq, _provision, _sql, auth

pytestmark = pytest.mark.integration
TokenFactory = Any


@pytest.fixture(scope="module")
def world(tokens: TokenFactory) -> World:
    app_url = _env("SCAI_DATABASE_URL")
    migrator_url = _env("SCAI_MIGRATION_DATABASE_URL")
    with psycopg.connect(_libpq(migrator_url)) as conn:
        a = _provision(
            conn,
            "audit-a",
            {
                "admin": (("tenant_admin", "tenant", None),),
                "le_admin": (("tenant_admin", "legal_entity", "LE1"),),
                "auditor": (("auditor", "tenant", None),),
                "buyer": (("buyer", "legal_entity", "LE1"),),
                "leaver": (("planner", "tenant", None),),
            },
        )
        b = _provision(conn, "audit-b", {"admin": (("tenant_admin", "tenant", None),)})
    return World(a, b, app_url, migrator_url)


def _events(world: World, tenant_id: uuid.UUID, correlation: str) -> list[tuple[Any, ...]]:
    return _sql(
        world.migrator_url,
        "SELECT action, outcome, reason_code, resource_type, resource_id, actor_id"
        " FROM audit_event WHERE tenant_id = %s AND correlation_id = %s ORDER BY id",
        tenant_id,
        correlation,
    )


def _cid() -> str:
    return f"t-{uuid.uuid4().hex}"


# ---- who may read ---------------------------------------------------------------------------


@pytest.mark.parametrize(("member", "status"), [("auditor", 200), ("admin", 200), ("buyer", 403)])
def test_audit_read_needs_audit_permission(
    api: TestClient, tokens: TokenFactory, world: World, member: str, status: int
) -> None:
    r = api.get("/api/v1/audit-events", headers=auth(tokens, world.a, member))
    assert r.status_code == status, r.text


def test_scoped_audit_permission_is_not_enough(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    # tenant_admin for one legal entity has audit:read only in that scope: the log spans the tenant.
    r = api.get("/api/v1/audit-events", headers=auth(tokens, world.a, "le_admin"))
    assert r.status_code == 403
    assert r.json()["code"] == "FORBIDDEN"


def test_audit_reads_are_tenant_isolated(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    b_event = _sql(
        world.migrator_url,
        "SELECT id FROM audit_event WHERE tenant_id = %s LIMIT 1",
        world.b.id,
    )[0][0]
    h = auth(tokens, world.a, "auditor")
    page = api.get("/api/v1/audit-events", params={"limit": 200}, headers=h).json()
    assert page["data"]
    assert str(b_event) not in {e["id"] for e in page["data"]}
    assert all(
        e["resource_id"] != str(world.b.id) or e["action"] != "tenant.provisioned"
        for e in page["data"]
    )
    cid = _cid()
    r = api.get(f"/api/v1/audit-events/{b_event}", headers={**h, "X-Correlation-Id": cid})
    assert r.status_code == 404
    assert _events(world, world.a.id, cid)[0][:3] == ("authz.not_visible", "denied", "NOT_FOUND")


# ---- filters and paging ---------------------------------------------------------------------


def test_filters_and_paging(api: TestClient, tokens: TokenFactory, world: World) -> None:
    admin_h = auth(tokens, world.a, "admin")
    for code in ("F1", "F2", "F3"):
        created = api.post(
            "/api/v1/legal-entities",
            json={"code": f"{code}-{uuid.uuid4().hex[:6]}", "name": code, "base_currency": "USD"},
            headers=admin_h,
        )
        assert created.status_code == 201, created.text
    last_id = created.json()["id"]
    admin_id = _sql(
        world.migrator_url,
        "SELECT user_id FROM membership WHERE id = %s",
        world.a.members["admin"][1],
    )[0][0]
    h = auth(tokens, world.a, "auditor")

    exact = api.get(
        "/api/v1/audit-events",
        params={"action": "org.legal_entity_created", "actor_id": str(admin_id)},
        headers=h,
    ).json()["data"]
    assert len(exact) == 3
    assert {e["action"] for e in exact} == {"org.legal_entity_created"}
    assert exact[0]["resource_id"] == last_id  # newest first

    prefix = api.get("/api/v1/audit-events", params={"action": "org.*"}, headers=h).json()["data"]
    assert len(prefix) >= 3
    assert all(e["action"].startswith("org.") for e in prefix)

    one = api.get("/api/v1/audit-events", params={"resource_id": last_id}, headers=h).json()
    assert [e["resource_id"] for e in one["data"]] == [last_id]

    seen: list[str] = []
    cursor = None
    for _ in range(3):
        params: dict[str, Any] = {"action": "org.legal_entity_created", "limit": 1}
        if cursor:
            params["cursor"] = cursor
        page = api.get("/api/v1/audit-events", params=params, headers=h).json()
        seen += [e["id"] for e in page["data"]]
        cursor = page["page"]["next_cursor"]
    assert len(seen) == len(set(seen)) == 3
    assert seen == sorted(seen, reverse=True)

    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    empty = api.get("/api/v1/audit-events", params={"occurred_from": future}, headers=h).json()
    assert empty["data"] == []
    denied = api.get("/api/v1/audit-events", params={"outcome": "denied"}, headers=h).json()
    assert all(e["outcome"] == "denied" for e in denied["data"])


@pytest.mark.parametrize(
    "params",
    [
        {"occurred_from": "2026-12-10T00:00:00Z", "occurred_to": "2026-12-01T00:00:00Z"},
        {"occurred_from": "2026-12-01T00:00:00"},  # no timezone
        {"action": "Org.%"},
        {"outcome": "maybe"},
        {"cursor": "not-a-cursor"},
    ],
)
def test_bad_filters_are_rejected(
    api: TestClient, tokens: TokenFactory, world: World, params: dict[str, str]
) -> None:
    r = api.get("/api/v1/audit-events", params=params, headers=auth(tokens, world.a, "auditor"))
    assert r.status_code == 400, r.text


# ---- security events ------------------------------------------------------------------------


def test_cross_tenant_lookup_is_audited_as_not_visible(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    """TC-SEC-01: 404 to the caller and a denied audit event in the caller's tenant."""
    cid = _cid()
    target = world.b.le["LE1"]
    r = api.get(
        f"/api/v1/legal-entities/{target}",
        headers={**auth(tokens, world.a, "admin"), "X-Correlation-Id": cid},
    )
    assert r.status_code == 404
    action, outcome, reason, rtype, rid, _ = _events(world, world.a.id, cid)[0]
    assert (action, outcome, reason, rtype, rid) == (
        "authz.not_visible",
        "denied",
        "NOT_FOUND",
        "legal_entity",
        target,
    )
    assert _events(world, world.b.id, cid) == []  # nothing is written into the other tenant


def test_rejected_sign_in_is_audited_in_the_tenant(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    mid = world.a.members["leaver"][1]
    with psycopg.connect(_libpq(world.migrator_url)) as conn:
        conn.execute(
            "UPDATE membership SET status = 'deactivated', deactivated_at = now() WHERE id = %s",
            (mid,),
        )
    cid = _cid()
    headers = {**auth(tokens, world.a, "leaver"), "X-Correlation-Id": cid}
    assert api.get("/api/v1/me", headers=headers).status_code == 401
    rows = _events(world, world.a.id, cid)
    assert rows[0][:5] == (
        "auth.login_rejected",
        "denied",
        "MEMBERSHIP_INACTIVE",
        "membership",
        mid,
    )
    # The same rejection again within a minute is not written twice.
    cid2 = _cid()
    assert api.get("/api/v1/me", headers={**headers, "X-Correlation-Id": cid2}).status_code == 401
    assert _events(world, world.a.id, cid2) == []


def test_rejection_without_a_tenant_goes_to_the_platform_log(
    api: TestClient, tokens: TokenFactory, world: World
) -> None:
    cid = _cid()
    token = tokens.mint(f"stranger-{uuid.uuid4().hex[:8]}", "no-such-org")
    r = api.get("/api/v1/me", headers={"Authorization": f"Bearer {token}", "X-Correlation-Id": cid})
    assert r.status_code == 401
    rows = _sql(
        world.migrator_url,
        "SELECT action, reason_code, tenant_id, change_summary->>'org'"
        " FROM platform_audit_event WHERE correlation_id = %s",
        cid,
    )
    assert rows == [("auth.login_rejected", "NO_MEMBERSHIP", None, "no-such-org")]


def test_forged_tokens_are_not_stored(api: TestClient, world: World) -> None:
    cid = _cid()
    r = api.get(
        "/api/v1/me",
        headers={"Authorization": "Bearer eyJhbGciOi.forged.x", "X-Correlation-Id": cid},
    )
    assert r.status_code == 401
    query = "SELECT count(*) FROM {} WHERE correlation_id = %s"
    for table in ("audit_event", "platform_audit_event"):
        assert _sql(world.migrator_url, query.format(table), cid) == [(0,)]


# ---- tenant settings ------------------------------------------------------------------------


def test_retention_setting(api: TestClient, tokens: TokenFactory, world: World) -> None:
    h = auth(tokens, world.a, "admin")
    current = api.get("/api/v1/tenant/settings", headers=h)
    assert current.status_code == 200
    assert current.json()["audit_retention_days"] == 2555
    etag = current.headers["ETag"]

    assert (
        api.patch(
            "/api/v1/tenant/settings", json={"audit_retention_days": 3650}, headers=h
        ).status_code
        == 428
    )
    too_short = api.patch(
        "/api/v1/tenant/settings",
        json={"audit_retention_days": 30},
        headers={**h, "If-Match": etag},
    )
    assert too_short.status_code == 400
    unknown = api.patch(
        "/api/v1/tenant/settings", json={"require_mfa": False}, headers={**h, "If-Match": etag}
    )
    assert unknown.status_code == 400
    auditor = api.patch(
        "/api/v1/tenant/settings",
        json={"audit_retention_days": 3650},
        headers={**auth(tokens, world.a, "auditor"), "If-Match": etag},
    )
    assert auditor.status_code == 403

    cid = _cid()
    ok = api.patch(
        "/api/v1/tenant/settings",
        json={"audit_retention_days": 3650},
        headers={**h, "If-Match": etag, "X-Correlation-Id": cid},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["audit_retention_days"] == 3650
    summary = _sql(
        world.migrator_url,
        "SELECT change_summary FROM audit_event WHERE correlation_id = %s"
        " AND action = 'tenant.settings_updated'",
        cid,
    )[0][0]
    assert summary == {"audit_retention_days": {"old": 2555, "new": 3650}}
    stale = api.patch(
        "/api/v1/tenant/settings",
        json={"audit_retention_days": 2555},
        headers={**h, "If-Match": etag},
    )
    assert stale.status_code == 412


# ---- export ---------------------------------------------------------------------------------


def _range(days: int = 1) -> dict[str, str]:
    now = datetime.now(UTC)
    return {
        "occurred_from": (now - timedelta(days=days)).isoformat(),
        "occurred_to": (now + timedelta(minutes=5)).isoformat(),
    }


def test_export_csv_and_ndjson(api: TestClient, tokens: TokenFactory, world: World) -> None:
    h = auth(tokens, world.a, "auditor")
    cid = _cid()
    r = api.get(
        "/api/v1/audit-events:export",
        params=_range(),
        headers={**h, "X-Correlation-Id": cid},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert rows
    assert int(r.headers["X-Row-Count"]) == len(rows)
    assert {"id", "action", "change_summary", "ip_hash"} <= set(rows[0])
    exported = _events(world, world.a.id, cid)
    assert exported[0][0] == "audit.exported"

    nd = api.get(
        "/api/v1/audit-events:export",
        params={**_range(), "format": "ndjson", "action": "org.*"},
        headers=h,
    )
    assert nd.status_code == 200
    lines = [json.loads(line) for line in nd.text.splitlines()]
    assert lines
    assert all(line["action"].startswith("org.") for line in lines)


@pytest.mark.parametrize(
    ("params", "member", "status"),
    [
        ({}, "auditor", 400),  # range required
        (_range(400), "auditor", 400),  # at most 366 days
        (_range(), "buyer", 403),
    ],
)
def test_export_limits(
    api: TestClient,
    tokens: TokenFactory,
    world: World,
    params: dict[str, str],
    member: str,
    status: int,
) -> None:
    r = api.get("/api/v1/audit-events:export", params=params, headers=auth(tokens, world.a, member))
    assert r.status_code == status, r.text


# ---- tamper resistance ----------------------------------------------------------------------


def _as_app(world: World, *statements: str) -> None:
    with psycopg.connect(_libpq(world.app_url)) as conn:
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (str(world.a.id),))
        for statement in statements:
            conn.execute(statement)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "statements",
    [
        ("SELECT count(*) FROM platform_audit_event",),
        ("UPDATE platform_audit_event SET outcome = 'success'",),
        ("DELETE FROM platform_audit_event",),
        ("ALTER TABLE audit_event DISABLE TRIGGER audit_event_append_only",),
        ("DROP TRIGGER audit_event_append_only ON audit_event",),
        ("SELECT app_purge_expired_audit(gen_random_uuid(), true, 10)",),
        (
            "SELECT set_config('app.audit_retention_purge', 'on', true)",
            "DELETE FROM audit_event",
        ),
        ("TRUNCATE audit_event",),
    ],
)
def test_runtime_role_cannot_tamper(world: World, statements: tuple[str, ...]) -> None:
    with pytest.raises(errors.InsufficientPrivilege):
        _as_app(world, *statements)


def test_runtime_role_cannot_write_another_tenants_audit(world: World) -> None:
    with psycopg.connect(_libpq(world.app_url)) as conn:
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (str(world.a.id),))
        with pytest.raises(errors.InsufficientPrivilege):  # RLS WITH CHECK
            conn.execute(
                "INSERT INTO audit_event (id, tenant_id, occurred_at, actor_type, action,"
                " resource_type, outcome, correlation_id, source) VALUES (gen_random_uuid(),"
                " %s, now(), 'system', 'audit.exported', 'audit_event', 'success', 'x', 'api')",
                (world.b.id,),
            )


def test_owner_cannot_delete_or_update_recent_events_even_with_the_purge_flag(
    world: World,
) -> None:
    with psycopg.connect(_libpq(world.migrator_url)) as conn:
        conn.execute("SELECT set_config('app.audit_retention_purge', 'on', false)")
        with pytest.raises(errors.ObjectNotInPrerequisiteState, match="retention period"):
            conn.execute("DELETE FROM audit_event WHERE tenant_id = %s", (world.a.id,))
        conn.rollback()
        conn.execute("SELECT set_config('app.audit_retention_purge', 'on', false)")
        with pytest.raises(errors.ObjectNotInPrerequisiteState, match="append-only"):
            conn.execute(
                "UPDATE audit_event SET outcome = 'failed' WHERE tenant_id = %s", (world.a.id,)
            )


# ---- retention purge ------------------------------------------------------------------------


def test_purge_removes_only_expired_events(world: World) -> None:
    old_id, recent_id = uuid.uuid4(), uuid.uuid4()
    insert = (
        "INSERT INTO audit_event (id, tenant_id, occurred_at, actor_type, action, resource_type,"
        " outcome, correlation_id, source) VALUES"
        " (%s, %s, now() - make_interval(days => %s), 'system', 'tenant.settings_updated',"
        " 'tenant_settings', 'success', 'purge-test', 'cli')"
    )
    slug = _sql(world.migrator_url, "SELECT slug FROM tenant WHERE id = %s", world.b.id)[0][0]
    with psycopg.connect(_libpq(world.migrator_url)) as conn:
        conn.execute(insert, (old_id, world.b.id, 2600))  # past the 2555-day default
        conn.execute(insert, (recent_id, world.b.id, 2500))
        conn.commit()
        assert admin.audit_purge(conn, slugs=[slug], apply=False) == {slug: 1}
        still = "SELECT count(*) FROM audit_event WHERE id = ANY(%s)"
        assert conn.execute(still, ([old_id, recent_id],)).fetchone() == (2,)
        assert admin.audit_purge(conn, slugs=[slug], apply=True) == {slug: 1}
        assert conn.execute(still, ([old_id],)).fetchone() == (0,)
        assert conn.execute(still, ([recent_id],)).fetchone() == (1,)
        purged = conn.execute(
            "SELECT change_summary FROM audit_event"
            " WHERE tenant_id = %s AND action = 'audit.purged'",
            (world.b.id,),
        ).fetchall()
        platform = conn.execute(
            "SELECT count(*) FROM platform_audit_event WHERE tenant_id = %s"
            " AND action = 'audit.purged'",
            (world.b.id,),
        ).fetchone()
    assert purged == [({"deleted": 1},)]
    assert platform == (1,)


# ---- workers, AI and integrations -----------------------------------------------------------


def test_job_actor_and_on_behalf_of_are_recorded(world: World) -> None:
    user_id = uuid.uuid4()
    agent_id = uuid.uuid4()
    job = jc.JobContext(
        tenant_id=world.a.id,
        actor_type="ai_agent",
        actor_id=agent_id,
        correlation_id=_cid(),
        purpose="test",
        on_behalf_of_user_id=user_id,
    )

    async def run() -> None:
        engine = create_engine(world.app_url)
        try:
            async with tenant_transaction(engine, world.a.id) as conn:
                await recorder.record_for_job(
                    conn,
                    job,
                    "ai.tool_executed",
                    "ai_tool_call",
                    None,
                    change_summary={"tool": "inventory.lookup", "api_key": "sk-live-123"},
                )
        finally:
            await engine.dispose()

    asyncio.run(run())
    row = _sql(
        world.migrator_url,
        "SELECT actor_type, actor_id, on_behalf_of_user_id, source, change_summary"
        " FROM audit_event WHERE correlation_id = %s",
        job.correlation_id,
    )
    assert row == [
        (
            "ai_agent",
            agent_id,
            user_id,
            "ai",
            {"tool": "inventory.lookup", "api_key": "[redacted]"},
        )
    ]
