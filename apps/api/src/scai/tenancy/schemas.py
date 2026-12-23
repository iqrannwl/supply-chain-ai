"""Request and response models. Requests forbid unknown fields, so a body that carries
``tenant_id`` (or any other unexpected field) is rejected with 400 UNKNOWN_FIELD."""

import uuid
import zoneinfo
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from scai.platform.pagination import PageInfo

Code = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._/-]{1,64}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
JsonObject = Annotated[dict[str, Any], Field(max_length=50)]


def _valid_timezone(value: str) -> str:
    try:
        zoneinfo.ZoneInfo(value)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        raise ValueError("must be an IANA timezone such as Europe/Berlin") from None
    return value


Timezone = Annotated[str, StringConstraints(max_length=64), AfterValidator(_valid_timezone)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Resource(BaseModel):
    id: uuid.UUID
    status: Literal["active", "archived"]
    version: int
    created_at: datetime
    updated_at: datetime


class TenantOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    status: str
    default_currency: str
    default_timezone: str
    require_mfa: bool


class TenantSettingsOut(BaseModel):
    require_mfa: bool
    audit_retention_days: int = Field(description="Audit events older than this are purged")
    version: int
    updated_at: datetime


class TenantSettingsUpdate(_Request):
    """Settings a tenant admin may change. More settings join as their modules are built."""

    audit_retention_days: Annotated[int, Field(ge=365, le=36500)] | None = None


class LegalEntityCreate(_Request):
    code: Code
    name: Name
    base_currency: Currency
    registration_fields: JsonObject = Field(default_factory=dict)


class LegalEntityUpdate(_Request):
    """JSON Merge Patch. ``code`` and ``base_currency`` are fixed after creation."""

    name: Name | None = None
    registration_fields: JsonObject | None = None


class LegalEntityOut(_Resource):
    code: str
    name: str
    base_currency: str
    registration_fields: dict[str, Any]


class LegalEntityPage(BaseModel):
    data: list[LegalEntityOut]
    page: PageInfo


class SiteCreate(_Request):
    legal_entity_id: uuid.UUID
    code: Code
    name: Name
    timezone: Timezone
    address: JsonObject = Field(default_factory=dict)


class SiteUpdate(_Request):
    """JSON Merge Patch. ``legal_entity_id`` and ``code`` are fixed after creation."""

    name: Name | None = None
    timezone: Timezone | None = None
    address: JsonObject | None = None


class SiteOut(_Resource):
    legal_entity_id: uuid.UUID
    code: str
    name: str
    timezone: str
    address: dict[str, Any]


class SitePage(BaseModel):
    data: list[SiteOut]
    page: PageInfo
