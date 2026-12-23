"""Prompt 10 unit tests: action catalogue, redaction, export formatting and audited 404s."""

import re
import uuid
from pathlib import Path

import pytest
from scai.audit import catalog, recorder
from scai.audit.redaction import MAX_BYTES, REDACTED, safe_summary
from scai.audit.service import _cell
from scai.platform.security import authz
from scai.platform.security.principal import Principal, ResourceScope

SRC = Path(__file__).resolve().parents[1] / "src" / "scai"
ACTION_FORMAT = re.compile(r"^[a-z_]+(\.[a-z_]+)+$")  # same CHECK as the audit tables


def test_catalogue_codes_match_the_table_constraint() -> None:
    for code, action in catalog.ACTIONS.items():
        assert ACTION_FORMAT.fullmatch(code), code
        assert action.code == code
        assert action.since >= 9


def test_every_action_recorded_in_code_is_catalogued() -> None:
    literal = re.compile(r"""["']([a-z_]+(?:\.[a-z_]+)+)["']""")
    calls = re.compile(r"(record(?:_event|_for_job|_platform)?|_audit)\(")
    used: set[str] = set()
    for path in SRC.rglob("*.py"):
        text = path.read_text()
        if not calls.search(text):
            continue
        for match in literal.finditer(text):
            code = match.group(1)
            if code.split(".")[0] in {c.value for c in catalog.Category} | {
                "membership",
                "role",
                "requisition",
                "rfq",
                "po",
            }:
                used.add(code)
    missing = sorted(code for code in used if code not in catalog.ACTIONS)
    assert not missing, f"record these in scai.audit.catalog: {missing}"


def test_unknown_action_is_refused() -> None:
    with pytest.raises(catalog.UnknownAuditActionError):
        recorder._row(
            tenant_id=uuid.uuid4(),
            actor=recorder.SYSTEM,
            action="po.teleported",
            resource_type="purchase_order",
            resource_id=None,
            outcome="success",
            reason_code=None,
            correlation_id="c",
            source="api",
            ip_hash=None,
            change_summary=None,
        )


@pytest.mark.parametrize(
    "key",
    [
        "password",
        "new_password",
        "clientSecret",
        "access_token",
        "refreshToken",
        "api_key",
        "Authorization",
        "cookie",
        "credentials",
        "private_key",
        "otp",
        "user_pin",
        "pass",
    ],
)
def test_secret_keys_are_redacted(key: str) -> None:
    assert safe_summary({key: "hunter2", "name": "ok"}) == {key: REDACTED, "name": "ok"}


@pytest.mark.parametrize("key", ["passed_qty", "footprint", "spinning", "shipping", "compass"])
def test_ordinary_keys_are_kept(key: str) -> None:
    assert safe_summary({key: 1}) == {key: 1}


def test_secret_looking_values_and_nesting() -> None:
    jwt = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ4In0.c2ln"
    pem = "-----BEGIN RSA " + "PRIVATE KEY-----\nabc"  # split so secret scanners stay quiet
    summary = safe_summary(
        {"note": jwt, "key_material": pem, "nested": {"deeper": {"token": "x", "ok": 1}}}
    )
    assert summary == {
        "note": REDACTED,
        "key_material": REDACTED,
        "nested": {"deeper": {"token": REDACTED, "ok": 1}},
    }


def test_size_limits() -> None:
    assert safe_summary(None) is None
    assert safe_summary({}) is None
    long = safe_summary({"text": "x" * 1000})
    assert long is not None
    assert len(long["text"]) <= 257
    many = safe_summary({f"field_{i}": i for i in range(80)})
    assert many is not None
    assert many["_truncated"] is True
    big = safe_summary({f"f{i}": "y" * 250 for i in range(40)})
    assert big is not None
    assert big["_truncated"] is True
    assert len(str(big)) < MAX_BYTES
    deep = safe_summary({"a": {"b": {"c": {"d": {"e": 1}}}}})
    assert deep == {"a": {"b": {"c": {"d": "[nested]"}}}}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("=HYPERLINK(1)", "'=HYPERLINK(1)"),
        ("+1", "'+1"),
        ("-2", "'-2"),
        ("@SUM", "'@SUM"),
        ("plain", "plain"),
        (None, ""),
        ({"b": 1, "a": "=x"}, '{"a": "=x", "b": 1}'),
    ],
)
def test_csv_cells_cannot_become_formulas(value: object, expected: str) -> None:
    assert _cell(value) == expected


def test_out_of_scope_records_raise_an_auditable_404() -> None:
    principal = Principal(
        tenant_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="internal",
        roles=frozenset(),
        grants={},
    )
    record = uuid.uuid4()
    target = authz.Target("site", record, ResourceScope(site_id=record))
    with pytest.raises(authz.NotVisibleError) as caught:
        authz.authorize_read(principal, authz.Permission.ORG_READ, target)
    assert caught.value.status == 404
    assert (caught.value.resource_type, caught.value.resource_id) == ("site", record)
