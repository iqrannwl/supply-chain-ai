"""Warehouses and locations (Prompt 13): system locations, hierarchy rules, code uniqueness,
used-location protection, status, bulk creation, warehouse-scoped access, tenant and site
isolation, audit and events (TC-WH-01..04)."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from .support import World, _env, _libpq, _provision, _sql, auth

pytestmark = pytest.mark.integration
TokenFactory = Any
SCHEMAS = Path(__file__).parents[2] / "src/scai/warehouses/events/schemas"


@pytest.fixture(scope="module")
def world(tokens: TokenFactory) -> World:
    with psycopg.connect(_libpq(_env("SCAI_MIGRATION_DATABASE_URL"))) as conn:
        a = _provision(
            conn,
            "wh-a",
            {
                "admin": (("tenant_admin", "tenant", None),),
                "site_admin": (("tenant_admin", "site", "S1"),),
                "le_buyer": (("buyer", "legal_entity", "LE1"),),
                "auditor": (("auditor", "tenant", None),),
                "op": (),
            },
        )
        b = _provision(conn, "wh-b", {"admin": (("tenant_admin", "tenant", None),)})
    return World(a, b, _env("SCAI_DATABASE_URL"), _env("SCAI_MIGRATION_DATABASE_URL"))


class Client:
    def __init__(self, api: TestClient, headers: dict[str, str]) -> None:
        self.api, self.h = api, headers

    def _h(self, version: int | None, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = self.h | (extra or {})
        return h | ({"If-Match": f'"v{version}"'} if version is not None else {})

    def get(self, path: str, **params: Any) -> Any:
        return self.api.get("/api/v1" + path, params=params, headers=self.h)

    def post(self, path: str, body: Any = None, version: int | None = None, **extra: str) -> Any:
        return self.api.post("/api/v1" + path, json=body, headers=self._h(version, extra))

    def patch(self, path: str, body: Any, version: int | None = None) -> Any:
        return self.api.patch("/api/v1" + path, json=body, headers=self._h(version))

    def delete(self, path: str, version: int | None = None) -> Any:
        return self.api.delete("/api/v1" + path, headers=self._h(version))

    def warehouse(self, site_id: str, code: str | None = None, **extra: Any) -> Any:
        code = code or f"W{_u()}"
        r = self.post("/warehouses", {"site_id": site_id, "code": code, "name": code} | extra)
        assert r.status_code == 201, r.text
        return r.json()

    def location(self, wh: Any, level: str, code: str, parent: Any = None, **extra: Any) -> Any:
        body = {"level": level, "code": code} | extra
        if parent is not None:
            body["parent_id"] = parent["id"]
        r = self.post(f"/warehouses/{wh['id']}/locations", body)
        assert r.status_code == 201, r.text
        return r.json()


def _u() -> str:
    return uuid.uuid4().hex[:6].upper()


def _codes(r: Any) -> list[tuple[str, str]]:
    return [(e["field"], e["code"]) for e in r.json().get("errors") or []]


def _client(api: TestClient, tokens: TokenFactory, tenant: Any, member: str) -> Client:
    return Client(api, auth(tokens, tenant, member))


@pytest.fixture(scope="module")
def admin(api: TestClient, tokens: TokenFactory, world: World) -> Client:
    return _client(api, tokens, world.a, "admin")


def _site(world: World, code: str) -> str:
    return str(world.a.site[code])


def _loc(admin: Client, wh: Any, location_id: str) -> Any:
    r = admin.get(f"/warehouses/{wh['id']}/locations/{location_id}")
    assert r.status_code == 200, r.text
    return r.json()


def _mark_used(world: World, location_id: str) -> None:
    """What inventory does on the first stock movement (Prompt 14)."""
    _sql(world.migrator_url, "UPDATE location SET referenced_at = now() WHERE id = %s", location_id)


# ---------------------------------------------------------------- warehouses


def test_new_warehouse_has_receiving_quarantine_and_transit(admin: Client, world: World) -> None:
    """TC-WH-04."""
    wh = admin.warehouse(_site(world, "S1"), "CHI1")
    assert wh["status"] == "active"
    assert wh["version"] == 1
    assert wh["timezone"] == "UTC"  # from the site
    assert wh["site"]["code"] == "S1"
    assert wh["legal_entity_id"] == str(world.a.le["LE1"])
    assert wh["default_receiving_location"]["full_path_code"] == "CHI1-RECEIVING"
    assert wh["default_quarantine_location"]["full_path_code"] == "CHI1-QUARANTINE"
    assert wh["transit_location"]["full_path_code"] == "CHI1-TRANSIT"
    system = admin.get(f"/warehouses/{wh['id']}/locations").json()["data"]
    assert {(x["system_type"], x["level"], x["is_stockable"]) for x in system} == {
        ("receiving", "bin", True),
        ("quarantine", "bin", True),
        ("transit", "bin", True),
    }


def test_warehouse_codes_are_unique_ignoring_case_and_fixed(admin: Client, world: World) -> None:
    code = f"W{_u()}"
    admin.warehouse(_site(world, "S1"), code)
    r = admin.post(
        "/warehouses", {"site_id": _site(world, "S2"), "code": code.lower(), "name": "x"}
    )
    assert r.status_code == 409
    assert _codes(r) == [("code", "DUPLICATE_CODE")]
    r = admin.post("/warehouses", {"site_id": _site(world, "S1"), "code": "BAD-CODE", "name": "x"})
    assert r.status_code == 400
    wh = admin.warehouse(_site(world, "S1"), timezone="America/Chicago")
    assert wh["timezone"] == "America/Chicago"
    r = admin.patch(f"/warehouses/{wh['id']}", {"code": "NEW"}, wh["version"])
    assert r.status_code == 400  # code is not a field of the update
    r = admin.post(
        "/warehouses",
        {"site_id": _site(world, "S1"), "code": "TZ1", "name": "x", "timezone": "Mars/Base"},
    )
    assert r.status_code == 400
    r = admin.post("/warehouses", {"site_id": str(uuid.uuid4()), "code": "NOSITE", "name": "x"})
    assert r.status_code == 400
    assert _codes(r) == [("site_id", "NOT_FOUND")]


def test_warehouse_update_status_and_archive(admin: Client, world: World) -> None:
    wh = admin.warehouse(_site(world, "S1"))
    assert admin.patch(f"/warehouses/{wh['id']}", {"name": "Renamed"}).status_code == 428
    assert (
        admin.patch(f"/warehouses/{wh['id']}", {"name": "R"}, wh["version"] + 1).status_code == 412
    )
    wh = admin.patch(f"/warehouses/{wh['id']}", {"name": "Renamed"}, wh["version"]).json()
    assert wh["name"] == "Renamed"
    assert wh["version"] == 2
    wh = admin.post(f"/warehouses/{wh['id']}:deactivate", version=wh["version"]).json()
    assert wh["status"] == "inactive"
    assert wh["id"] in [w["id"] for w in admin.get("/warehouses").json()["data"]]
    r = admin.post(f"/warehouses/{wh['id']}:deactivate", version=wh["version"])
    assert r.status_code == 409
    assert r.json()["code"] == "INVALID_STATE_TRANSITION"
    # locations can still be managed while inactive
    admin.location(wh, "bin", "B1")
    wh = admin.post(f"/warehouses/{wh['id']}:reactivate", version=wh["version"]).json()
    wh = admin.post(f"/warehouses/{wh['id']}:archive", version=wh["version"]).json()
    assert wh["status"] == "archived"
    assert wh["id"] not in [w["id"] for w in admin.get("/warehouses").json()["data"]]
    archived = admin.get("/warehouses", status="archived").json()["data"]
    assert wh["id"] in [w["id"] for w in archived]
    assert admin.patch(f"/warehouses/{wh['id']}", {"name": "x"}, wh["version"]).status_code == 409
    r = admin.post(f"/warehouses/{wh['id']}/locations", {"level": "bin", "code": "B2"})
    assert r.status_code == 409
    assert (
        admin.post(f"/warehouses/{wh['id']}:reactivate", version=wh["version"]).status_code == 409
    )


def test_warehouse_list_search_and_paging(admin: Client, world: World) -> None:
    tag = _u()
    for n in range(3):
        admin.warehouse(_site(world, "S2"), f"P{tag}{n}")
    first = admin.get("/warehouses", q=f"P{tag}", limit=2).json()
    assert [w["code"] for w in first["data"]] == [f"P{tag}0", f"P{tag}1"]
    rest = admin.get("/warehouses", q=f"P{tag}", limit=2, cursor=first["page"]["next_cursor"])
    assert [w["code"] for w in rest.json()["data"]] == [f"P{tag}2"]
    assert rest.json()["page"]["next_cursor"] is None
    only_s2 = admin.get("/warehouses", site_id=_site(world, "S2"), q=f"P{tag}").json()["data"]
    assert len(only_s2) == 3


# ---------------------------------------------------------------- hierarchy


def test_hierarchy_rules_and_path_codes(admin: Client, world: World) -> None:
    """TC-WH-01: parents rank above children; levels may be skipped; bins-only works."""
    wh = admin.warehouse(_site(world, "S1"), f"H{_u()}")
    zone = admin.location(wh, "zone", "A")
    aisle = admin.location(wh, "aisle", "03", zone)
    rack = admin.location(wh, "rack", "R2", aisle)
    bin_ = admin.location(wh, "bin", "B05", rack)
    assert bin_["full_path_code"] == f"{wh['code']}-A-03-R2-B05"
    assert bin_["is_stockable"] is True
    assert rack["is_stockable"] is False
    assert admin.location(wh, "bin", "X1", zone)["full_path_code"] == f"{wh['code']}-A-X1"
    assert admin.location(wh, "bin", "TOP")["parent_id"] is None
    for level, parent in (("rack", bin_), ("zone", aisle), ("aisle", aisle)):
        r = admin.post(
            f"/warehouses/{wh['id']}/locations",
            {"level": level, "code": "Z9", "parent_id": parent["id"]},
        )
        assert r.status_code == 400, (level, r.text)
        assert _codes(r)[0][0] == "parent_id"
    receiving = wh["default_receiving_location"]["id"]
    r = admin.post(
        f"/warehouses/{wh['id']}/locations",
        {"level": "bin", "code": "Z9", "parent_id": receiving},
    )
    assert r.status_code == 400  # system locations have no children
    other = admin.warehouse(_site(world, "S1"))
    r = admin.post(
        f"/warehouses/{other['id']}/locations",
        {"level": "bin", "code": "Z9", "parent_id": zone["id"]},
    )
    assert r.status_code == 400
    assert _codes(r) == [("parent_id", "NOT_FOUND")]
    children = admin.get(f"/warehouses/{wh['id']}/locations", parent_id=zone["id"]).json()
    assert [c["code"] for c in children["data"]] == ["03", "X1"]
    assert _loc(admin, wh, zone["id"])["child_count"] == 2
    top = admin.get(f"/warehouses/{wh['id']}/locations", top_level="true").json()["data"]
    assert {t["code"] for t in top} == {"A", "TOP", "RECEIVING", "QUARANTINE", "TRANSIT"}
    found = admin.get(f"/warehouses/{wh['id']}/locations", q="R2-B0").json()["data"]
    assert [f["id"] for f in found] == [bin_["id"]]
    bins = admin.get(f"/warehouses/{wh['id']}/locations", level="bin", is_active="true").json()
    assert {b["code"] for b in bins["data"]} >= {"B05", "X1", "TOP"}


def test_codes_are_unique_among_siblings(admin: Client, world: World) -> None:
    """TC-WH-02: the same code can repeat under different parents, never under one parent."""
    wh = admin.warehouse(_site(world, "S1"))
    r1 = admin.location(wh, "rack", "R1")
    r2 = admin.location(wh, "rack", "R2")
    admin.location(wh, "bin", "01", r1)
    assert admin.location(wh, "bin", "01", r2)["full_path_code"] == f"{wh['code']}-R2-01"
    r = admin.post(
        f"/warehouses/{wh['id']}/locations", {"level": "bin", "code": "01", "parent_id": r1["id"]}
    )
    assert r.status_code == 409
    assert _codes(r)[0] == ("code", "DUPLICATE_CODE")
    r = admin.post(f"/warehouses/{wh['id']}/locations", {"level": "zone", "code": "r1"})
    assert r.status_code == 409  # top-level siblings, ignoring case
    r = admin.post(f"/warehouses/{wh['id']}/locations", {"level": "bin", "code": "A-1"})
    assert r.status_code == 400  # "-" is the path separator


def test_concurrent_creates_of_one_code_one_wins(admin: Client, world: World) -> None:
    wh = admin.warehouse(_site(world, "S1"))

    def create(_: int) -> int:
        r = admin.post(f"/warehouses/{wh['id']}/locations", {"level": "bin", "code": "RACE"})
        return int(r.status_code)

    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(create, range(4))) == [201, 409, 409, 409]


def test_rename_and_move_recompute_paths_below(admin: Client, world: World) -> None:
    wh = admin.warehouse(_site(world, "S1"))
    a = admin.location(wh, "zone", "A")
    b = admin.location(wh, "zone", "B")
    rack = admin.location(wh, "rack", "R1", a)
    bin_ = admin.location(wh, "bin", "01", rack)
    rack = admin.patch(
        f"/warehouses/{wh['id']}/locations/{rack['id']}",
        {"code": "R9", "parent_id": b["id"]},
        rack["version"],
    ).json()
    assert rack["full_path_code"] == f"{wh['code']}-B-R9"
    moved = _loc(admin, wh, bin_["id"])
    assert moved["full_path_code"] == f"{wh['code']}-B-R9-01"
    assert moved["version"] == 2
    top = admin.patch(
        f"/warehouses/{wh['id']}/locations/{rack['id']}", {"parent_id": None}, rack["version"]
    ).json()
    assert top["full_path_code"] == f"{wh['code']}-R9"
    assert top["parent_id"] is None
    assert _loc(admin, wh, bin_["id"])["full_path_code"] == f"{wh['code']}-R9-01"
    # a rack cannot move into a bin, nor under one of its own children
    r = admin.patch(
        f"/warehouses/{wh['id']}/locations/{rack['id']}", {"parent_id": bin_["id"]}, top["version"]
    )
    assert r.status_code == 400
    # a rename onto a sibling's code is refused
    admin.location(wh, "rack", "R8")
    r = admin.patch(
        f"/warehouses/{wh['id']}/locations/{rack['id']}", {"code": "r8"}, top["version"]
    )
    assert r.status_code == 409
    assert _codes(r)[0] == ("code", "DUPLICATE_CODE")
    # changing only the case of its own code is fine
    r = admin.patch(
        f"/warehouses/{wh['id']}/locations/{rack['id']}", {"code": "r9"}, top["version"]
    )
    assert r.status_code == 200
    assert r.json()["full_path_code"] == f"{wh['code']}-r9"


def test_attributes_and_names(admin: Client, world: World) -> None:
    wh = admin.warehouse(_site(world, "S1"))
    loc = admin.location(
        wh,
        "bin",
        "C1",
        name="Cold bin",
        attributes={"temp_zone": "chilled", "max_pallets": 2, "hazmat": False},
    )
    assert loc["attributes"] == {"temp_zone": "chilled", "max_pallets": 2, "hazmat": False}
    path = f"/warehouses/{wh['id']}/locations"
    for bad in ({"max_kg": 12.5}, {"Bad-Key": "x"}, {f"k{n}": n for n in range(31)}):
        r = admin.post(path, {"level": "bin", "code": "C2", "attributes": bad})
        assert r.status_code == 400, bad
    r = admin.post(path, {"level": "bin", "code": "C2", "tenant_id": str(uuid.uuid4())})
    assert r.status_code == 400
    assert r.json()["errors"][0]["code"] == "UNKNOWN_FIELD"
    loc = admin.patch(f"{path}/{loc['id']}", {"attributes": {"max_kg": "12.5"}}, loc["version"])
    assert loc.json()["attributes"] == {"max_kg": "12.5"}


# ---------------------------------------------------------------- used locations, status, delete


def test_used_locations_are_never_renamed_moved_or_deleted(admin: Client, world: World) -> None:
    """TC-WH-03."""
    wh = admin.warehouse(_site(world, "S1"))
    zone = admin.location(wh, "zone", "A")
    other = admin.location(wh, "zone", "B")
    bin_ = admin.location(wh, "bin", "01", zone)
    _mark_used(world, bin_["id"])
    bin_ = _loc(admin, wh, bin_["id"])
    assert bin_["referenced_at"] is not None
    path = f"/warehouses/{wh['id']}/locations"
    r = admin.patch(f"{path}/{bin_['id']}", {"code": "02"}, bin_["version"])
    assert r.status_code == 409
    assert r.json()["code"] == "LOCATION_REFERENCED"
    r = admin.patch(f"{path}/{bin_['id']}", {"parent_id": other["id"]}, bin_["version"])
    assert r.status_code == 409
    assert r.json()["code"] == "LOCATION_REFERENCED"
    # the parent's code is part of the used bin's path, so it is fixed too
    r = admin.patch(f"{path}/{zone['id']}", {"code": "Z"}, zone["version"])
    assert r.status_code == 409
    assert r.json()["code"] == "LOCATION_REFERENCED"
    assert admin.delete(f"{path}/{bin_['id']}", bin_["version"]).json()["code"] == (
        "LOCATION_REFERENCED"
    )
    # name and attributes may still change, and it can be deactivated
    bin_ = admin.patch(f"{path}/{bin_['id']}", {"name": "Old bin"}, bin_["version"]).json()
    bin_ = admin.post(f"{path}/{bin_['id']}:deactivate", version=bin_["version"]).json()
    assert bin_["is_active"] is False


def test_deactivate_reactivate_and_delete_rules(admin: Client, world: World) -> None:
    wh = admin.warehouse(_site(world, "S1"))
    path = f"/warehouses/{wh['id']}/locations"
    zone = admin.location(wh, "zone", "A")
    bin_ = admin.location(wh, "bin", "01", zone)
    r = admin.post(f"{path}/{zone['id']}:deactivate", version=zone["version"])
    assert r.status_code == 409  # active child
    bin_ = admin.post(f"{path}/{bin_['id']}:deactivate", version=bin_["version"]).json()
    zone = admin.post(f"{path}/{zone['id']}:deactivate", version=zone["version"]).json()
    r = admin.post(f"{path}/{bin_['id']}:reactivate", version=bin_["version"])
    assert r.status_code == 409  # parent inactive
    r = admin.post(path, {"level": "bin", "code": "02", "parent_id": zone["id"]})
    assert r.status_code == 400  # no new children under an inactive parent
    assert admin.get(path, is_active="false").json()["data"][0]["is_active"] is False
    zone = admin.post(f"{path}/{zone['id']}:reactivate", version=zone["version"]).json()
    bin_ = admin.post(f"{path}/{bin_['id']}:reactivate", version=bin_["version"]).json()
    assert bin_["is_active"] is True
    assert admin.delete(f"{path}/{zone['id']}", zone["version"]).status_code == 409  # has child
    assert admin.delete(f"{path}/{bin_['id']}").status_code == 428
    assert admin.delete(f"{path}/{bin_['id']}", bin_["version"]).status_code == 204
    assert admin.get(f"{path}/{bin_['id']}").status_code == 404
    receiving = _loc(admin, wh, wh["default_receiving_location"]["id"])
    rid = receiving["id"]
    for r in (
        admin.post(f"{path}/{rid}:deactivate", version=receiving["version"]),
        admin.delete(f"{path}/{rid}", receiving["version"]),
        admin.patch(f"{path}/{rid}", {"code": "RCV"}, receiving["version"]),
        admin.patch(f"{path}/{rid}", {"is_stockable": False}, receiving["version"]),
    ):
        assert r.status_code == 409, r.text
    renamed = admin.patch(f"{path}/{rid}", {"name": "Dock 1"}, receiving["version"])
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Dock 1"


def test_bulk_create_is_all_or_nothing(admin: Client, world: World) -> None:
    wh = admin.warehouse(_site(world, "S1"))
    rack = admin.location(wh, "rack", "R1")
    path = f"/warehouses/{wh['id']}/locations:bulk-create"
    body = {"parent_id": rack["id"], "prefix": "B", "start": 1, "end": 40, "width": 2}
    r = admin.post(path, body, **{"Idempotency-Key": f"bulk-{_u()}"})
    assert r.status_code == 201, r.text
    created = r.json()["data"]
    assert len(created) == 40
    assert created[0]["code"] == "B01"
    assert created[-1]["code"] == "B40"
    assert created[0]["full_path_code"] == f"{wh['code']}-R1-B01"
    r = admin.post(path, body | {"start": 35, "end": 45})
    assert r.status_code == 409
    assert "B35" in r.json()["errors"][0]["message"]
    assert (
        len(
            admin.get(f"/warehouses/{wh['id']}/locations", parent_id=rack["id"], limit=200).json()[
                "data"
            ]
        )
        == 40
    )
    for bad in ({"start": 1, "end": 201}, {"start": 5, "end": 4}, {"level": "zone"}):
        r = admin.post(path, body | bad)
        assert r.status_code == 400, bad
    key = f"bulk-{_u()}"
    again = body | {"start": 41, "end": 42}
    first = admin.post(path, again, **{"Idempotency-Key": key})
    replay = admin.post(path, again, **{"Idempotency-Key": key})
    assert first.status_code == replay.status_code == 201
    assert replay.headers["Idempotent-Replayed"] == "true"
    assert replay.json() == first.json()


# ---------------------------------------------------------------- access and isolation


def test_scoped_readers_see_only_their_warehouses(
    api: TestClient, tokens: TokenFactory, admin: Client, world: World
) -> None:
    in_le1 = admin.warehouse(_site(world, "S1"))
    in_le2 = admin.warehouse(_site(world, "S2"))
    le_buyer = _client(api, tokens, world.a, "le_buyer")
    listed = [w["id"] for w in le_buyer.get("/warehouses", limit=200).json()["data"]]
    assert in_le1["id"] in listed
    assert in_le2["id"] not in listed
    assert le_buyer.get(f"/warehouses/{in_le2['id']}").status_code == 404
    assert le_buyer.get(f"/warehouses/{in_le2['id']}/locations").status_code == 404
    assert le_buyer.get(f"/warehouses/{in_le1['id']}/locations").status_code == 200
    r = le_buyer.post(f"/warehouses/{in_le1['id']}/locations", {"level": "bin", "code": "X"})
    assert r.status_code == 403  # can read, cannot manage
    r = le_buyer.post("/warehouses", {"site_id": _site(world, "S1"), "code": "NOPE", "name": "x"})
    assert r.status_code == 403
    auditor = _client(api, tokens, world.a, "auditor")
    assert auditor.get(f"/warehouses/{in_le2['id']}").status_code == 200
    assert auditor.patch(f"/warehouses/{in_le2['id']}", {"name": "x"}, 1).status_code == 403


def test_site_admin_manages_only_its_site(
    api: TestClient, tokens: TokenFactory, admin: Client, world: World
) -> None:
    site_admin = _client(api, tokens, world.a, "site_admin")
    own = site_admin.warehouse(_site(world, "S1"))
    assert site_admin.location(own, "bin", "B1")["code"] == "B1"
    r = site_admin.post("/warehouses", {"site_id": _site(world, "S2"), "code": "NO", "name": "x"})
    assert r.status_code == 400
    assert _codes(r) == [("site_id", "NOT_FOUND")]
    foreign = admin.warehouse(_site(world, "S2"))
    assert site_admin.get(f"/warehouses/{foreign['id']}").status_code == 404
    r = site_admin.post(f"/warehouses/{foreign['id']}/locations", {"level": "bin", "code": "X"})
    assert r.status_code == 404


def test_warehouse_scoped_role_assignment(
    api: TestClient, tokens: TokenFactory, admin: Client, world: World
) -> None:
    mine = admin.warehouse(_site(world, "S1"))
    other = admin.warehouse(_site(world, "S1"))
    op_member = str(world.a.members["op"][1])
    grant = {"role": "warehouse_operator", "scope_type": "warehouse", "scope_id": mine["id"]}
    r = admin.post(f"/users/{op_member}/role-assignments", grant)
    assert r.status_code == 201, r.text
    assignment = r.json()
    op = _client(api, tokens, world.a, "op")
    assert [w["id"] for w in op.get("/warehouses", limit=200).json()["data"]] == [mine["id"]]
    assert op.get(f"/warehouses/{other['id']}").status_code == 404
    assert op.get(f"/warehouses/{mine['id']}/locations").status_code == 200
    r = op.post(f"/warehouses/{mine['id']}/locations", {"level": "bin", "code": "X"})
    assert r.status_code == 403  # operators read; tenant admins manage locations
    access = admin.get(f"/warehouses/{mine['id']}/access").json()["data"]
    holders = {(a["display_name"], a["role"], a["scope"]["type"]) for a in access}
    assert ("op", "warehouse_operator", "warehouse") in holders
    assert ("admin", "tenant_admin", "tenant") in holders
    assert ("site_admin", "tenant_admin", "site") in holders
    assert not any(
        a["display_name"] == "op"
        for a in admin.get(f"/warehouses/{other['id']}/access").json()["data"]
    )
    # unknown, other-tenant and archived warehouses cannot be granted
    b_admin = _client(api, tokens, world.b, "admin")
    b_wh = b_admin.warehouse(str(world.b.site["S1"]))
    for scope_id in (str(uuid.uuid4()), b_wh["id"]):
        r = admin.post(f"/users/{op_member}/role-assignments", grant | {"scope_id": scope_id})
        assert r.status_code == 400
        assert _codes(r) == [("scope_id", "NOT_FOUND")]
    gone = admin.post(f"/warehouses/{other['id']}:archive", version=other["version"]).json()
    r = admin.post(f"/users/{op_member}/role-assignments", grant | {"scope_id": gone["id"]})
    assert r.status_code == 400
    # a site admin of another site cannot remove the grant
    site_admin = _client(api, tokens, world.a, "site_admin")
    foreign = admin.warehouse(_site(world, "S2"))
    r = admin.post(f"/users/{op_member}/role-assignments", grant | {"scope_id": foreign["id"]})
    r = site_admin.delete(f"/users/{op_member}/role-assignments/{r.json()['id']}")
    assert r.status_code == 403
    assert (
        admin.delete(f"/users/{op_member}/role-assignments/{assignment['id']}").status_code == 204
    )
    assert op.get(f"/warehouses/{mine['id']}").status_code == 404


def test_tenant_isolation(
    api: TestClient, tokens: TokenFactory, admin: Client, world: World
) -> None:
    wh = admin.warehouse(_site(world, "S1"))
    loc = admin.location(wh, "bin", "B1")
    other = _client(api, tokens, world.b, "admin")
    assert other.get(f"/warehouses/{wh['id']}").status_code == 404
    assert other.get(f"/warehouses/{wh['id']}/locations").status_code == 404
    assert other.get(f"/warehouses/{wh['id']}/locations/{loc['id']}").status_code == 404
    assert other.patch(f"/warehouses/{wh['id']}", {"name": "x"}, 1).status_code == 404
    r = other.post(f"/warehouses/{wh['id']}/locations", {"level": "bin", "code": "X"})
    assert r.status_code == 404
    assert other.get(f"/warehouses/{wh['id']}/access").status_code == 404
    assert wh["id"] not in [w["id"] for w in other.get("/warehouses", limit=200).json()["data"]]
    # B cannot use A's site, and the same warehouse code is free in B
    r = other.post("/warehouses", {"site_id": _site(world, "S1"), "code": "XX", "name": "x"})
    assert r.status_code == 400
    assert other.warehouse(str(world.b.site["S1"]), wh["code"])["code"] == wh["code"]
    # B's location ids are not valid parents in A's warehouse
    b_wh = other.warehouse(str(world.b.site["S1"]))
    b_loc = other.location(b_wh, "zone", "Z")
    r = admin.post(
        f"/warehouses/{wh['id']}/locations", {"level": "bin", "code": "Q", "parent_id": b_loc["id"]}
    )
    assert r.status_code == 400


def test_row_level_security_hides_other_tenants(admin: Client, world: World) -> None:
    wh = admin.warehouse(_site(world, "S1"))
    rows = _sql(
        world.migrator_url,
        "SELECT relname FROM pg_class WHERE relrowsecurity "
        "AND relname IN ('warehouse', 'location')",
    )
    assert sorted(r[0] for r in rows) == ["location", "warehouse"]
    with psycopg.connect(_libpq(world.app_url)) as conn:
        conn.execute("SELECT set_config('app.tenant_id', %s, false)", (str(world.b.id),))
        seen = conn.execute(
            "SELECT count(*) FROM location WHERE warehouse_id = %s", (wh["id"],)
        ).fetchone()
        assert seen == (0,)


# ---------------------------------------------------------------- audit and events


def test_changes_are_audited_and_emit_events(admin: Client, world: World) -> None:
    wh = admin.warehouse(_site(world, "S1"))
    loc = admin.location(wh, "bin", "B1")
    wh = admin.patch(f"/warehouses/{wh['id']}", {"timezone": "Europe/Berlin"}, wh["version"]).json()
    path = f"/warehouses/{wh['id']}/locations/{loc['id']}"
    loc = admin.post(f"{path}:deactivate", version=loc["version"]).json()
    wh = admin.post(f"/warehouses/{wh['id']}:deactivate", version=wh["version"]).json()
    audit = _sql(
        world.migrator_url,
        "SELECT action FROM audit_event WHERE resource_id IN (%s, %s) ORDER BY id",
        wh["id"],
        loc["id"],
    )
    assert [a[0] for a in audit] == [
        "warehouse.created",
        "location.created",
        "warehouse.updated",
        "location.deactivated",
        "warehouse.status_changed",
    ]
    events = _sql(
        world.migrator_url,
        "SELECT event_type, payload FROM outbox_event WHERE aggregate_id IN (%s, %s) ORDER BY id",
        wh["id"],
        loc["id"],
    )
    assert [e[0] for e in events] == [
        "warehouse.created",
        "warehouse.updated",
        "location.deactivated",
        "warehouse.status_changed",
    ]
    for event_type, payload in events:
        schema = json.loads((SCHEMAS / f"{event_type}.v1.json").read_text())
        assert set(schema["required"]) <= set(payload) <= set(schema["properties"]), payload
    assert events[1][1]["changed_fields"] == ["timezone"]
