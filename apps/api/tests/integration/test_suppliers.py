"""Suppliers (Prompt 12): records, identifier fields, duplicate detection, onboarding lifecycle,
contacts/addresses/categories, product cross-references, permissions, tenant isolation and the
supplier portal boundary."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from scai import admin

from .support import TEST_ISSUER, World, _env, _libpq, _provision, _sql, auth

pytestmark = pytest.mark.integration
TokenFactory = Any
SCHEMAS = Path(__file__).parents[2] / "src/scai/suppliers/events/schemas"


@pytest.fixture(scope="module")
def world(tokens: TokenFactory) -> World:
    app_url = _env("SCAI_DATABASE_URL")
    migrator_url = _env("SCAI_MIGRATION_DATABASE_URL")
    with psycopg.connect(_libpq(migrator_url)) as conn:
        a = _provision(
            conn,
            "sup-a",
            {
                "buyer": (("buyer", "tenant", None),),
                "buyer2": (("buyer", "tenant", None),),
                "le_buyer": (("buyer", "legal_entity", "LE1"),),
                "approver": (("approver", "tenant", None),),
                "buyer_approver": (("buyer", "tenant", None), ("approver", "tenant", None)),
                "admin": (("tenant_admin", "tenant", None),),
                "auditor": (("auditor", "tenant", None),),
                "cm": (("catalog_manager", "tenant", None),),
            },
        )
        b = _provision(
            conn,
            "sup-b",
            {"buyer": (("buyer", "tenant", None),), "cm": (("catalog_manager", "tenant", None),)},
        )
    return World(a, b, app_url, migrator_url)


class Client:
    def __init__(self, api: TestClient, headers: dict[str, str], prefix: str = "/api/v1") -> None:
        self.api, self.h, self.prefix = api, headers, prefix

    def _h(self, version: int | None, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = self.h | (extra or {})
        return h | ({"If-Match": f'"v{version}"'} if version is not None else {})

    def get(self, path: str, **params: Any) -> Any:
        return self.api.get(self.prefix + path, params=params, headers=self.h)

    def post(self, path: str, body: Any = None, version: int | None = None, **extra: str) -> Any:
        return self.api.post(self.prefix + path, json=body, headers=self._h(version, extra))

    def patch(self, path: str, body: Any, version: int | None = None) -> Any:
        return self.api.patch(self.prefix + path, json=body, headers=self._h(version))

    def put(self, path: str, body: Any, version: int | None = None) -> Any:
        return self.api.put(self.prefix + path, json=body, headers=self._h(version))

    def delete(self, path: str, version: int | None = None) -> Any:
        return self.api.delete(self.prefix + path, headers=self._h(version))

    def supplier(self, code: str | None = None, **extra: Any) -> Any:
        code = code or f"S-{_u()}"
        body = {"code": code, "legal_name": f"{code} Trading {_u()}", "default_currency": "USD"}
        r = self.post("/suppliers", body | extra)
        assert r.status_code == 201, r.text
        return r.json()


def _u() -> str:
    return uuid.uuid4().hex[:8].upper()


def _codes(r: Any) -> list[tuple[str, str]]:
    return [(e["field"], e["code"]) for e in r.json().get("errors") or []]


@pytest.fixture(scope="module")
def buyer(api: TestClient, tokens: TokenFactory, world: World) -> Client:
    return Client(api, auth(tokens, world.a, "buyer"))


@pytest.fixture(scope="module")
def approver(api: TestClient, tokens: TokenFactory, world: World) -> Client:
    return Client(api, auth(tokens, world.a, "approver"))


@pytest.fixture(scope="module")
def admin_client(api: TestClient, tokens: TokenFactory, world: World) -> Client:
    return Client(api, auth(tokens, world.a, "admin"))


@pytest.fixture(scope="module")
def id_fields(admin_client: Client) -> None:
    """Identifier fields for tenant A: a VAT number for GB/DE (duplicate-checked, required) and
    a free registration number for every country."""
    current = admin_client.get("/supplier-identifier-fields")
    version = int(current.headers["ETag"].strip('"v'))
    r = admin_client.put(
        "/supplier-identifier-fields",
        {
            "fields": [
                {
                    "key": "vat",
                    "label": "VAT number",
                    "required": True,
                    "pattern": "[A-Z]{2}[0-9 ]{5,14}",
                    "countries": ["GB", "DE"],
                    "duplicate_check": True,
                },
                {"key": "reg_no", "label": "Registration number"},
            ]
        },
        version,
    )
    assert r.status_code == 200, r.text


@pytest.fixture(scope="module")
def catalog(api: TestClient, tokens: TokenFactory, world: World) -> dict[str, Any]:
    """A category, units and two products in tenant A (via the catalog API)."""
    cm = Client(api, auth(tokens, world.a, "cm"))
    ea = cm.post("/uoms", {"code": f"EA{_u()}", "name": "Each", "decimal_places": 0}).json()
    cs = cm.post("/uoms", {"code": f"CS{_u()}", "name": "Case", "decimal_places": 0}).json()
    root = cm.post("/categories", {"code": f"R{_u()}", "name": "Root"}).json()
    child = cm.post(
        "/categories", {"code": f"C{_u()}", "name": "Child", "parent_id": root["id"]}
    ).json()
    products = []
    for n in range(2):
        p = cm.post(
            "/products",
            {
                "sku": f"P{n}-{_u()}",
                "name": f"Product {n}",
                "category_id": child["id"],
                "base_uom_id": ea["id"],
            },
        ).json()
        p = cm.post(
            f"/products/{p['id']}/uoms",
            {"uom_id": cs["id"], "factor_to_base": "12", "purpose": ["purchase"]},
            p["version"],
        ).json()
        products.append(p)
    sales_only = cm.post("/uoms", {"code": f"SO{_u()}", "name": "Sales", "decimal_places": 0})
    p0 = cm.post(
        f"/products/{products[0]['id']}/uoms",
        {"uom_id": sales_only.json()["id"], "factor_to_base": "6", "purpose": ["sales"]},
        products[0]["version"],
    ).json()
    products[0] = p0
    return {
        "ea": ea,
        "cs": cs,
        "sales_only": sales_only.json(),
        "root": root,
        "child": child,
        "products": products,
    }


# ---------------------------------------------------------------- records and identifiers


def test_create_returns_a_draft_and_codes_are_unique_ignoring_case(buyer: Client) -> None:
    code = f"Acme-{_u()}"
    s = buyer.supplier(code, trading_name="Acme", payment_terms_net_days=30)
    assert s["status"] == "draft"
    assert s["version"] == 1
    assert s["payment_terms_net_days"] == 30
    r = buyer.post(
        "/suppliers", {"code": code.lower(), "legal_name": "Other Co", "default_currency": "USD"}
    )
    assert r.status_code == 409
    assert _codes(r) == [("code", "DUPLICATE_CODE")]


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"code": "bad code"}, "code"),
        ({"default_currency": "usd"}, "default_currency"),
        ({"country": "gbr"}, "country"),
        ({"payment_terms_net_days": -1}, "payment_terms_net_days"),
        ({"tenant_id": str(uuid.uuid4())}, "tenant_id"),
    ],
)
def test_invalid_supplier_input_is_rejected(
    buyer: Client, body: dict[str, Any], field: str
) -> None:
    base = {"code": f"V-{_u()}", "legal_name": "Valid", "default_currency": "USD"}
    r = buyer.post("/suppliers", base | body)
    assert r.status_code == 400
    assert any(e["field"].endswith(field) for e in r.json()["errors"]), r.json()


def test_identifier_fields_are_validated(buyer: Client, id_fields: None) -> None:
    del id_fields
    base = {"code": f"I-{_u()}", "legal_name": f"Ident {_u()}", "default_currency": "GBP"}
    cases = [
        ({"country": "GB", "identifiers": {"vat": "not-a-vat"}}, "identifiers.vat"),
        ({"country": "US", "identifiers": {"vat": "GB123456789"}}, "identifiers.vat"),
        ({"identifiers": {"unknown": "x"}}, "identifiers.unknown"),
    ]
    for extra, field in cases:
        r = buyer.post("/suppliers", base | extra)
        assert r.status_code == 400, r.text
        assert [e["field"] for e in r.json()["errors"]] == [field]
    # A draft may be saved without the required VAT number; submit then requires it.
    s = buyer.supplier(country="GB")
    r = buyer.post(f"/suppliers/{s['id']}:submit", version=s["version"])
    assert r.status_code == 400
    assert _codes(r) == [("identifiers.vat", "VALIDATION_ERROR")]
    s = buyer.patch(
        f"/suppliers/{s['id']}", {"identifiers": {"vat": f"GB{_digits()}"}}, s["version"]
    ).json()
    assert buyer.post(f"/suppliers/{s['id']}:submit", version=s["version"]).status_code == 200


def _digits() -> str:
    return str(uuid.uuid4().int)[:9]


def test_identifier_fields_need_tenant_configure(
    buyer: Client, admin_client: Client, id_fields: None
) -> None:
    del id_fields
    current = buyer.get("/supplier-identifier-fields")
    assert current.status_code == 200
    assert [f["key"] for f in current.json()["fields"]] == ["vat", "reg_no"]
    version = int(current.headers["ETag"].strip('"v'))
    assert buyer.put("/supplier-identifier-fields", {"fields": []}, version).status_code == 403
    bad = [
        [{"key": "x", "label": "X"}, {"key": "x", "label": "Y"}],
        [{"key": "x", "label": "X", "pattern": "([a-z"}],
        [{"key": "Bad Key", "label": "X"}],
    ]
    for fields in bad:
        r = admin_client.put("/supplier-identifier-fields", {"fields": fields}, version)
        assert r.status_code == 400, fields
    assert admin_client.put("/supplier-identifier-fields", {"fields": []}).status_code == 428


# ---------------------------------------------------------------- duplicate detection


def test_same_normalised_identifier_is_a_possible_duplicate(buyer: Client, id_fields: None) -> None:
    del id_fields
    vat = _digits()
    first = buyer.supplier(country="GB", identifiers={"vat": f"GB{vat}"})
    body = {
        "code": f"D-{_u()}",
        "legal_name": f"Completely Different {_u()}",
        "default_currency": "GBP",
        "country": "GB",
        "identifiers": {"vat": f"GB {vat[:3]} {vat[3:]}"},  # same number, other spacing
    }
    r = buyer.post("/suppliers", body)
    assert r.status_code == 409
    assert r.json()["code"] == "POSSIBLE_DUPLICATE"
    assert _codes(r) == [("identifiers.vat", "POSSIBLE_DUPLICATE")]
    assert first["code"] in r.json()["errors"][0]["message"]

    check = buyer.post(
        "/suppliers:check-duplicates",
        {"legal_name": body["legal_name"], "country": "GB", "identifiers": body["identifiers"]},
    )
    assert check.status_code == 200
    assert [(c["code"], c["reasons"]) for c in check.json()] == [
        (first["code"], ["identifier:vat"])
    ]

    # Confirming needs a reason, which is kept and audited.
    no_reason = buyer.post("/suppliers", body | {"acknowledge_duplicates": True})
    assert no_reason.status_code == 400
    assert _codes(no_reason) == [("duplicate_reason", "VALIDATION_ERROR")]
    created = buyer.post(
        "/suppliers",
        body | {"acknowledge_duplicates": True, "duplicate_reason": "separate legal entity"},
    )
    assert created.status_code == 201, created.text
    assert created.json()["duplicate_override_reason"] == "separate legal entity"


def test_similar_legal_name_is_a_possible_duplicate(buyer: Client, world: World) -> None:
    name = f"Northwind Bearings {_u()}"
    first = buyer.supplier(legal_name=f"{name} Ltd")
    r = buyer.post(
        "/suppliers",
        {"code": f"N-{_u()}", "legal_name": f"{name} Limited", "default_currency": "USD"},
    )
    assert r.status_code == 409
    assert ("legal_name", "POSSIBLE_DUPLICATE") in _codes(r)
    unrelated = buyer.post(
        "/suppliers",
        {"code": f"Z-{_u()}", "legal_name": f"Zephyr Fasteners {_u()}", "default_currency": "USD"},
    )
    assert unrelated.status_code == 201
    audit = _sql(
        world.migrator_url,
        "SELECT change_summary FROM audit_event WHERE resource_id = %s",
        first["id"],
    )
    assert audit[0][0]["code"] == first["code"]


# ---------------------------------------------------------------- lifecycle


def test_onboarding_happy_path_and_rejection(buyer: Client, approver: Client) -> None:
    s = buyer.supplier()
    s = buyer.post(f"/suppliers/{s['id']}:submit", version=s["version"]).json()
    assert s["status"] == "pending_approval"
    assert s["submitted_by"] is not None
    # waiting for approval: no edits
    r = buyer.patch(f"/suppliers/{s['id']}", {"notes": "x"}, s["version"])
    assert r.status_code == 409
    # reject needs a reason, goes back to draft on revise
    r = approver.post(f"/suppliers/{s['id']}:reject", {}, s["version"])
    assert r.status_code == 400
    assert _codes(r) == [("reason", "VALIDATION_ERROR")]
    s = approver.post(
        f"/suppliers/{s['id']}:reject", {"reason": "missing bank letter"}, s["version"]
    ).json()
    assert (s["status"], s["status_reason"]) == ("rejected", "missing bank letter")
    s = buyer.post(f"/suppliers/{s['id']}:revise", version=s["version"]).json()
    assert s["status"] == "draft"
    s = buyer.post(f"/suppliers/{s['id']}:submit", version=s["version"]).json()
    s = approver.post(f"/suppliers/{s['id']}:approve", version=s["version"]).json()
    assert s["status"] == "approved"
    assert s["decided_by"] is not None
    # suspend (reason) → reinstate → archive (final)
    r = buyer.post(f"/suppliers/{s['id']}:suspend", {}, s["version"])
    assert r.status_code == 400
    s = buyer.post(f"/suppliers/{s['id']}:suspend", {"reason": "quality hold"}, s["version"]).json()
    assert s["status"] == "suspended"
    assert buyer.post(f"/suppliers/{s['id']}:reinstate", version=s["version"]).status_code == 403
    s = approver.post(f"/suppliers/{s['id']}:reinstate", version=s["version"]).json()
    assert (s["status"], s["status_reason"]) == ("approved", None)
    s = buyer.post(f"/suppliers/{s['id']}:archive", version=s["version"]).json()
    assert s["status"] == "archived"
    assert buyer.patch(f"/suppliers/{s['id']}", {"notes": "x"}, s["version"]).status_code == 409
    r = buyer.post(f"/suppliers/{s['id']}:submit", version=s["version"])
    assert r.status_code == 409
    assert r.json()["code"] == "INVALID_STATE_TRANSITION"


def test_nobody_approves_their_own_submission(
    api: TestClient, tokens: TokenFactory, world: World, approver: Client
) -> None:
    both = Client(api, auth(tokens, world.a, "buyer_approver"))
    s = both.supplier()
    s = both.post(f"/suppliers/{s['id']}:submit", version=s["version"]).json()
    for action in ("approve", "reject"):
        r = both.post(f"/suppliers/{s['id']}:{action}", {"reason": "self"}, s["version"])
        assert r.status_code == 403
        assert r.json()["code"] == "SELF_APPROVAL_FORBIDDEN"
    assert approver.post(f"/suppliers/{s['id']}:approve", version=s["version"]).status_code == 200


def test_buyer_cannot_approve(
    buyer: Client, api: TestClient, tokens: TokenFactory, world: World
) -> None:
    other = Client(api, auth(tokens, world.a, "buyer2"))
    s = other.supplier()
    s = other.post(f"/suppliers/{s['id']}:submit", version=s["version"]).json()
    r = buyer.post(f"/suppliers/{s['id']}:approve", version=s["version"])
    assert r.status_code == 403
    assert r.json()["code"] == "FORBIDDEN"


def test_versions_are_required_and_checked(buyer: Client) -> None:
    s = buyer.supplier()
    assert buyer.patch(f"/suppliers/{s['id']}", {"notes": "a"}).status_code == 428
    s2 = buyer.patch(f"/suppliers/{s['id']}", {"notes": "a"}, s["version"]).json()
    assert s2["version"] == 2
    r = buyer.patch(f"/suppliers/{s['id']}", {"notes": "b"}, s["version"])
    assert r.status_code == 412
    assert r.json()["code"] == "VERSION_CONFLICT"
    assert buyer.patch(f"/suppliers/{s['id']}", {"legal_name": None}, 2).status_code == 400


def test_concurrent_contact_additions_one_wins(buyer: Client) -> None:
    s = buyer.supplier()

    def add(n: int) -> int:
        r = buyer.post(f"/suppliers/{s['id']}/contacts", {"name": f"C{n}"}, s["version"])
        return int(r.status_code)

    with ThreadPoolExecutor(4) as pool:
        codes = sorted(pool.map(add, range(4)))
    assert codes == [200, 412, 412, 412]


# ---------------------------------------------------------------- contacts, addresses, categories


def test_contacts_and_addresses(buyer: Client) -> None:
    s = buyer.supplier()
    s = buyer.post(
        f"/suppliers/{s['id']}/contacts",
        {"name": "Ann", "email": "ann@example.test", "is_primary": True},
        s["version"],
    ).json()
    s = buyer.post(
        f"/suppliers/{s['id']}/contacts", {"name": "Bob", "is_primary": True}, s["version"]
    ).json()
    primaries = [c["name"] for c in s["contacts"] if c["is_primary"]]
    assert primaries == ["Bob"]  # one primary at a time
    bad = buyer.post(f"/suppliers/{s['id']}/contacts", {"name": "X", "email": "nope"}, s["version"])
    assert bad.status_code == 400
    ann = next(c for c in s["contacts"] if c["name"] == "Ann")
    s = buyer.patch(
        f"/suppliers/{s['id']}/contacts/{ann['id']}", {"status": "inactive"}, s["version"]
    ).json()
    s = buyer.delete(f"/suppliers/{s['id']}/contacts/{ann['id']}", s["version"]).json()
    assert [c["name"] for c in s["contacts"]] == ["Bob"]

    addr = {
        "type": "remit",
        "line1": "1 Road",
        "city": "Leeds",
        "country": "GB",
        "is_default": True,
    }
    s = buyer.post(f"/suppliers/{s['id']}/addresses", addr, s["version"]).json()
    s = buyer.post(
        f"/suppliers/{s['id']}/addresses", addr | {"line1": "2 Road"}, s["version"]
    ).json()
    s = buyer.post(
        f"/suppliers/{s['id']}/addresses", addr | {"type": "order", "line1": "3 Road"}, s["version"]
    ).json()
    defaults = sorted((a["type"], a["line1"]) for a in s["addresses"] if a["is_default"])
    assert defaults == [("order", "3 Road"), ("remit", "2 Road")]  # one default per type
    first = next(a for a in s["addresses"] if a["line1"] == "1 Road")
    r = buyer.patch(f"/suppliers/{s['id']}/addresses/{first['id']}", {"city": None}, s["version"])
    assert r.status_code == 400
    r = buyer.delete(f"/suppliers/{s['id']}/addresses/{uuid.uuid4()}", s["version"])
    assert r.status_code == 404


def test_approved_categories(buyer: Client, catalog: dict[str, Any], world: World) -> None:
    s = buyer.supplier()
    root = catalog["root"]
    s = buyer.post(
        f"/suppliers/{s['id']}/categories", {"category_id": root["id"]}, s["version"]
    ).json()
    assert [c["code"] for c in s["categories"]] == [root["code"]]
    again = buyer.post(
        f"/suppliers/{s['id']}/categories", {"category_id": root["id"]}, s["version"]
    )
    assert again.status_code == 409
    missing = buyer.post(
        f"/suppliers/{s['id']}/categories", {"category_id": str(uuid.uuid4())}, s["version"]
    )
    assert missing.status_code == 400
    listed = buyer.get("/suppliers", category_id=root["id"]).json()["data"]
    assert [x["id"] for x in listed] == [s["id"]]
    s = buyer.delete(f"/suppliers/{s['id']}/categories/{root['id']}", s["version"]).json()
    assert s["categories"] == []
    del world


# ---------------------------------------------------------------- product cross-references


def test_cross_references(buyer: Client, catalog: dict[str, Any]) -> None:
    s1, s2 = buyer.supplier(), buyer.supplier()
    p0, p1 = catalog["products"]
    body = {
        "product_id": p0["id"],
        "supplier_sku": "abc-1",
        "purchase_uom_id": catalog["cs"]["id"],
        "pack_size": "1",
        "moq": "10",
        "lead_time_days": 14,
        "is_preferred": True,
    }
    r = buyer.post(f"/suppliers/{s1['id']}/products", body)
    assert r.status_code == 201, r.text
    x1 = r.json()
    assert (x1["product"]["code"], x1["purchase_uom"]["code"], x1["moq"]) == (
        p0["sku"],
        catalog["cs"]["code"],
        "10",
    )
    # supplier SKU unique per supplier ignoring case; fine for another supplier
    dup = buyer.post(
        f"/suppliers/{s1['id']}/products", body | {"product_id": p1["id"], "supplier_sku": "ABC-1"}
    )
    assert dup.status_code == 409
    assert _codes(dup) == [("supplier_sku", "DUPLICATE_CODE")]
    # the purchase unit must be one of the product's purchase units
    for unit in (catalog["sales_only"]["id"], str(uuid.uuid4())):
        r = buyer.post(f"/suppliers/{s2['id']}/products", body | {"purchase_uom_id": unit})
        assert r.status_code == 422
        assert r.json()["code"] == "UOM_NOT_ALLOWED"
    # floats are refused
    r = buyer.post(f"/suppliers/{s2['id']}/products", body | {"pack_size": 1.5})
    assert r.status_code == 400
    # one preferred supplier per product: the new one takes over
    x2 = buyer.post(f"/suppliers/{s2['id']}/products", body).json()
    listing = buyer.get(f"/products/{p0['id']}/suppliers").json()
    assert [(x["supplier"]["id"], x["is_preferred"]) for x in listing] == [
        (s2["id"], True),
        (s1["id"], False),
    ]
    # product list filter by supplier
    page = buyer.get("/products", supplier_id=s1["id"]).json()["data"]
    assert [p["id"] for p in page] == [p0["id"]]
    # update with its own version; last_quoted_* is read-only
    r = buyer.patch(
        f"/suppliers/{s2['id']}/products/{x2['id']}", {"last_quoted_unit_price": "1"}, x2["version"]
    )
    assert r.status_code == 400
    upd = buyer.patch(
        f"/suppliers/{s2['id']}/products/{x2['id']}", {"status": "inactive"}, x2["version"]
    )
    assert upd.status_code == 200
    assert upd.json()["status"] == "inactive"
    wrong_supplier = buyer.patch(
        f"/suppliers/{s1['id']}/products/{x2['id']}", {"status": "active"}, 2
    )
    assert wrong_supplier.status_code == 404


# ---------------------------------------------------------------- authorization and isolation


def test_read_only_and_scoped_roles(
    api: TestClient, tokens: TokenFactory, world: World, buyer: Client
) -> None:
    s = buyer.supplier()
    body = {"code": f"R-{_u()}", "legal_name": "R", "default_currency": "USD"}
    for member in ("auditor", "cm", "approver", "le_buyer"):
        c = Client(api, auth(tokens, world.a, member))
        assert c.get(f"/suppliers/{s['id']}").status_code == 200, member
        assert c.post("/suppliers", body).status_code == 403, member
        assert c.patch(f"/suppliers/{s['id']}", {"notes": "x"}, s["version"]).status_code == 403


def test_tenant_isolation(
    api: TestClient, tokens: TokenFactory, world: World, buyer: Client, catalog: dict[str, Any]
) -> None:
    s = buyer.supplier()
    other = Client(api, auth(tokens, world.b, "buyer"))
    assert other.get(f"/suppliers/{s['id']}").status_code == 404
    assert other.patch(f"/suppliers/{s['id']}", {"notes": "x"}, 1).status_code == 404
    assert other.post(f"/suppliers/{s['id']}/contacts", {"name": "x"}, 1).status_code == 404
    assert other.get(f"/suppliers/{s['id']}/products").status_code == 404
    assert s["id"] not in [x["id"] for x in other.get("/suppliers").json()["data"]]
    # B cannot point its cross-reference at A's product
    own = other.supplier()
    r = other.post(
        f"/suppliers/{own['id']}/products",
        {
            "product_id": catalog["products"][0]["id"],
            "supplier_sku": "X1",
            "purchase_uom_id": catalog["cs"]["id"],
        },
    )
    assert r.status_code == 400
    # the same code may exist in another tenant
    assert other.supplier(s["code"])["code"] == s["code"]


def test_supplier_tables_have_row_level_security(world: World) -> None:
    tables = [
        "supplier",
        "supplier_contact",
        "supplier_address",
        "supplier_category",
        "supplier_product",
        "supplier_scorecard",
    ]
    rows = _sql(
        world.migrator_url,
        "SELECT relname FROM pg_class WHERE relrowsecurity AND relname = ANY(%s)",
        tables,
    )
    assert sorted(r[0] for r in rows) == sorted(tables)


# ---------------------------------------------------------------- audit, events, scorecard


def test_changes_are_audited_and_emit_events(buyer: Client, approver: Client, world: World) -> None:
    s = buyer.supplier()
    s = buyer.patch(f"/suppliers/{s['id']}", {"notes": "n"}, s["version"]).json()
    s = buyer.post(
        f"/suppliers/{s['id']}/contacts",
        {"name": "Private Person", "email": "p@x.test"},
        s["version"],
    ).json()
    s = buyer.post(f"/suppliers/{s['id']}:submit", version=s["version"]).json()
    approver.post(f"/suppliers/{s['id']}:approve", version=s["version"])
    audit = _sql(
        world.migrator_url,
        "SELECT action, change_summary FROM audit_event WHERE resource_id = %s ORDER BY id",
        s["id"],
    )
    assert [a[0] for a in audit] == [
        "supplier.created",
        "supplier.updated",
        "supplier.contact_added",
        "supplier.status_changed",
        "supplier.status_changed",
    ]
    assert "p@x.test" not in json.dumps([a[1] for a in audit])  # contact details stay out
    events = _sql(
        world.migrator_url,
        "SELECT event_type, payload FROM outbox_event WHERE aggregate_id = %s ORDER BY id",
        s["id"],
    )
    assert [e[0] for e in events] == [
        "supplier.created",
        "supplier.updated",
        "supplier.updated",
        "supplier.status_changed",
        "supplier.status_changed",
    ]
    for event_type, payload in events:
        schema = json.loads((SCHEMAS / f"{event_type}.v1.json").read_text())
        assert set(schema["required"]) <= set(payload) <= set(schema["properties"]), payload
    assert events[2][1]["changed_fields"] == ["contacts"]
    assert events[4][1]["action"] == "approve"


def test_scorecard_is_read_only_data(buyer: Client, world: World) -> None:
    s = buyer.supplier()
    assert buyer.get(f"/suppliers/{s['id']}/scorecard").json() == []
    _sql(
        world.migrator_url,
        "INSERT INTO supplier_scorecard (id, tenant_id, supplier_id, period_start, period_end,"
        " on_time_delivery_pct, deliveries_count, computed_at)"
        " VALUES (gen_random_uuid(), %s, %s, '2026-11-01', '2026-11-30', 97.5, 40, now())",
        world.a.id,
        s["id"],
    )
    periods = buyer.get(f"/suppliers/{s['id']}/scorecard").json()
    assert [(p["on_time_delivery_pct"], p["deliveries_count"]) for p in periods] == [("97.5", 40)]


# ---------------------------------------------------------------- supplier portal boundary


def _portal_member(world: World, supplier_id: str | None) -> str:
    subject = f"{world.a.org}-portal-{_u()}"
    with psycopg.connect(_libpq(world.migrator_url)) as conn:
        user_id = admin._ensure_user(
            conn, TEST_ISSUER, admin.Member(subject, f"{subject}@x.test", "Portal", ())
        )
        mid = conn.execute(
            "INSERT INTO membership (id, tenant_id, user_id, kind, status, supplier_id)"
            " VALUES (gen_random_uuid(), %s, %s, 'supplier', 'active', %s) RETURNING id",
            (world.a.id, user_id, supplier_id),
        ).fetchone()
        assert mid is not None
        conn.execute(
            "INSERT INTO role_assignment (id, tenant_id, membership_id, role_id, scope_type)"
            " SELECT gen_random_uuid(), %s, %s, id, 'tenant' FROM role"
            " WHERE tenant_id IS NULL AND code = 'supplier_user'",
            (world.a.id, mid[0]),
        )
    return subject


def _portal(api: TestClient, tokens: TokenFactory, world: World, subject: str) -> Client:
    token = tokens.mint(subject, world.a.org, audience="scai-portal")
    return Client(api, {"Authorization": f"Bearer {token}"}, prefix="/portal/v1")


def test_portal_user_sees_and_edits_only_its_own_supplier(
    api: TestClient, tokens: TokenFactory, world: World, buyer: Client
) -> None:
    mine = buyer.supplier(notes="internal only")
    mine = buyer.post(f"/suppliers/{mine['id']}/contacts", {"name": "Old"}, mine["version"]).json()
    theirs = buyer.supplier()
    theirs = buyer.post(
        f"/suppliers/{theirs['id']}/contacts", {"name": "Theirs"}, theirs["version"]
    ).json()
    portal = _portal(api, tokens, world, _portal_member(world, mine["id"]))

    me = portal.get("/supplier")
    assert me.status_code == 200, me.text
    profile = me.json()
    assert profile["id"] == mine["id"]
    for internal in ("notes", "status_reason", "submitted_by", "decided_by", "categories"):
        assert internal not in profile
    v = profile["version"]
    added = portal.post("/supplier/contacts", {"name": "New Rep"}, v)
    assert added.status_code == 200, added.text
    assert {c["name"] for c in added.json()["contacts"]} == {"Old", "New Rep"}
    # another supplier's contact id is invisible
    their_contact = theirs["contacts"][0]["id"]
    v = added.json()["version"]
    assert portal.patch(f"/supplier/contacts/{their_contact}", {"name": "x"}, v).status_code == 404
    assert portal.delete(f"/supplier/contacts/{their_contact}", v).status_code == 404
    # portal tokens do not work on the internal API, nor internal tokens on the portal
    internal_path = api.get(
        f"/api/v1/suppliers/{mine['id']}", headers={"Authorization": portal.h["Authorization"]}
    )
    assert internal_path.status_code == 401
    assert api.get("/portal/v1/supplier", headers=buyer.h).status_code == 401


def test_portal_refuses_unlinked_and_archived_suppliers(
    api: TestClient, tokens: TokenFactory, world: World, buyer: Client
) -> None:
    unlinked = _portal(api, tokens, world, _portal_member(world, None))
    assert unlinked.get("/supplier").status_code == 401
    s = buyer.supplier()
    portal = _portal(api, tokens, world, _portal_member(world, s["id"]))
    assert portal.get("/supplier").status_code == 200
    buyer.post(f"/suppliers/{s['id']}:archive", version=s["version"])
    assert portal.get("/supplier").status_code == 401
    reasons = _sql(
        world.migrator_url,
        "SELECT reason_code FROM audit_event"
        " WHERE tenant_id = %s AND action = 'auth.login_rejected' ORDER BY id DESC LIMIT 2",
        world.a.id,
    )
    assert {r[0] for r in reasons} == {"SUPPLIER_ARCHIVED", "SUPPLIER_NOT_LINKED"}


def test_internal_members_cannot_be_linked_to_a_supplier(world: World, buyer: Client) -> None:
    s = buyer.supplier()
    with pytest.raises(psycopg.errors.CheckViolation):
        _sql(
            world.migrator_url,
            "UPDATE membership SET supplier_id = %s WHERE id = %s",
            s["id"],
            world.a.members["buyer"][1],
        )
