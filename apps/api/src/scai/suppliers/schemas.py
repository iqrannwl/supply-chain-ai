"""Supplier request and response models. Requests forbid unknown fields; decimals travel as
strings; ``tenant_id`` is never accepted from the client."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from scai.catalog.api import Code, Currency, DecimalStr, Quantity, Ref
from scai.platform.pagination import PageInfo
from scai.suppliers.identifiers import IdentifierField, check_unique_keys

SupplierStatus = Literal[
    "draft", "pending_approval", "approved", "rejected", "suspended", "archived"
]
AddressType = Literal["remit", "order", "ship_from"]
Country = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]


LegalName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
City = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Email = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[^@\s]{1,200}@[^@\s]{1,118}$")
]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9+()./ -]{3,50}$")]
Identifiers = Annotated[dict[str, str | None], Field(max_length=20)]
PositiveQuantity = Annotated[Quantity, Field(gt=0)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Resource(BaseModel):
    id: uuid.UUID
    version: int
    created_at: datetime
    updated_at: datetime


# ---- identifier field configuration ----


class IdentifierFields(_Request):
    fields: Annotated[
        list[IdentifierField], Field(max_length=20), AfterValidator(check_unique_keys)
    ]


# ---- suppliers ----


class _SupplierFields(_Request):
    trading_name: Annotated[str | None, StringConstraints(max_length=300)] = None
    country: Country | None = Field(
        default=None, description="Registration country (ISO 3166-1 alpha-2)"
    )
    identifiers: Identifiers = Field(
        default_factory=dict, description="Values for the tenant's identifier fields, by key"
    )
    payment_terms_text: Annotated[str | None, StringConstraints(max_length=500)] = None
    payment_terms_net_days: int | None = Field(default=None, ge=0, le=3650)
    incoterms: Annotated[str | None, StringConstraints(max_length=100)] = None
    notes: Annotated[str | None, StringConstraints(max_length=4000)] = None


class SupplierCreate(_SupplierFields):
    code: Code
    legal_name: LegalName
    default_currency: Currency
    acknowledge_duplicates: bool = Field(
        default=False, description="Create even though possible duplicates were reported"
    )
    duplicate_reason: Reason | None = Field(
        default=None, description="Required with acknowledge_duplicates; recorded in the audit log"
    )


class SupplierUpdate(_Request):
    legal_name: LegalName | None = None
    trading_name: Annotated[str | None, StringConstraints(max_length=300)] = None
    country: Country | None = None
    identifiers: Identifiers | None = None
    default_currency: Currency | None = None
    payment_terms_text: Annotated[str | None, StringConstraints(max_length=500)] = None
    payment_terms_net_days: int | None = Field(default=None, ge=0, le=3650)
    incoterms: Annotated[str | None, StringConstraints(max_length=100)] = None
    notes: Annotated[str | None, StringConstraints(max_length=4000)] = None


class StatusChange(_Request):
    reason: Reason | None = Field(default=None, description="Required to reject and to suspend")


class DuplicateCheck(_Request):
    legal_name: LegalName
    country: Country | None = None
    identifiers: Identifiers = Field(default_factory=dict)
    exclude_id: uuid.UUID | None = None


class DuplicateCandidate(BaseModel):
    id: uuid.UUID
    code: str
    legal_name: str
    status: SupplierStatus
    reasons: list[str] = Field(
        description="`identifier:<key>` (same normalised value) or `similar_name`"
    )


class SupplierSummary(_Resource):
    code: str
    legal_name: str
    trading_name: str | None
    country: str | None
    default_currency: str
    status: SupplierStatus


class ContactOut(_Resource):
    name: str
    email: str | None
    phone: str | None
    role_title: str | None
    is_primary: bool
    status: Literal["active", "inactive"]


class AddressOut(_Resource):
    type: AddressType
    line1: str
    line2: str | None
    city: str
    region: str | None
    postal_code: str | None
    country: str
    is_default: bool


class SupplierOut(SupplierSummary):
    identifiers: dict[str, str]
    payment_terms_text: str | None
    payment_terms_net_days: int | None
    incoterms: str | None
    notes: str | None
    status_reason: str | None
    duplicate_override_reason: str | None
    submitted_by: uuid.UUID | None
    submitted_at: datetime | None
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    contacts: list[ContactOut]
    addresses: list[AddressOut]
    categories: list[Ref]


class PortalSupplierOut(SupplierSummary):
    """What a supplier user sees of its own record: no internal notes, reviewers or reasons."""

    identifiers: dict[str, str]
    payment_terms_text: str | None
    payment_terms_net_days: int | None
    incoterms: str | None
    contacts: list[ContactOut]
    addresses: list[AddressOut]


class SupplierPage(BaseModel):
    data: list[SupplierSummary]
    page: PageInfo


# ---- contacts and addresses ----


class ContactCreate(_Request):
    name: Name
    email: Email | None = None
    phone: Phone | None = None
    role_title: Annotated[str | None, StringConstraints(max_length=200)] = None
    is_primary: bool = False


class ContactUpdate(_Request):
    name: Name | None = None
    email: Email | None = None
    phone: Phone | None = None
    role_title: Annotated[str | None, StringConstraints(max_length=200)] = None
    is_primary: bool | None = None
    status: Literal["active", "inactive"] | None = None


class AddressCreate(_Request):
    type: AddressType
    line1: Name
    line2: Annotated[str | None, StringConstraints(max_length=200)] = None
    city: City
    region: Annotated[str | None, StringConstraints(max_length=100)] = None
    postal_code: Annotated[str | None, StringConstraints(max_length=20)] = None
    country: Country
    is_default: bool = False


class AddressUpdate(_Request):
    line1: Name | None = None
    line2: Annotated[str | None, StringConstraints(max_length=200)] = None
    city: City | None = None
    region: Annotated[str | None, StringConstraints(max_length=100)] = None
    postal_code: Annotated[str | None, StringConstraints(max_length=20)] = None
    country: Country | None = None
    is_default: bool | None = None


class CategoryLink(_Request):
    category_id: uuid.UUID


# ---- product cross-references ----


class SupplierProductCreate(_Request):
    product_id: uuid.UUID
    supplier_sku: Code
    purchase_uom_id: uuid.UUID
    pack_size: PositiveQuantity = Field(default=Decimal(1), description="In the purchase unit")
    moq: PositiveQuantity | None = Field(default=None, description="In the purchase unit")
    lead_time_days: int | None = Field(default=None, ge=0, le=3650)
    is_preferred: bool = False


class SupplierProductUpdate(_Request):
    supplier_sku: Code | None = None
    purchase_uom_id: uuid.UUID | None = None
    pack_size: PositiveQuantity | None = None
    moq: PositiveQuantity | None = None
    lead_time_days: int | None = Field(default=None, ge=0, le=3650)
    is_preferred: bool | None = None
    status: Literal["active", "inactive"] | None = None


class SupplierProductOut(_Resource):
    supplier: Ref
    product: Ref
    supplier_sku: str
    purchase_uom: Ref
    pack_size: DecimalStr
    moq: DecimalStr | None
    lead_time_days: int | None
    last_quoted_unit_price: DecimalStr | None
    last_quoted_currency: str | None
    last_quoted_at: datetime | None
    is_preferred: bool
    status: Literal["active", "inactive"]


# ---- scorecard ----


class ScorecardPeriod(BaseModel):
    period_start: date
    period_end: date
    on_time_delivery_pct: DecimalStr | None
    quantity_accuracy_pct: DecimalStr | None
    quote_response_rate_pct: DecimalStr | None
    avg_lead_time_variance_days: DecimalStr | None
    deliveries_count: int
    quote_requests_count: int
    computed_at: datetime
