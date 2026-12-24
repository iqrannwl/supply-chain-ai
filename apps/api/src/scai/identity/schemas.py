"""Identity request and response models."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from scai.platform.pagination import PageInfo
from scai.platform.security.principal import ScopeType


class ScopeOut(BaseModel):
    type: ScopeType
    id: uuid.UUID | None


class RoleGrantOut(BaseModel):
    role: str
    scope: ScopeOut


class PermissionGrantOut(BaseModel):
    permission: str
    scopes: list[ScopeOut]


class MeUser(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str


class MeTenant(BaseModel):
    id: uuid.UUID
    name: str
    slug: str


class MeOut(BaseModel):
    user: MeUser
    tenant: MeTenant
    membership_id: uuid.UUID
    roles: list[RoleGrantOut]


class MePermissionsOut(BaseModel):
    """For UI gating only; the server checks every request regardless."""

    data: list[PermissionGrantOut]


class MemberOut(BaseModel):
    membership_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    display_name: str
    kind: Literal["internal", "supplier"]
    status: Literal["invited", "active", "deactivated"]
    last_login_at: datetime | None
    version: int


class MemberPage(BaseModel):
    data: list[MemberOut]
    page: PageInfo


class RoleAssignmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str
    scope_type: ScopeType
    scope_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _scope_shape(self) -> "RoleAssignmentCreate":
        if (self.scope_type == ScopeType.TENANT) != (self.scope_id is None):
            raise ValueError("scope_id is required unless scope_type is 'tenant'")
        return self


class RoleAssignmentOut(BaseModel):
    id: uuid.UUID
    membership_id: uuid.UUID
    role: str
    scope: ScopeOut
    created_at: datetime


class RoleAssignmentList(BaseModel):
    data: list[RoleAssignmentOut]


class AccessEntry(RoleAssignmentOut):
    email: str
    display_name: str
    member_status: Literal["invited", "active", "deactivated"]


class AccessList(BaseModel):
    data: list[AccessEntry]


class RoleOut(BaseModel):
    code: str
    name: str
    audience: Literal["internal", "supplier"]
    permissions: list[str]


class RoleList(BaseModel):
    data: list[RoleOut]
