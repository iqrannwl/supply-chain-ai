"""Catalog unit tests: exact conversion, attribute validation, barcode check digits, cursors and
event payload schemas. No database."""

import json
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError
from scai.catalog import attributes as attrs
from scai.catalog.attributes import AttributeDef
from scai.catalog.products import REGISTRY_NAMES, gs1_check_digit_ok
from scai.catalog.quantities import convert, decimal_places
from scai.catalog.schemas import ConvertRequest, ProductCreate, ProductUomCreate
from scai.platform import outbox
from scai.platform.pagination import decode_keyset, encode_keyset
from scai.shared.errors import ApiError

D = Decimal


# ---------------------------------------------------------------- conversion


def test_conversion_through_the_base_unit_is_exact() -> None:
    # 3 cases of 12 → 36 each; 36 each → 3 cases
    assert convert(D(3), D(12), D(1), 0).quantity == D(36)
    back = convert(D(36), D(1), D(12), 0)
    assert back.quantity == D(3)
    assert back.exact
    assert back.fits_target_precision


def test_conversion_reports_results_the_target_cannot_hold() -> None:
    half = convert(D(6), D(1), D(12), 0)
    assert half.quantity == D("0.5")
    assert half.exact
    assert not half.fits_target_precision


def test_non_terminating_conversion_is_marked_inexact() -> None:
    third = convert(D(1), D(1), D(3), 6)
    assert not third.exact
    assert not third.fits_target_precision
    assert decimal_places(third.quantity) == 20


def test_conversion_keeps_many_decimals_without_floats() -> None:
    # 1.5 kg in grams (factor 0.001) → 1500 g
    grams = convert(D("1.5"), D(1), D("0.001"), 0)
    assert grams.quantity == D(1500)
    assert grams.base_quantity == D("1.5")


@pytest.mark.parametrize(("value", "places"), [("1", 0), ("1.50", 1), ("0.000001", 6), ("100", 0)])
def test_decimal_places(value: str, places: int) -> None:
    assert decimal_places(D(value)) == places


# ---------------------------------------------------------------- request validation


def test_quantities_reject_json_floats() -> None:
    with pytest.raises(ValidationError):
        ConvertRequest.model_validate(
            {"quantity": 1.5, "from_uom_id": str(uuid.uuid4()), "to_uom_id": str(uuid.uuid4())}
        )
    ok = ConvertRequest.model_validate(
        {"quantity": "1.5", "from_uom_id": str(uuid.uuid4()), "to_uom_id": str(uuid.uuid4())}
    )
    assert ok.quantity == D("1.5")


@pytest.mark.parametrize("factor", ["0", "-1", "0.00000000001", "12345678901"])
def test_unit_factor_bounds(factor: str) -> None:
    with pytest.raises(ValidationError):
        ProductUomCreate.model_validate({"uom_id": str(uuid.uuid4()), "factor_to_base": factor})


@pytest.mark.parametrize("sku", ["", "has space", "a" * 65, "semi;colon"])
def test_sku_format(sku: str) -> None:
    with pytest.raises(ValidationError):
        ProductCreate.model_validate(
            {
                "sku": sku,
                "name": "x",
                "category_id": str(uuid.uuid4()),
                "base_uom_id": str(uuid.uuid4()),
            }
        )


def test_tenant_id_is_never_accepted() -> None:
    with pytest.raises(ValidationError):
        ProductCreate.model_validate(
            {
                "sku": "A",
                "name": "x",
                "category_id": str(uuid.uuid4()),
                "base_uom_id": str(uuid.uuid4()),
                "tenant_id": str(uuid.uuid4()),
            }
        )


# ---------------------------------------------------------------- attributes

SCHEMA = TypeAdapter(list[AttributeDef]).validate_python(
    [
        {"key": "bore_mm", "label": "Bore", "type": "number", "required": True},
        {"key": "material", "label": "Material", "type": "enum", "options": ["steel", "ceramic"]},
        {"key": "sealed", "label": "Sealed", "type": "boolean"},
        {"key": "note", "label": "Note", "type": "text"},
    ]
)


def test_valid_attributes_are_normalised() -> None:
    clean, errors = attrs.validate(
        SCHEMA, {"bore_mm": "20.50", "material": "steel", "sealed": False}
    )
    assert errors == {}
    assert clean == {"bore_mm": "20.5", "material": "steel", "sealed": False}


def test_attribute_errors_name_each_field() -> None:
    _, errors = attrs.validate(
        SCHEMA, {"material": "wood", "sealed": "yes", "note": 5, "colour": "red"}
    )
    assert set(errors) == {"bore_mm", "material", "sealed", "note", "colour"}


def test_number_attributes_reject_nan_and_infinity() -> None:
    for value in ("NaN", "Infinity"):
        _, errors = attrs.validate(SCHEMA, {"bore_mm": value})
        assert "bore_mm" in errors


def test_inherited_keys_cannot_be_redefined() -> None:
    with pytest.raises(ValueError, match="already defined"):
        attrs.merge(SCHEMA, [AttributeDef(key="sealed", label="S", type="text")])


def test_enum_needs_unique_options_and_others_none() -> None:
    with pytest.raises(ValidationError):
        AttributeDef(key="k", label="K", type="enum")
    with pytest.raises(ValidationError):
        AttributeDef(key="k", label="K", type="enum", options=["a", "a"])
    with pytest.raises(ValidationError):
        AttributeDef(key="k", label="K", type="text", options=["a"])


def test_duplicate_own_keys_are_reported() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        attrs.check_unique([AttributeDef(key="a", label="A", type="text")] * 2)


# ---------------------------------------------------------------- barcodes


@pytest.mark.parametrize(
    ("code", "ok"),
    [
        ("4006381333931", True),  # EAN-13
        ("4006381333932", False),
        ("036000291452", True),  # UPC-A
        ("10614141000415", True),  # GTIN-14
    ],
)
def test_gs1_check_digit(code: str, ok: bool) -> None:
    assert gs1_check_digit_ok(code) is ok


# ---------------------------------------------------------------- cursors and events


def test_keyset_cursor_round_trip_and_tamper() -> None:
    last = uuid.uuid4()
    assert decode_keyset(encode_keyset("abc-1", last)) == ("abc-1", last)
    assert decode_keyset(None) is None
    with pytest.raises(ApiError):
        decode_keyset("garbage")


def test_product_events_are_registered_with_valid_schemas() -> None:
    for name in REGISTRY_NAMES:
        event = outbox.REGISTRY[name]
        schema = event.schema()
        assert schema["title"] == f"{name} v{event.version}"
        assert schema["additionalProperties"] is False
        assert "product_id" in schema["required"]
        # no price or personal data in the payload (events §4)
        assert not {"standard_cost", "name", "description"} & set(schema["properties"])


def test_schema_files_are_json() -> None:
    folder = Path(__file__).parents[1] / "src" / "scai" / "catalog" / "events" / "schemas"
    files = sorted(folder.glob("*.json"))
    assert len(files) == 3
    for f in files:
        json.loads(f.read_text())
