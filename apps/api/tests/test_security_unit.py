"""Unit tests for token validation, RBAC/ABAC decisions and the signed job context."""

import asyncio
import importlib
import time
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from scai.config import ApiSettings
from scai.main import create_app
from scai.platform.security.authz import (
    ForbiddenError,
    Target,
    authorize_action,
    authorize_read,
    require_own_supplier,
)
from scai.platform.security.permissions import Permission
from scai.platform.security.principal import (
    TENANT_SCOPE,
    Principal,
    ResourceScope,
    Scope,
    ScopeType,
)
from scai.platform.security.tokens import TokenError, TokenVerifier
from scai.shared import job_context as jc
from scai.shared.errors import ApiError

from .conftest import TEST_ISSUER, TokenFactory

LE_A, LE_B = uuid.uuid4(), uuid.uuid4()
SITE_A1, SITE_B1 = uuid.uuid4(), uuid.uuid4()
P = Permission


def _verifier(tokens: TokenFactory) -> TokenVerifier:
    return TokenVerifier(
        issuer=TEST_ISSUER,
        audiences=("scai-api", "scai-portal"),
        keys=tokens.keys(),
        leeway_seconds=5,
    )


def _verify(tokens: TokenFactory, token: str, audience: str = "scai-api"):  # type: ignore[no-untyped-def]
    return asyncio.run(_verifier(tokens).verify(token, audience=audience))


# ---- tokens ---------------------------------------------------------------------------------


def test_valid_token(tokens: TokenFactory) -> None:
    verified = _verify(tokens, tokens.mint("user-1", "acme", amr=["pwd", "otp"]))
    assert (verified.subject, verified.org_id, verified.amr) == ("user-1", "acme", ("pwd", "otp"))


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"audience": "scai-web"}, "audience"),
        ({"issuer": "https://evil.example"}, "issuer"),
        ({"issued_at": time.time() - 4000, "lifetime": 3500}, "expired"),
        ({"kid": "unknown"}, "unknown signing key"),
    ],
)
def test_rejected_tokens(tokens: TokenFactory, kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(TokenError, match=message):
        _verify(tokens, tokens.mint("user-1", "acme", **kwargs))  # type: ignore[arg-type]


def test_token_signed_by_another_key_is_rejected(tokens: TokenFactory) -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(TokenError, match="InvalidSignatureError"):
        _verify(tokens, tokens.mint("user-1", "acme", key=other))


def test_unsigned_token_is_rejected(tokens: TokenFactory) -> None:
    token = jwt.encode(
        {"iss": TEST_ISSUER, "sub": "x", "aud": "scai-api"},
        key=None,
        algorithm="none",
        headers={"kid": tokens.kid},
    )
    with pytest.raises(TokenError):
        _verify(tokens, token)


def test_portal_token_is_not_an_api_token(tokens: TokenFactory) -> None:
    with pytest.raises(TokenError, match="audience"):
        _verify(tokens, tokens.mint("supplier-1", "acme", audience="scai-portal"))


def test_symmetric_algorithms_are_refused(tokens: TokenFactory) -> None:
    with pytest.raises(ValueError, match="asymmetric"):
        TokenVerifier(
            issuer=TEST_ISSUER, audiences=("scai-api",), keys=tokens.keys(), algorithms=("HS256",)
        )


# ---- RBAC + ABAC ----------------------------------------------------------------------------


def _principal(
    *grants: tuple[Permission, Scope], kind: str = "internal", supplier_id: uuid.UUID | None = None
) -> Principal:
    mapping: dict[Permission, frozenset[Scope]] = {}
    for perm, scope in grants:
        mapping[perm] = mapping.get(perm, frozenset()) | {scope}
    return Principal(
        tenant_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind=kind,
        grants=mapping,
        supplier_id=supplier_id,
    )  # type: ignore[arg-type]


def test_scope_coverage() -> None:
    site = ResourceScope(legal_entity_id=LE_A, site_id=SITE_A1)
    assert site.covered_by(TENANT_SCOPE)
    assert site.covered_by(Scope(ScopeType.LEGAL_ENTITY, LE_A))
    assert site.covered_by(Scope(ScopeType.SITE, SITE_A1))
    assert not site.covered_by(Scope(ScopeType.LEGAL_ENTITY, LE_B))
    assert not site.covered_by(Scope(ScopeType.SITE, SITE_B1))
    assert not ResourceScope().covered_by(Scope(ScopeType.LEGAL_ENTITY, LE_A))


def test_scope_needs_id_except_tenant() -> None:
    with pytest.raises(ValueError, match="tenant scope has no id"):
        Scope(ScopeType.SITE)
    with pytest.raises(ValueError, match="tenant scope has no id"):
        Scope(ScopeType.TENANT, uuid.uuid4())


def test_scope_filter() -> None:
    p = _principal(
        (P.ORG_READ, Scope(ScopeType.LEGAL_ENTITY, LE_A)),
        (P.ORG_READ, Scope(ScopeType.SITE, SITE_B1)),
    )
    f = p.scope_filter(P.ORG_READ)
    assert not f.tenant_wide
    assert (f.legal_entity_ids, f.site_ids) == (frozenset({LE_A}), frozenset({SITE_B1}))
    assert p.scope_filter(P.ORG_MANAGE).is_empty
    assert _principal((P.ORG_READ, TENANT_SCOPE)).scope_filter(P.ORG_READ).tenant_wide


def test_out_of_scope_read_is_not_found() -> None:
    p = _principal((P.ORG_READ, Scope(ScopeType.LEGAL_ENTITY, LE_A)))
    target = Target("legal_entity", LE_B, ResourceScope(legal_entity_id=LE_B))
    with pytest.raises(ApiError) as exc:
        authorize_read(p, P.ORG_READ, target)
    assert exc.value.status == 404


def test_visible_but_not_allowed_is_forbidden() -> None:
    p = _principal((P.ORG_READ, TENANT_SCOPE), (P.ORG_MANAGE, Scope(ScopeType.LEGAL_ENTITY, LE_A)))
    authorize_action(
        p,
        P.ORG_READ,
        P.ORG_MANAGE,
        Target("legal_entity", LE_A, ResourceScope(legal_entity_id=LE_A)),
    )
    with pytest.raises(ForbiddenError):
        authorize_action(
            p,
            P.ORG_READ,
            P.ORG_MANAGE,
            Target("legal_entity", LE_B, ResourceScope(legal_entity_id=LE_B)),
        )


def test_supplier_users_only_see_their_own_supplier() -> None:
    own, other = uuid.uuid4(), uuid.uuid4()
    supplier = _principal(kind="supplier", supplier_id=own)
    require_own_supplier(supplier, own)
    for record in (other, None):
        with pytest.raises(ApiError) as exc:
            require_own_supplier(supplier, record)
        assert exc.value.status == 404
    with pytest.raises(ApiError):
        require_own_supplier(_principal(), own)  # internal users never pass the portal guard


def test_permission_codes_match_migration() -> None:
    seeded: set[str] = set()
    for name in (
        "0003_m03_identity_and_authz",
        "0006_m07_catalog",
        "0007_m08_suppliers",
        "0008_m09_warehouses",
    ):
        migration = importlib.import_module(f"scai.migrations.versions.{name}")
        seeded |= {code for code, _, _ in migration.PERMISSIONS}
    assert seeded == {p.value for p in Permission}


# ---- signed job context ---------------------------------------------------------------------

KEYS = jc.JobContextKeys(current=b"k" * 32)
CTX = jc.JobContext(
    tenant_id=uuid.uuid4(),
    actor_type="user",
    actor_id=uuid.uuid4(),
    correlation_id="cid-1",
    purpose="rfq.close_due",
)


def test_job_context_round_trip() -> None:
    assert jc.open_envelope(jc.seal(CTX, KEYS), KEYS, expected_purpose="rfq.close_due") == CTX


def test_job_context_tampering_is_rejected() -> None:
    version, _body, sig = jc.seal(CTX, KEYS).split(".")
    forged = jc.seal(
        jc.JobContext(**{**CTX.__dict__, "tenant_id": uuid.uuid4()}),
        jc.JobContextKeys(current=b"x" * 32),
    )
    for envelope in (f"{version}.{forged.split('.')[1]}.{sig}", forged, "garbage", ""):
        with pytest.raises(jc.JobContextError):
            jc.open_envelope(envelope, KEYS, expected_purpose="rfq.close_due")


def test_job_context_expiry_and_purpose() -> None:
    old = jc.seal(CTX, KEYS, now=datetime.now(UTC) - timedelta(days=8))
    with pytest.raises(jc.JobContextError, match="expired"):
        jc.open_envelope(old, KEYS, expected_purpose="rfq.close_due")
    with pytest.raises(jc.JobContextError, match="purpose"):
        jc.open_envelope(jc.seal(CTX, KEYS), KEYS, expected_purpose="sync.run")


def test_job_context_key_rotation() -> None:
    rotated = jc.JobContextKeys(current=b"n" * 32, previous=KEYS.current)
    assert jc.open_envelope(jc.seal(CTX, KEYS), rotated, expected_purpose="rfq.close_due") == CTX
    with pytest.raises(ValueError, match="32 bytes"):
        jc.JobContextKeys(current=b"short")


# ---- HTTP layer without a database ----------------------------------------------------------


def test_protected_endpoints_need_a_token(client: TestClient) -> None:
    for path in ("/api/v1/me", "/api/v1/legal-entities", "/api/v1/users", "/api/v1/roles"):
        response = client.get(path)
        assert response.status_code == 401, path
        assert response.json()["code"] == "UNAUTHENTICATED"


def test_valid_token_without_database_is_unavailable(tokens: TokenFactory) -> None:
    app = create_app(
        ApiSettings(log_format="text", auth_issuer=TEST_ISSUER), token_keys=tokens.keys()
    )
    response = TestClient(app).get(
        "/api/v1/me", headers={"Authorization": f"Bearer {tokens.mint('u', 'acme')}"}
    )
    assert response.status_code == 503


def test_every_api_route_declares_permission_and_auth() -> None:
    schema = create_app(ApiSettings(log_format="text")).openapi()
    for path, ops in schema["paths"].items():
        if not path.startswith("/api/v1"):
            continue
        for method, op in ops.items():
            assert {"x-permission", "x-access", "x-scope"} <= op.keys(), f"{method} {path}"
            assert op.get("security"), f"{method} {path} has no security requirement"
