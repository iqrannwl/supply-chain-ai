"""Exact decimal quantities and unit conversion (FR-CAT-03, rule 5: never floats).

Conversion never rounds silently: the result is exact when it terminates within 20 decimal places;
otherwise it is cut to 20 places and reported as inexact. Whether the result fits the target
unit's decimal places is reported, not enforced: rounding policy for stock is Prompt 14's call.
"""

from dataclasses import dataclass
from decimal import Context, Decimal, Inexact, localcontext
from typing import Annotated, Any

from pydantic import BeforeValidator, PlainSerializer, WithJsonSchema

MAX_RESULT_PLACES = 20


def decimal_places(value: Decimal) -> int:
    exponent = value.normalize().as_tuple().exponent
    return max(0, -exponent) if isinstance(exponent, int) else 0


def _no_floats(value: Any) -> Any:
    if isinstance(value, float):
        raise ValueError('send decimal numbers as strings, for example "12.5"')
    if isinstance(value, bool):
        raise ValueError("must be a decimal number")
    return value


def _serialize(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    return "0" if text in ("-0", "") else text


# Decimal in, decimal string out. JSON numbers with a fraction are refused (they arrive as floats).
DecimalStr = Annotated[
    Decimal,
    BeforeValidator(_no_floats),
    PlainSerializer(_serialize, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": r"^-?\d+(\.\d+)?$", "examples": ["12.5"]}),
]


@dataclass(frozen=True)
class Conversion:
    quantity: Decimal
    base_quantity: Decimal
    exact: bool
    fits_target_precision: bool


def convert(
    quantity: Decimal,
    from_factor: Decimal,
    to_factor: Decimal,
    to_decimal_places: int,
) -> Conversion:
    """``quantity`` in the source unit → target unit, via the base unit (factor_to_base)."""
    base = quantity * from_factor  # exact: a product of finite decimals
    with localcontext(Context(prec=60, traps=[])) as ctx:
        ctx.clear_flags()
        raw = base / to_factor
        exact = not ctx.flags[Inexact]
    result = raw.quantize(Decimal(1).scaleb(-MAX_RESULT_PLACES)).normalize()
    if result != raw:
        exact = False
    return Conversion(
        quantity=result,
        base_quantity=base.normalize(),
        exact=exact,
        fits_target_precision=exact and decimal_places(result) <= to_decimal_places,
    )
