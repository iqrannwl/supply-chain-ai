"""Warehouse rules that need no database: request validation, bulk code generation, level
ranking, path codes and the SQL scope filter."""

import uuid

import pytest
from pydantic import ValidationError
from scai.platform.security.principal import ResourceScope, Scope, ScopeFilter, ScopeType
from scai.warehouses import locations, service
from scai.warehouses.schemas import (
    LocationBulkCreate,
    LocationCreate,
    LocationUpdate,
    WarehouseCreate,
)


def test_bulk_codes_are_zero_padded_and_inclusive() -> None:
    body = LocationBulkCreate(prefix="B", start=1, end=12, width=2)
    assert body.codes()[:2] == ["B01", "B02"]
    assert body.codes()[-1] == "B12"
    assert len(body.codes()) == 12
    assert LocationBulkCreate(start=998, end=1000, width=2).codes() == ["998", "999", "1000"]


@pytest.mark.parametrize(
    "fields",
    [
        {"start": 1, "end": 201},  # more than 200
        {"start": 5, "end": 4},  # backwards
        {"prefix": "A-", "start": 1, "end": 2},  # separator in the prefix
        {"prefix": "X" * 16, "start": 1, "end": 99999, "width": 17},  # width out of range
    ],
)
def test_bulk_limits(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        LocationBulkCreate.model_validate(fields)
    longest = LocationBulkCreate(prefix="X" * 16, start=1, end=2, width=5)
    assert len(longest.codes()[0]) == 21


def test_codes_never_contain_the_path_separator() -> None:
    for bad in ("A-1", "", "x" * 33, "a b"):
        with pytest.raises(ValidationError):
            LocationCreate(level="bin", code=bad)
        with pytest.raises(ValidationError):
            WarehouseCreate(site_id=uuid.uuid4(), code=bad, name="x")
    assert LocationCreate(level="bin", code="R2.B_05").code == "R2.B_05"


def test_attributes_are_text_integers_or_flags_never_floats() -> None:
    ok = LocationCreate(level="bin", code="A", attributes={"zone": "cold", "slots": 4, "hz": True})
    assert ok.attributes == {"zone": "cold", "slots": 4, "hz": True}
    assert type(ok.attributes["slots"]) is int
    assert type(ok.attributes["hz"]) is bool
    for bad in ({"max_kg": 12.5}, {"Bad": "x"}, {"k": "x" * 201}, {f"k{n}": 1 for n in range(31)}):
        with pytest.raises(ValidationError):
            LocationCreate.model_validate({"level": "bin", "code": "A", "attributes": bad})


def test_update_distinguishes_top_level_from_unchanged_parent() -> None:
    assert "parent_id" in LocationUpdate.model_validate({"parent_id": None}).model_fields_set
    assert "parent_id" not in LocationUpdate.model_validate({"name": "x"}).model_fields_set


def test_requests_refuse_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        WarehouseCreate.model_validate(
            {"site_id": str(uuid.uuid4()), "code": "W1", "name": "x", "tenant_id": "t"}
        )


def test_level_ranking_and_paths() -> None:
    order = sorted(locations.LEVEL_RANK, key=locations.LEVEL_RANK.__getitem__)
    assert order == ["zone", "aisle", "rack", "bin"]
    assert locations.path_of("CHI1-A", "03") == "CHI1-A-03"


def test_status_transitions() -> None:
    t = service.TRANSITIONS
    assert t["deactivate"].allowed_from == {"active"}
    assert t["deactivate"].to == "inactive"
    assert t["reactivate"].allowed_from == {"inactive"}
    assert t["archive"].allowed_from == {"active", "inactive"}
    assert not t["reactivate"].blocked_by_stock
    assert t["archive"].blocked_by_stock


def test_warehouse_scope_covers_tenant_entity_site_and_itself() -> None:
    le, site, wh = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    class Row:
        id, legal_entity_id, site_id = wh, le, site

    scope = service.scope_of(Row())
    assert scope == ResourceScope(legal_entity_id=le, site_id=site, warehouse_id=wh)
    for granted in (
        Scope(ScopeType.TENANT),
        Scope(ScopeType.LEGAL_ENTITY, le),
        Scope(ScopeType.SITE, site),
        Scope(ScopeType.WAREHOUSE, wh),
    ):
        assert scope.covered_by(granted)
    assert not scope.covered_by(Scope(ScopeType.WAREHOUSE, uuid.uuid4()))
    assert not scope.covered_by(Scope(ScopeType.SITE, uuid.uuid4()))


def test_visibility_filter_sql() -> None:
    assert str(service.visible(ScopeFilter())) == "false"
    assert str(service.visible(ScopeFilter(tenant_wide=True))) == "true"
    sql = str(
        service.visible(
            ScopeFilter(
                legal_entity_ids=frozenset({uuid.uuid4()}),
                site_ids=frozenset({uuid.uuid4()}),
                warehouse_ids=frozenset({uuid.uuid4()}),
            )
        )
    )
    assert "site.legal_entity_id IN" in sql
    assert "warehouse.site_id IN" in sql
    assert "warehouse.id IN" in sql
