"""Catalog request and response models. Requests forbid unknown fields; decimals travel as
strings; ``tenant_id`` is never accepted from the client."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from scai.catalog.attributes import AttributeDef
from scai.catalog.quantities import DecimalStr, decimal_places
from scai.platform.pagination import PageInfo

Code = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._/-]{1,64}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ProductName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Purpose = Literal["stock", "purchase", "sales"]
ProductStatus = Literal["active", "inactive", "archived"]
BarcodeType = Literal["ean13", "upc", "gtin14", "code128", "internal"]


def _places(limit: int, integer_digits: int) -> Any:
    def check(value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("must be a finite number")
        if decimal_places(value) > limit:
            raise ValueError(f"at most {limit} decimal places")
        if abs(value) >= Decimal(10) ** integer_digits:
            raise ValueError(f"at most {integer_digits} digits before the decimal point")
        return value

    return AfterValidator(check)


Factor = Annotated[DecimalStr, _places(10, 10), Field(gt=0)]
Money = Annotated[DecimalStr, _places(6, 14), Field(ge=0)]
Quantity = Annotated[DecimalStr, _places(6, 14)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Resource(BaseModel):
    id: uuid.UUID
    version: int
    created_at: datetime
    updated_at: datetime


# ---- units of measure ----


class UomCreate(_Request):
    code: Code
    name: Name
    decimal_places: int = Field(ge=0, le=6)


class UomUpdate(_Request):
    name: Name | None = None
    decimal_places: int | None = Field(default=None, ge=0, le=6)


class UomOut(_Resource):
    code: str
    name: str
    decimal_places: int
    status: Literal["active", "archived"]


class UomPage(BaseModel):
    data: list[UomOut]
    page: PageInfo


# ---- categories ----


class CategoryCreate(_Request):
    code: Code
    name: Name
    parent_id: uuid.UUID | None = None
    attribute_schema: list[AttributeDef] = Field(default_factory=list, max_length=50)


class CategoryUpdate(_Request):
    """``parent_id: null`` moves the category to the top level; omit it to keep the parent."""

    name: Name | None = None
    parent_id: uuid.UUID | None = None
    attribute_schema: list[AttributeDef] | None = Field(default=None, max_length=50)


class CategoryOut(_Resource):
    code: str
    name: str
    parent_id: uuid.UUID | None
    depth: int
    attribute_schema: list[AttributeDef]
    status: Literal["active", "archived"]


class CategoryDetail(CategoryOut):
    effective_attribute_schema: list[AttributeDef] = Field(
        description="Inherited attributes first, then this category's own"
    )


class CategoryPage(BaseModel):
    data: list[CategoryOut]
    page: PageInfo


# ---- products ----


class ProductCreate(_Request):
    sku: Code
    name: ProductName
    description: Annotated[str, StringConstraints(max_length=4000)] | None = None
    category_id: uuid.UUID
    base_uom_id: uuid.UUID
    attributes: dict[str, Any] = Field(default_factory=dict, max_length=50)
    standard_cost: Money | None = None
    standard_cost_currency: Currency | None = None
    external_ref: Annotated[str, StringConstraints(max_length=200)] | None = None
    status: Literal["active", "inactive"] = "active"


class ProductUpdate(_Request):
    """Omitted fields are kept; ``null`` clears description, cost and external_ref."""

    name: ProductName | None = None
    description: Annotated[str, StringConstraints(max_length=4000)] | None = None
    category_id: uuid.UUID | None = None
    base_uom_id: uuid.UUID | None = None
    attributes: dict[str, Any] | None = Field(default=None, max_length=50)
    standard_cost: Money | None = None
    standard_cost_currency: Currency | None = None
    external_ref: Annotated[str, StringConstraints(max_length=200)] | None = None


class Ref(BaseModel):
    id: uuid.UUID
    code: str
    name: str


class ProductSummary(_Resource):
    sku: str
    name: str
    status: ProductStatus
    category: Ref
    base_uom: Ref


class ProductUomOut(_Resource):
    uom: Ref
    factor_to_base: DecimalStr
    is_base: bool
    purpose: list[Purpose]
    locked: bool


class BarcodeOut(_Resource):
    barcode: str
    barcode_type: BarcodeType
    product_uom_id: uuid.UUID | None


class ProductOut(ProductSummary):
    description: str | None
    attributes: dict[str, Any]
    standard_cost: DecimalStr | None
    standard_cost_currency: str | None
    external_ref: str | None
    uoms: list[ProductUomOut]
    barcodes: list[BarcodeOut]


class ProductPage(BaseModel):
    data: list[ProductSummary]
    page: PageInfo


def _all_purposes() -> list[Purpose]:
    return ["stock", "purchase", "sales"]


class ProductUomCreate(_Request):
    uom_id: uuid.UUID
    factor_to_base: Factor
    purpose: list[Purpose] = Field(default_factory=_all_purposes, min_length=1, max_length=3)


class ProductUomUpdate(_Request):
    factor_to_base: Factor | None = None
    purpose: list[Purpose] | None = Field(default=None, min_length=1, max_length=3)


class BarcodeCreate(_Request):
    barcode: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._/-]{1,64}$")]
    barcode_type: BarcodeType
    product_uom_id: uuid.UUID | None = None


class ConvertRequest(_Request):
    quantity: Quantity
    from_uom_id: uuid.UUID
    to_uom_id: uuid.UUID


class ConvertResult(BaseModel):
    quantity: DecimalStr = Field(description="In the target unit")
    uom_id: uuid.UUID
    base_quantity: DecimalStr = Field(description="In the product's base unit")
    base_uom_id: uuid.UUID
    exact: bool = Field(description="False when the result was cut at 20 decimal places")
    fits_target_precision: bool = Field(
        description="True when the result is exact and within the target unit's decimal places"
    )
