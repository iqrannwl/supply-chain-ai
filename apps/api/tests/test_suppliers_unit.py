"""Supplier rules that need no database: identifier fields, request models and event schemas."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from scai.platform import outbox
from scai.suppliers import identifiers as ids
from scai.suppliers.schemas import (
    ContactCreate,
    IdentifierFields,
    SupplierCreate,
    SupplierProductCreate,
)
from scai.suppliers.service import REGISTRY_NAMES, TRANSITIONS

VAT = ids.IdentifierField(
    key="vat",
    label="VAT number",
    required=True,
    pattern="[A-Z]{2}[0-9]{9}",
    countries=["GB"],
    duplicate_check=True,
)
REG = ids.IdentifierField(key="reg_no", label="Registration number")


def test_required_fields_apply_only_to_their_countries_and_only_when_complete() -> None:
    assert ids.validate([VAT, REG], "GB", {}, complete=False) == ({}, {})
    assert ids.validate([VAT, REG], "GB", {}, complete=True)[1] == {"vat": "VAT number is required"}
    assert ids.validate([VAT, REG], "US", {}, complete=True) == ({}, {})


@pytest.mark.parametrize(
    ("country", "values", "error_key"),
    [
        ("GB", {"vat": "GB12"}, "vat"),  # pattern is a full match
        ("US", {"vat": "GB123456789"}, "vat"),  # not for this country
        ("GB", {"nope": "1"}, "nope"),  # not configured
        ("GB", {"reg_no": 5}, "reg_no"),  # not a string
        ("GB", {"reg_no": "x" * 101}, "reg_no"),
    ],
)
def test_invalid_identifier_values(country: str, values: dict[str, object], error_key: str) -> None:
    _, errors = ids.validate([VAT, REG], country, values, complete=False)
    assert list(errors) == [error_key]


def test_values_are_trimmed_and_empty_values_dropped() -> None:
    clean, errors = ids.validate(
        [VAT, REG], "GB", {"vat": " GB123456789 ", "reg_no": ""}, complete=True
    )
    assert (clean, errors) == ({"vat": "GB123456789"}, {})


def test_duplicate_index_uses_normalised_values_of_checked_fields_only() -> None:
    assert ids.normalise("gb 123-456.789") == "GB123456789"
    index = ids.index([VAT, REG], {"vat": "gb 123 456 789", "reg_no": "R-1"})
    assert index == ["vat:GB123456789"]


def test_identifier_field_definitions_are_validated() -> None:
    with pytest.raises(ValidationError):
        IdentifierFields.model_validate({"fields": [{"key": "a", "label": "A", "pattern": "(x"}]})
    with pytest.raises(ValidationError):
        IdentifierFields.model_validate(
            {"fields": [{"key": "a", "label": "A"}, {"key": "a", "label": "B"}]}
        )
    with pytest.raises(ValidationError):
        IdentifierFields.model_validate(
            {"fields": [{"key": "a", "label": "A", "countries": ["gb"]}]}
        )


def test_requests_refuse_tenant_ids_floats_and_bad_contacts() -> None:
    base = {"code": "S1", "legal_name": "S", "default_currency": "USD"}
    SupplierCreate.model_validate(base)
    with pytest.raises(ValidationError):
        SupplierCreate.model_validate(base | {"tenant_id": "x"})
    product = {"product_id": "0" * 8 + "-0000-0000-0000-" + "0" * 12, "supplier_sku": "A"}
    product |= {"purchase_uom_id": product["product_id"]}
    with pytest.raises(ValidationError):
        SupplierProductCreate.model_validate(product | {"pack_size": 1.5})
    with pytest.raises(ValidationError):
        SupplierProductCreate.model_validate(product | {"pack_size": "0"})
    assert SupplierProductCreate.model_validate(product).pack_size == 1
    with pytest.raises(ValidationError):
        ContactCreate.model_validate({"name": "A", "email": "not-an-email"})


def test_lifecycle_matches_sm_supplier() -> None:
    edges = {
        (sorted(t.allowed_from)[0] if len(t.allowed_from) == 1 else "*", t.to, a)
        for a, t in TRANSITIONS.items()
    }
    assert ("draft", "pending_approval", "submit") in edges
    assert ("pending_approval", "approved", "approve") in edges
    assert ("rejected", "draft", "revise") in edges
    assert {a for a, t in TRANSITIONS.items() if t.reason_required} == {"reject", "suspend"}
    assert "archived" not in TRANSITIONS["archive"].allowed_from


def test_supplier_events_are_registered_with_minimal_payloads() -> None:
    for name in REGISTRY_NAMES:
        schema = outbox.REGISTRY[name].schema()
        assert schema["additionalProperties"] is False
        assert "supplier_id" in schema["required"]
        # no personal or commercial details in events
        assert not {"legal_name", "notes", "contacts", "identifiers"} & set(schema["properties"])
    folder = Path(__file__).parents[1] / "src" / "scai" / "suppliers" / "events" / "schemas"
    for path in folder.glob("*.json"):
        json.loads(path.read_text())
