"""Shared helpers for the integration tests: synthetic tenants, tokens and raw SQL access."""

import os
import uuid
from dataclasses import dataclass, field
from typing import Any

import psycopg
import pytest
from scai import admin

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


def auth(tokens: TokenFactory, t: Tenant, member: str, **kw: Any) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens.mint(t.members[member][0], t.org, **kw)}"}


def _sql(url: str, query: str, *params: Any) -> list[tuple[Any, ...]]:
    with psycopg.connect(_libpq(url)) as conn:
        cur = conn.execute(query, params)  # type: ignore[arg-type]
        return cur.fetchall() if cur.description is not None else []
