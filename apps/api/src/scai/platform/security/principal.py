"""Who is calling and what they may do: RBAC (role grants a permission) plus ABAC (the resource
lies inside the role assignment's scope). PRD §4.2, architecture §4, API standards §2.3."""

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

from scai.platform.security.permissions import Permission


class ScopeType(StrEnum):
    TENANT = "tenant"
    LEGAL_ENTITY = "legal_entity"
    SITE = "site"
    WAREHOUSE = "warehouse"


@dataclass(frozen=True)
class Scope:
    """The part of a tenant a role assignment covers."""

    type: ScopeType
    id: uuid.UUID | None = None

    def __post_init__(self) -> None:
        if (self.type == ScopeType.TENANT) != (self.id is None):
            raise ValueError("tenant scope has no id; every other scope needs one")


TENANT_SCOPE = Scope(ScopeType.TENANT)


@dataclass(frozen=True)
class ResourceScope:
    """Where a resource sits in the tenant's structure. Fields below the resource's own level are
    None (a site has no warehouse). A tenant-wide resource has all fields None."""

    legal_entity_id: uuid.UUID | None = None
    site_id: uuid.UUID | None = None
    warehouse_id: uuid.UUID | None = None

    def covered_by(self, scope: Scope) -> bool:
        match scope.type:
            case ScopeType.TENANT:
                return True
            case ScopeType.LEGAL_ENTITY:
                return self.legal_entity_id is not None and self.legal_entity_id == scope.id
            case ScopeType.SITE:
                return self.site_id is not None and self.site_id == scope.id
            case ScopeType.WAREHOUSE:
                return self.warehouse_id is not None and self.warehouse_id == scope.id


@dataclass(frozen=True)
class ScopeFilter:
    """What a list query may return for one permission. Applied in SQL, never by post-filtering."""

    tenant_wide: bool = False
    legal_entity_ids: frozenset[uuid.UUID] = frozenset()
    site_ids: frozenset[uuid.UUID] = frozenset()
    warehouse_ids: frozenset[uuid.UUID] = frozenset()

    @property
    def is_empty(self) -> bool:
        return not (
            self.tenant_wide or self.legal_entity_ids or self.site_ids or self.warehouse_ids
        )


MembershipKind = Literal["internal", "supplier"]


@dataclass(frozen=True)
class Principal:
    """An authenticated member of exactly one tenant. Built only from a verified token plus an
    active membership row; nothing in the request body or headers can change it."""

    tenant_id: uuid.UUID
    user_id: uuid.UUID
    membership_id: uuid.UUID
    kind: MembershipKind
    roles: frozenset[tuple[str, Scope]] = frozenset()
    grants: Mapping[Permission, frozenset[Scope]] = field(default_factory=dict)
    # Supplier portal users: the one supplier account they act for (portal module, Prompt 12+).
    supplier_id: uuid.UUID | None = None

    def has_permission(self, permission: Permission) -> bool:
        return bool(self.grants.get(permission))

    def allows(self, permission: Permission, resource: ResourceScope) -> bool:
        return any(resource.covered_by(s) for s in self.grants.get(permission, ()))

    def scope_filter(self, permission: Permission) -> ScopeFilter:
        scopes = self.grants.get(permission, frozenset())
        if TENANT_SCOPE in scopes:
            return ScopeFilter(tenant_wide=True)

        def ids(kind: ScopeType) -> frozenset[uuid.UUID]:
            return frozenset(s.id for s in scopes if s.type == kind and s.id is not None)

        return ScopeFilter(
            legal_entity_ids=ids(ScopeType.LEGAL_ENTITY),
            site_ids=ids(ScopeType.SITE),
            warehouse_ids=ids(ScopeType.WAREHOUSE),
        )


def build_grants(
    rows: Iterable[tuple[str, Permission, Scope]],
) -> tuple[frozenset[tuple[str, Scope]], dict[Permission, frozenset[Scope]]]:
    """Fold (role code, permission, scope) rows into role and permission → scopes maps."""
    roles: set[tuple[str, Scope]] = set()
    grants: dict[Permission, set[Scope]] = {}
    for role_code, permission, scope in rows:
        roles.add((role_code, scope))
        grants.setdefault(permission, set()).add(scope)
    return frozenset(roles), {p: frozenset(s) for p, s in grants.items()}
