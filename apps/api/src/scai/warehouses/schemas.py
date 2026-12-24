"""Warehouse and location request and response models. Requests forbid unknown fields;
``tenant_id`` is never accepted from the client."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from scai.platform.pagination import PageInfo
from scai.tenancy.schemas import Timezone

WarehouseStatus = Literal["active", "inactive", "archived"]
Level = Literal["zone", "aisle", "rack", "bin"]
SystemType = Literal["receiving", "quarantine", "transit"]

# ``-`` joins path segments (CHI1-A-03-R2-B05), so neither kind of code may contain it.
WarehouseCode = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._]{1,32}$")]
LocationCode = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._]{1,32}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]

AttributeKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
AttributeText = Annotated[str, StringConstraints(max_length=200)]
AttributeNumber = Annotated[int, Field(ge=-(10**12), le=10**12)]
# Text, whole number or yes/no. Decimal values travel as text, never as floats.
AttributeValue = bool | AttributeNumber | AttributeText
Attributes = Annotated[
    dict[AttributeKey, AttributeValue],
    Field(max_length=30, description="Up to 30 key/value pairs; values are text, integer or bool"),
]

MAX_BULK = 200


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Resource(BaseModel):
    id: uuid.UUID
    version: int
    created_at: datetime
    updated_at: datetime


class Ref(BaseModel):
    id: uuid.UUID
    code: str
    name: str


class LocationRef(BaseModel):
    id: uuid.UUID
    code: str
    full_path_code: str


# ---- warehouses ----


class WarehouseCreate(_Request):
    site_id: uuid.UUID
    code: WarehouseCode = Field(description="Unique in the tenant; cannot change later")
    name: Name
    timezone: Timezone | None = Field(default=None, description="Defaults to the site's timezone")


class WarehouseUpdate(_Request):
    name: Name | None = None
    timezone: Timezone | None = None


class WarehouseOut(_Resource):
    code: str
    name: str
    timezone: str
    status: WarehouseStatus
    site: Ref
    legal_entity_id: uuid.UUID
    default_receiving_location: LocationRef | None
    default_quarantine_location: LocationRef | None
    transit_location: LocationRef | None


class WarehousePage(BaseModel):
    data: list[WarehouseOut]
    page: PageInfo


# ---- locations ----


class _LocationFields(_Request):
    name: Name | None = None
    is_stockable: bool | None = Field(
        default=None, description="Whether stock may be posted here; defaults to true for bins"
    )
    attributes: Attributes = Field(default_factory=dict)


class LocationCreate(_LocationFields):
    parent_id: uuid.UUID | None = Field(default=None, description="Omit for a top-level location")
    level: Level
    code: LocationCode = Field(description="Unique among the parent's children")


class LocationBulkCreate(_Request):
    """Creates ``prefix + number`` for every number from ``start`` to ``end``, zero-padded to
    ``width`` digits: prefix ``B``, 1..40, width 2 gives B01..B40. All or nothing."""

    parent_id: uuid.UUID | None = None
    level: Level = "bin"
    prefix: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._]{0,16}$")] = ""
    start: int = Field(ge=0, le=99999)
    end: int = Field(ge=0, le=99999)
    width: int = Field(default=2, ge=1, le=5)
    is_stockable: bool | None = None
    attributes: Attributes = Field(default_factory=dict)

    @model_validator(mode="after")
    def _range(self) -> "LocationBulkCreate":
        if self.end < self.start:
            raise ValueError("end must not be below start")
        if self.end - self.start + 1 > MAX_BULK:
            raise ValueError(f"at most {MAX_BULK} locations per request")
        if len(self.prefix) + max(self.width, len(str(self.end))) > 32:
            raise ValueError("generated codes would be longer than 32 characters")
        return self

    def codes(self) -> list[str]:
        return [f"{self.prefix}{n:0{self.width}d}" for n in range(self.start, self.end + 1)]


class LocationUpdate(_Request):
    """``code`` and ``parent_id`` (send null to move to the top level) can change only while
    no inventory has used the location or anything below it."""

    code: LocationCode | None = None
    parent_id: uuid.UUID | None = None
    name: Name | None = None
    is_stockable: bool | None = None
    attributes: Attributes | None = None


class LocationOut(_Resource):
    warehouse_id: uuid.UUID
    parent_id: uuid.UUID | None
    level: Level
    code: str
    full_path_code: str
    name: str | None
    system_type: SystemType | None
    is_stockable: bool
    is_active: bool
    attributes: dict[str, AttributeValue]
    referenced_at: datetime | None = Field(
        description="When inventory first used this location; it can no longer be deleted, "
        "renamed or moved"
    )
    child_count: int


class LocationPage(BaseModel):
    data: list[LocationOut]
    page: PageInfo


class LocationBulkResult(BaseModel):
    data: list[LocationOut]
