"""Catalog (Prompt 11): units, categories, products, units/barcodes, conversion — rules,
permissions, tenant isolation, idempotent retries and concurrent edits."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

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
            "cat-a",
            {
                "cm": (("catalog_manager", "tenant", None),),
                "le_cm": (("catalog_manager", "legal_entity", "LE1"),),
                "admin": (("tenant_admin", "tenant", None),),
                "buyer": (("buyer", "legal_entity", "LE1"),),
                "auditor": (("auditor", "tenant", None),),
            },
        )
        b = _provision(conn, "cat-b", {"cm": (("catalog_manager", "tenant", None),)})
    return World(a, b, app_url, migrator_url)


class Catalog:
    """Small client for one tenant member."""

    def __init__(self, api: TestClient, headers: dict[str, str]) -> None:
        self.api, self.h = api, headers

    def post(self, path: str, body: Any = None, **headers: str) -> Any:
        return self.api.post(f"/api/v1{path}", json=body, headers=self.h | headers)

    def patch(self, path: str, body: Any, version: int | None = None) -> Any:
        extra = {"If-Match": f'"v{version}"'} if version is not None else {}
        return self.api.patch(f"/api/v1{path}", json=body, headers=self.h | extra)

    def cmd(self, path: str, version: int) -> Any:
        return self.api.post(f"/api/v1{path}", headers=self.h | {"If-Match": f'"v{version}"'})

    def get(self, path: str, **params: Any) -> Any:
        return self.api.get(f"/api/v1{path}", params=params, headers=self.h)

    def delete(self, path: str, version: int | None = None) -> Any:
        extra = {"If-Match": f'"v{version}"'} if version is not None else {}
        return self.api.delete(f"/api/v1{path}", headers=self.h | extra)

    # ---- fixtures-as-methods ----
    def uom(self, code: str, places: int = 0) -> dict[str, Any]:
        r = self.post("/uoms", {"code": code, "name": code, "decimal_places": places})
        assert r.status_code == 201, r.text
        return r.json()  # type: ignore[no-any-return]

    def category(
        self, code: str, parent: str | None = None, schema: list[Any] | None = None
    ) -> Any:
        r = self.post(
            "/categories",
            {"code": code, "name": code, "parent_id": parent, "attribute_schema": schema or []},
        )
        assert r.status_code == 201, r.text
        return r.json()

    def product(self, sku: str, category: str, base: str, **extra: Any) -> Any:
        body = {"sku": sku, "name": f"Product {sku}", "category_id": category, "base_uom_id": base}
        r = self.post("/products", body | extra)
        assert r.status_code == 201, r.text
        return r.json()


def _u() -> str:
    return uuid.uuid4().hex[:6].upper()


@pytest.fixture(scope="module")
def cm(api: TestClient, tokens: TokenFactory, world: World) -> Catalog:
    return Catalog(api, auth(tokens, world.a, "cm"))


@pytest.fixture(scope="module")
def base(cm: Catalog) -> dict[str, Any]:
    """EA (0 places), KG (3 places), CS; a root category with a child that adds attributes."""
    ea, kg, cs = cm.uom("EA"), cm.uom("KG", 3), cm.uom("CS")
    root = cm.category(
        "BEARINGS",
        schema=[
            {
                "key": "material",
                "label": "Material",
                "type": "enum",
                "options": ["steel", "ceramic"],
            }
        ],
    )
    child = cm.category(
        "BALL-BEARINGS",
        parent=root["id"],
        schema=[
            {"key": "bore_mm", "label": "Bore (mm)", "type": "number", "required": True},
            {"key": "sealed", "label": "Sealed", "type": "boolean"},
        ],
    )
    return {"ea": ea, "kg": kg, "cs": cs, "root": root, "child": child}


# ---------------------------------------------------------------- units and categories


def test_uom_code_is_unique_ignoring_case(cm: Catalog, base: dict[str, Any]) -> None:
    r = cm.post("/uoms", {"code": "ea", "name": "each again", "decimal_places": 0})
    assert r.status_code == 409
    assert r.json()["code"] == "DUPLICATE_CODE"
    assert r.json()["errors"][0]["field"] == "code"


def test_child_category_inherits_attributes(cm: Catalog, base: dict[str, Any]) -> None:
    detail = cm.get(f"/categories/{base['child']['id']}").json()
    assert [a["key"] for a in detail["effective_attribute_schema"]] == [
        "material",
        "bore_mm",
        "sealed",
    ]
    assert detail["depth"] == 1


def test_child_cannot_redefine_inherited_attribute(cm: Catalog, base: dict[str, Any]) -> None:
    r = cm.post(
        "/categories",
        {
            "code": f"X-{_u()}",
            "name": "x",
            "parent_id": base["child"]["id"],
            "attribute_schema": [{"key": "material", "label": "M", "type": "text"}],
        },
    )
    assert r.status_code == 400
    assert r.json()["errors"][0]["field"] == "attribute_schema"


def test_category_depth_is_limited_to_six_levels(cm: Catalog) -> None:
    parent = None
    for _ in range(6):
        parent = cm.category(f"D-{_u()}", parent=parent and parent["id"])
    assert parent is not None
    assert parent["depth"] == 5
    r = cm.post("/categories", {"code": f"D-{_u()}", "name": "too deep", "parent_id": parent["id"]})
    assert r.status_code == 400


def test_category_cannot_move_under_itself(cm: Catalog) -> None:
    top = cm.category(f"M-{_u()}")
    sub = cm.category(f"M-{_u()}", parent=top["id"])
    r = cm.patch(f"/categories/{top['id']}", {"parent_id": sub["id"]}, top["version"])
    assert r.status_code == 400


def test_moving_a_category_rewrites_its_subtree(cm: Catalog) -> None:
    a, b = cm.category(f"MA-{_u()}"), cm.category(f"MB-{_u()}")
    child = cm.category(f"MC-{_u()}", parent=a["id"])
    grandchild = cm.category(f"MD-{_u()}", parent=child["id"])
    r = cm.patch(f"/categories/{child['id']}", {"parent_id": b["id"]}, child["version"])
    assert r.status_code == 200, r.text
    assert r.json()["parent_id"] == b["id"]
    assert cm.get(f"/categories/{grandchild['id']}").json()["depth"] == 2
    listed = cm.get("/categories", parent_id=b["id"]).json()["data"]
    assert [c["id"] for c in listed] == [child["id"]]


# ---------------------------------------------------------------- products


def test_sku_is_unique_ignoring_case(cm: Catalog, base: dict[str, Any]) -> None:
    """TC-CAT-01."""
    sku = f"abc-{_u()}"
    cm.product(sku, base["child"]["id"], base["ea"]["id"], attributes={"bore_mm": "20"})
    r = cm.post(
        "/products",
        {
            "sku": sku.upper(),
            "name": "dup",
            "category_id": base["child"]["id"],
            "base_uom_id": base["ea"]["id"],
            "attributes": {"bore_mm": "20"},
        },
    )
    assert r.status_code == 409
    assert r.json()["code"] == "DUPLICATE_SKU"


def test_new_product_has_its_base_unit(cm: Catalog, base: dict[str, Any]) -> None:
    p = cm.product(f"B-{_u()}", base["root"]["id"], base["ea"]["id"])
    assert p["status"] == "active"
    assert p["version"] == 1
    assert [(u["uom"]["code"], u["factor_to_base"], u["is_base"]) for u in p["uoms"]] == [
        ("EA", "1", True)
    ]


@pytest.mark.parametrize(
    ("attributes", "field"),
    [
        ({}, "attributes.bore_mm"),  # required
        ({"bore_mm": "twenty"}, "attributes.bore_mm"),  # wrong type
        ({"bore_mm": "20", "colour": "red"}, "attributes.colour"),  # unknown
        ({"bore_mm": "20", "material": "wood"}, "attributes.material"),  # not an option
        ({"bore_mm": "20", "sealed": "yes"}, "attributes.sealed"),  # not a boolean
    ],
)
def test_attributes_are_validated_against_the_category(
    cm: Catalog, base: dict[str, Any], attributes: dict[str, Any], field: str
) -> None:
    r = cm.post(
        "/products",
        {
            "sku": f"ATT-{_u()}",
            "name": "x",
            "category_id": base["child"]["id"],
            "base_uom_id": base["ea"]["id"],
            "attributes": attributes,
        },
    )
    assert r.status_code == 400, r.text
    assert field in [e["field"] for e in r.json()["errors"]]


def test_decimals_are_strings_never_floats(cm: Catalog, base: dict[str, Any]) -> None:
    body = {
        "sku": f"F-{_u()}",
        "name": "x",
        "category_id": base["root"]["id"],
        "base_uom_id": base["ea"]["id"],
        "standard_cost_currency": "USD",
    }
    assert cm.post("/products", body | {"standard_cost": 1.1}).status_code == 400
    ok = cm.post("/products", body | {"standard_cost": "1.100000"})
    assert ok.status_code == 201, ok.text
    assert ok.json()["standard_cost"] == "1.1"


def test_cost_needs_a_currency(cm: Catalog, base: dict[str, Any]) -> None:
    r = cm.post(
        "/products",
        {
            "sku": f"C-{_u()}",
            "name": "x",
            "category_id": base["root"]["id"],
            "base_uom_id": base["ea"]["id"],
            "standard_cost": "2.50",
        },
    )
    assert r.status_code == 400


def test_patch_needs_if_match_and_rejects_stale_versions(cm: Catalog, base: dict[str, Any]) -> None:
    p = cm.product(f"V-{_u()}", base["root"]["id"], base["ea"]["id"])
    assert cm.patch(f"/products/{p['id']}", {"name": "n"}).status_code == 428
    ok = cm.patch(f"/products/{p['id']}", {"name": "renamed"}, p["version"])
    assert ok.status_code == 200
    assert ok.headers["ETag"] == '"v2"'
    stale = cm.patch(f"/products/{p['id']}", {"name": "again"}, p["version"])
    assert stale.status_code == 412
    assert stale.json()["code"] == "VERSION_CONFLICT"


def test_concurrent_edits_one_wins(cm: Catalog, base: dict[str, Any]) -> None:
    p = cm.product(f"CC-{_u()}", base["root"]["id"], base["ea"]["id"])
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(
            pool.map(
                lambda i: cm.patch(f"/products/{p['id']}", {"name": f"n{i}"}, 1).status_code,
                range(4),
            )
        )
    assert codes == [200, 412, 412, 412]


def test_concurrent_creates_of_one_sku_one_wins(cm: Catalog, base: dict[str, Any]) -> None:
    sku = f"RACE-{_u()}"
    body = {
        "sku": sku,
        "name": "x",
        "category_id": base["root"]["id"],
        "base_uom_id": base["ea"]["id"],
    }
    with ThreadPoolExecutor(3) as pool:
        codes = sorted(pool.map(lambda _: cm.post("/products", body).status_code, range(3)))
    assert codes == [201, 409, 409]


# ---------------------------------------------------------------- units and conversion


def _with_case(cm: Catalog, base: dict[str, Any]) -> Any:
    p = cm.product(f"U-{_u()}", base["root"]["id"], base["ea"]["id"])
    r = cm.api.post(
        f"/api/v1/products/{p['id']}/uoms",
        json={"uom_id": base["cs"]["id"], "factor_to_base": "12"},
        headers=cm.h | {"If-Match": f'"v{p["version"]}"'},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_conversion_is_exact(cm: Catalog, base: dict[str, Any]) -> None:
    p = _with_case(cm, base)
    ea, cs = base["ea"]["id"], base["cs"]["id"]
    r = cm.post(
        f"/products/{p['id']}:convert-quantity",
        {"quantity": "2", "from_uom_id": cs, "to_uom_id": ea},
    )
    assert r.status_code == 200, r.text
    assert r.json()["quantity"] == "24"
    assert r.json()["exact"]
    assert r.json()["fits_target_precision"]

    r = cm.post(
        f"/products/{p['id']}:convert-quantity",
        {"quantity": "6", "from_uom_id": ea, "to_uom_id": cs},
    )
    assert r.json()["quantity"] == "0.5"
    assert r.json()["exact"]
    assert not r.json()["fits_target_precision"]  # CS allows 0 places

    r = cm.post(
        f"/products/{p['id']}:convert-quantity",
        {"quantity": "5", "from_uom_id": ea, "to_uom_id": cs},
    )
    assert r.json()["quantity"].startswith("0.41666666666666666")
    assert not r.json()["exact"]


def test_conversion_rejects_extra_decimals_and_foreign_units(
    cm: Catalog, base: dict[str, Any]
) -> None:
    p = _with_case(cm, base)
    ea, cs, kg = base["ea"]["id"], base["cs"]["id"], base["kg"]["id"]
    too_precise = cm.post(
        f"/products/{p['id']}:convert-quantity",
        {"quantity": "1.5", "from_uom_id": ea, "to_uom_id": cs},
    )
    assert too_precise.status_code == 400
    foreign = cm.post(
        f"/products/{p['id']}:convert-quantity",
        {"quantity": "1", "from_uom_id": kg, "to_uom_id": ea},
    )
    assert foreign.status_code == 422
    assert foreign.json()["code"] == "UOM_NOT_ALLOWED"


def test_locked_factor_cannot_change(cm: Catalog, base: dict[str, Any], world: World) -> None:
    """TC-CAT-03: once a transaction uses a unit, its factor is fixed."""
    p = _with_case(cm, base)
    cs = base["cs"]["id"]
    _sql(
        world.migrator_url,
        "UPDATE product_uom SET locked_at = now() WHERE product_id = %s",
        p["id"],
    )
    r = cm.patch(f"/products/{p['id']}/uoms/{cs}", {"factor_to_base": "24"}, p["version"])
    assert r.status_code == 409
    assert r.json()["code"] == "UOM_FACTOR_LOCKED"
    assert cm.delete(f"/products/{p['id']}/uoms/{cs}", p["version"]).status_code == 409
    base_change = cm.patch(f"/products/{p['id']}", {"base_uom_id": base["kg"]["id"]}, p["version"])
    assert base_change.json()["code"] == "UOM_FACTOR_LOCKED"
    # purpose is not part of the conversion, so it can still change
    ok = cm.patch(f"/products/{p['id']}/uoms/{cs}", {"purpose": ["purchase"]}, p["version"])
    assert ok.status_code == 200, ok.text


def test_unlocked_factor_can_change_and_unit_can_be_removed(
    cm: Catalog, base: dict[str, Any]
) -> None:
    p = _with_case(cm, base)
    cs = base["cs"]["id"]
    r = cm.patch(f"/products/{p['id']}/uoms/{cs}", {"factor_to_base": "10"}, p["version"])
    assert r.status_code == 200
    assert [u["factor_to_base"] for u in r.json()["uoms"]] == ["1", "10"]
    removed = cm.delete(f"/products/{p['id']}/uoms/{cs}", r.json()["version"])
    assert removed.status_code == 200
    assert len(removed.json()["uoms"]) == 1


def test_base_unit_cannot_be_removed(cm: Catalog, base: dict[str, Any]) -> None:
    p = cm.product(f"BU-{_u()}", base["root"]["id"], base["ea"]["id"])
    assert (
        cm.delete(f"/products/{p['id']}/uoms/{base['ea']['id']}", p["version"]).status_code == 409
    )


def test_uom_decimal_places_cannot_shrink_while_used(cm: Catalog, base: dict[str, Any]) -> None:
    kg = cm.uom(f"G{_u()}", 3)
    cm.product(f"KG-{_u()}", base["root"]["id"], kg["id"])
    r = cm.patch(f"/uoms/{kg['id']}", {"decimal_places": 1}, kg["version"])
    assert r.status_code == 409
    assert cm.patch(f"/uoms/{kg['id']}", {"decimal_places": 4}, kg["version"]).status_code == 200


# ---------------------------------------------------------------- barcodes and search


def test_barcodes_check_digit_and_uniqueness(cm: Catalog, base: dict[str, Any]) -> None:
    p = cm.product(f"BC-{_u()}", base["root"]["id"], base["ea"]["id"])
    q = cm.product(f"BC-{_u()}", base["root"]["id"], base["ea"]["id"])
    bad = cm.post(
        f"/products/{p['id']}/barcodes", {"barcode": "4006381333932", "barcode_type": "ean13"}
    )
    assert bad.status_code == 400
    code = f"INT-{_u()}"
    ok = cm.post(f"/products/{p['id']}/barcodes", {"barcode": code, "barcode_type": "internal"})
    assert ok.status_code == 201, ok.text
    dup = cm.post(f"/products/{q['id']}/barcodes", {"barcode": code, "barcode_type": "internal"})
    assert dup.status_code == 409
    found = cm.get("/products", barcode=code).json()["data"]
    assert [x["id"] for x in found] == [p["id"]]


def test_search_filters_sort_and_pages(cm: Catalog, base: dict[str, Any]) -> None:
    tag = _u()
    sub = cm.category(f"S-{tag}", parent=base["root"]["id"])
    made = [
        cm.product(f"SRCH-{tag}-{i}", sub["id"], base["ea"]["id"], name=f"Widget {9 - i}")
        for i in range(5)
    ]
    page1 = cm.get("/products", q=f"srch-{tag}", limit=2).json()
    assert [x["sku"] for x in page1["data"]] == [f"SRCH-{tag}-0", f"SRCH-{tag}-1"]
    page2 = cm.get(
        "/products", q=f"srch-{tag}", limit=2, cursor=page1["page"]["next_cursor"]
    ).json()
    assert [x["sku"] for x in page2["data"]] == [f"SRCH-{tag}-2", f"SRCH-{tag}-3"]
    by_name = cm.get("/products", q=f"srch-{tag}", sort="name").json()["data"]
    assert by_name[0]["name"] == "Widget 5"
    # the root category's filter includes products in its subcategories
    in_root = {
        x["id"]
        for x in cm.get("/products", category_id=base["root"]["id"], limit=200).json()["data"]
    }
    assert {m["id"] for m in made} <= in_root
    recent = cm.get("/products", q=f"srch-{tag}", sort="-updated_at", limit=3).json()
    assert recent["data"][0]["id"] == made[-1]["id"]
    more = cm.get(
        "/products",
        q=f"srch-{tag}",
        sort="-updated_at",
        limit=3,
        cursor=recent["page"]["next_cursor"],
    )
    assert len(more.json()["data"]) == 2


def test_bad_cursor_is_rejected(cm: Catalog) -> None:
    assert cm.get("/products", cursor="not-a-cursor").json()["code"] == "INVALID_CURSOR"


# ---------------------------------------------------------------- lifecycle


def test_status_lifecycle(cm: Catalog, base: dict[str, Any]) -> None:
    p = cm.product(f"LC-{_u()}", base["root"]["id"], base["ea"]["id"])
    off = cm.cmd(f"/products/{p['id']}:deactivate", p["version"])
    assert off.status_code == 200
    assert off.json()["status"] == "inactive"
    assert cm.cmd(f"/products/{p['id']}:deactivate", off.json()["version"]).status_code == 409
    gone = cm.cmd(f"/products/{p['id']}:archive", off.json()["version"])
    assert gone.json()["status"] == "archived"
    assert cm.cmd(f"/products/{p['id']}:activate", gone.json()["version"]).status_code == 409
    assert (
        cm.patch(f"/products/{p['id']}", {"name": "x"}, gone.json()["version"]).status_code == 409
    )
    # archived products stay readable, and are hidden from the default list
    assert cm.get(f"/products/{p['id']}").status_code == 200
    assert cm.get("/products", q=p["sku"]).json()["data"] == []
    assert len(cm.get("/products", q=p["sku"], status="archived").json()["data"]) == 1


def test_category_rules_protect_products(cm: Catalog, base: dict[str, Any]) -> None:
    cat = cm.category(f"P-{_u()}", schema=[{"key": "grade", "label": "Grade", "type": "text"}])
    p = cm.product(f"PR-{_u()}", cat["id"], base["ea"]["id"])
    assert cm.cmd(f"/categories/{cat['id']}:archive", cat["version"]).status_code == 409
    required = [{"key": "grade", "label": "Grade", "type": "text", "required": True}]
    r = cm.patch(f"/categories/{cat['id']}", {"attribute_schema": required}, cat["version"])
    assert r.status_code == 409
    assert p["sku"] in r.json()["detail"]
    cm.cmd(f"/products/{p['id']}:archive", p["version"])
    assert cm.cmd(f"/categories/{cat['id']}:archive", cat["version"]).status_code == 200


# ---------------------------------------------------------------- idempotency


def test_idempotent_create_replays(cm: Catalog, base: dict[str, Any], world: World) -> None:
    key = f"k-{uuid.uuid4()}"
    body = {
        "sku": f"ID-{_u()}",
        "name": "x",
        "category_id": base["root"]["id"],
        "base_uom_id": base["ea"]["id"],
    }
    first = cm.post("/products", body, **{"Idempotency-Key": key})
    again = cm.post("/products", body, **{"Idempotency-Key": key})
    assert first.status_code == again.status_code == 201
    assert again.headers.get("Idempotent-Replayed") == "true"
    assert first.json()["id"] == again.json()["id"]
    assert again.headers["ETag"] == '"v1"'
    reused = cm.post("/products", body | {"name": "other"}, **{"Idempotency-Key": key})
    assert reused.status_code == 422
    assert reused.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
    rows = _sql(world.migrator_url, "SELECT count(*) FROM product WHERE sku = %s", body["sku"])
    assert rows == [(1,)]


def test_failed_request_does_not_burn_the_key(cm: Catalog, base: dict[str, Any]) -> None:
    key = f"k-{uuid.uuid4()}"
    body = {
        "sku": f"IF-{_u()}",
        "name": "x",
        "category_id": str(uuid.uuid4()),
        "base_uom_id": base["ea"]["id"],
    }
    assert cm.post("/products", body, **{"Idempotency-Key": key}).status_code == 400
    fixed = body | {"category_id": base["root"]["id"]}
    # a different body with the same key is fine, because the failed attempt rolled back
    assert cm.post("/products", fixed, **{"Idempotency-Key": key}).status_code == 201


# ---------------------------------------------------------------- authorization and isolation


def test_read_roles_can_read_but_not_write(
    api: TestClient, tokens: TokenFactory, world: World, base: dict[str, Any]
) -> None:
    for member in ("buyer", "auditor", "admin"):
        who = Catalog(api, auth(tokens, world.a, member))
        assert who.get("/products").status_code == 200
        assert who.get(f"/categories/{base['root']['id']}").status_code == 200
        r = who.post(
            "/products",
            {
                "sku": f"NO-{_u()}",
                "name": "x",
                "category_id": base["root"]["id"],
                "base_uom_id": base["ea"]["id"],
            },
        )
        assert r.status_code == 403, member
        assert (
            who.post("/uoms", {"code": f"N{_u()}", "name": "n", "decimal_places": 0}).status_code
            == 403
        )


def test_catalog_writes_need_tenant_wide_grant(
    api: TestClient, tokens: TokenFactory, world: World, base: dict[str, Any]
) -> None:
    le_cm = Catalog(api, auth(tokens, world.a, "le_cm"))
    assert le_cm.get("/products").status_code == 200
    r = le_cm.post(
        "/products",
        {
            "sku": f"LE-{_u()}",
            "name": "x",
            "category_id": base["root"]["id"],
            "base_uom_id": base["ea"]["id"],
        },
    )
    assert r.status_code == 403


def test_other_tenant_cannot_see_or_change(
    api: TestClient, tokens: TokenFactory, world: World, cm: Catalog, base: dict[str, Any]
) -> None:
    p = cm.product(f"ISO-{_u()}", base["root"]["id"], base["ea"]["id"])
    other = Catalog(api, auth(tokens, world.b, "cm"))
    assert other.get(f"/products/{p['id']}").status_code == 404
    assert other.patch(f"/products/{p['id']}", {"name": "x"}, p["version"]).status_code == 404
    assert other.cmd(f"/products/{p['id']}:archive", p["version"]).status_code == 404
    assert other.get(f"/categories/{base['root']['id']}").status_code == 404
    assert other.get("/products", q=p["sku"]).json()["data"] == []
    # other tenant's ids cannot be referenced either
    ea = other.uom("EA")
    cat = other.category("ANY")
    r = other.post(
        "/products",
        {"sku": p["sku"], "name": "x", "category_id": base["root"]["id"], "base_uom_id": ea["id"]},
    )
    assert r.status_code == 400
    # the same SKU is fine in another tenant
    assert other.product(p["sku"], cat["id"], ea["id"])["sku"] == p["sku"]


def test_catalog_tables_have_row_level_security(world: World) -> None:
    rows = _sql(
        world.migrator_url,
        "SELECT relname, relrowsecurity, true FROM pg_class WHERE relname = ANY(%s)",
        [
            "uom",
            "category",
            "product",
            "product_uom",
            "product_barcode",
            "idempotency_key",
            "outbox_event",
        ],
    )
    assert len(rows) == 7
    assert all(r[1] and r[2] for r in rows), rows


# ---------------------------------------------------------------- audit and outbox


def test_changes_are_audited_and_emit_events(
    cm: Catalog, base: dict[str, Any], world: World
) -> None:
    p = cm.product(f"EV-{_u()}", base["root"]["id"], base["ea"]["id"])
    cm.patch(f"/products/{p['id']}", {"name": "renamed"}, p["version"])
    cm.cmd(f"/products/{p['id']}:deactivate", 2)
    audit = _sql(
        world.migrator_url,
        "SELECT action FROM audit_event WHERE resource_id = %s ORDER BY id",
        p["id"],
    )
    assert [a[0] for a in audit] == [
        "catalog.product_created",
        "catalog.product_updated",
        "catalog.product_status_changed",
    ]
    events = _sql(
        world.migrator_url,
        "SELECT event_type, aggregate_version, payload FROM outbox_event"
        " WHERE aggregate_id = %s ORDER BY id",
        p["id"],
    )
    assert [(e[0], e[1]) for e in events] == [
        ("product.created", 1),
        ("product.updated", 2),
        ("product.status_changed", 3),
    ]
    assert events[2][2]["previous_status"] == "active"
    assert set(events[0][2]) == {"product_id", "sku", "status"}  # ids and minimal fields only


def test_app_role_cannot_read_the_outbox(world: World) -> None:
    with (
        psycopg.connect(_libpq(world.app_url)) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute("SELECT count(*) FROM outbox_event")
