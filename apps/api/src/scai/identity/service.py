"""Identity commands: role assignments, deactivation and session revocation.

Escalation rules (PRD §4, endpoint catalogue §1):
- nobody grants roles to themselves (SELF_GRANT_FORBIDDEN);
- ``role:assign`` must cover the scope being granted, so a site-level admin cannot grant
  tenant-wide or other-site roles;
- only internal roles go to internal members (supplier roles are for portal users);
- the tenant always keeps at least one active tenant-wide tenant_admin.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func

from scai.audit import recorder
from scai.identity import repository as repo
from scai.identity.schemas import RoleAssignmentCreate
from scai.platform.concurrency import version_conflict
from scai.platform.database import DbRow
from scai.platform.security.authz import ForbiddenError, not_found, require_permission
from scai.platform.security.context import RequestContext
from scai.platform.security.permissions import Permission
from scai.platform.security.principal import ResourceScope, Scope, ScopeType
from scai.shared.errors import ApiError, ErrorCode, FieldError
from scai.shared.ids import uuid7
from scai.tenancy import repository as tenancy_repo
from scai.warehouses import api as warehouses

P = Permission


def _validation(field: str, message: str, code: ErrorCode = ErrorCode.VALIDATION_ERROR) -> ApiError:
    return ApiError(
        400,
        ErrorCode.VALIDATION_ERROR,
        "Validation error",
        errors=[FieldError(field=field, code=code, message=message)],
    )


def _last_admin() -> ApiError:
    return ApiError(
        409,
        ErrorCode.INVALID_STATE_TRANSITION,
        "Invalid state transition",
        "the tenant must keep at least one active tenant-wide tenant_admin",
    )


async def list_members(ctx: RequestContext, *, after: uuid.UUID | None, limit: int) -> list[DbRow]:
    require_permission(ctx.principal, P.USER_READ)
    return await repo.list_members(ctx, after=after, limit=limit)


async def _member(ctx: RequestContext, membership_id: uuid.UUID, *, lock: bool = False) -> DbRow:
    row = await repo.find_member(ctx, membership_id, lock=lock)
    if row is None:
        raise not_found("membership", membership_id)
    return row


async def list_assignments(ctx: RequestContext, membership_id: uuid.UUID) -> list[DbRow]:
    require_permission(ctx.principal, P.USER_READ)
    await _member(ctx, membership_id)
    return await repo.list_assignments(ctx, membership_id)


def _scope_id(scope: Scope) -> uuid.UUID:
    if scope.id is None:
        raise _validation("scope_id", "scope_id is required for this scope_type")
    return scope.id


async def _resource_scope_of(ctx: RequestContext, scope: Scope) -> ResourceScope:
    """Where a granted scope sits in the tenant, validating that its target exists here."""
    match scope.type:
        case ScopeType.TENANT:
            return ResourceScope()
        case ScopeType.LEGAL_ENTITY:
            entity = await tenancy_repo.find_legal_entity(ctx, _scope_id(scope))
            if entity is None or entity.status != "active":
                raise _validation(
                    "scope_id", "no active legal entity with this id", ErrorCode.NOT_FOUND
                )
            return ResourceScope(legal_entity_id=entity.id)
        case ScopeType.SITE:
            site = await tenancy_repo.find_site(ctx, _scope_id(scope))
            if site is None or site.status != "active":
                raise _validation("scope_id", "no active site with this id", ErrorCode.NOT_FOUND)
            return ResourceScope(legal_entity_id=site.legal_entity_id, site_id=site.id)
        case ScopeType.WAREHOUSE:
            found = await warehouses.grant_scope(ctx, _scope_id(scope))
            if found is None:
                raise _validation(
                    "scope_id", "no warehouse with this id (or it is archived)", ErrorCode.NOT_FOUND
                )
            return found


async def assign_role(
    ctx: RequestContext, membership_id: uuid.UUID, body: RoleAssignmentCreate
) -> tuple[DbRow, bool]:
    """Returns the assignment and whether it was created (False = it already existed)."""
    require_permission(ctx.principal, P.ROLE_ASSIGN)
    member = await _member(ctx, membership_id, lock=True)
    if membership_id == ctx.principal.membership_id:
        raise ForbiddenError(
            P.ROLE_ASSIGN,
            "you cannot change your own roles",
            code=ErrorCode.SELF_GRANT_FORBIDDEN,
            resource_type="membership",
            resource_id=membership_id,
        )
    if member.status != "active":
        raise ApiError(
            409,
            ErrorCode.INVALID_STATE_TRANSITION,
            "Invalid state transition",
            f"the member is {member.status}",
        )
    role = await repo.find_role(ctx, body.role)
    if role is None:
        raise _validation("role", "unknown role", ErrorCode.NOT_FOUND)
    if role.audience != member.kind:
        raise _validation(
            "role", f"a {role.audience} role cannot be given to a {member.kind} member"
        )
    scope = Scope(body.scope_type, body.scope_id)
    resource = await _resource_scope_of(ctx, scope)
    if not ctx.principal.allows(P.ROLE_ASSIGN, resource):
        raise ForbiddenError(
            P.ROLE_ASSIGN,
            "your role:assign scope does not cover this scope",
            resource_type="membership",
            resource_id=membership_id,
        )

    existing = await repo.find_matching_assignment(
        ctx, membership_id, role.id, scope.type.value, scope.id
    )
    if existing is not None:
        return existing, False
    assignment_id = uuid7()
    await repo.insert_assignment(
        ctx,
        {
            "id": assignment_id,
            "membership_id": membership_id,
            "role_id": role.id,
            "scope_type": scope.type.value,
            "scope_id": scope.id,
        },
    )
    await recorder.record(
        ctx,
        "role.assigned",
        "membership",
        membership_id,
        change_summary={
            "role": role.code,
            "scope_type": scope.type.value,
            "scope_id": str(scope.id) if scope.id else None,
            "assignment_id": str(assignment_id),
        },
    )
    created = await repo.find_assignment(ctx, membership_id, assignment_id)
    if created is None:
        raise RuntimeError("role assignment vanished inside its own transaction")
    return created, True


async def remove_role(
    ctx: RequestContext, membership_id: uuid.UUID, assignment_id: uuid.UUID
) -> None:
    require_permission(ctx.principal, P.ROLE_ASSIGN)
    await _member(ctx, membership_id, lock=True)
    assignment = await repo.find_assignment(ctx, membership_id, assignment_id)
    if assignment is None:
        raise not_found("role_assignment", assignment_id)
    scope = Scope(ScopeType(assignment.scope_type), assignment.scope_id)
    resource = await _resource_scope_of_existing(ctx, scope)
    if not ctx.principal.allows(P.ROLE_ASSIGN, resource):
        raise ForbiddenError(
            P.ROLE_ASSIGN,
            "your role:assign scope does not cover this assignment",
            resource_type="membership",
            resource_id=membership_id,
        )
    removes_admin = assignment.role == "tenant_admin" and scope.type == ScopeType.TENANT
    if removes_admin and await repo.count_tenant_admins(ctx, lock=True) <= 1:
        raise _last_admin()
    await repo.delete_assignment(ctx, assignment_id)
    await recorder.record(
        ctx,
        "role.removed",
        "membership",
        membership_id,
        change_summary={
            "role": assignment.role,
            "scope_type": scope.type.value,
            "scope_id": str(scope.id) if scope.id else None,
            "assignment_id": str(assignment_id),
        },
    )


async def _resource_scope_of_existing(ctx: RequestContext, scope: Scope) -> ResourceScope:
    """Like _resource_scope_of, but archived targets still resolve so old grants can go."""
    if scope.type == ScopeType.LEGAL_ENTITY and scope.id:
        return ResourceScope(legal_entity_id=scope.id)
    if scope.type == ScopeType.SITE and scope.id:
        site = await tenancy_repo.find_site(ctx, scope.id)
        return ResourceScope(
            legal_entity_id=site.legal_entity_id if site else None, site_id=scope.id
        )
    if scope.type == ScopeType.WAREHOUSE and scope.id:
        row = await warehouses.find_warehouse(ctx, scope.id)
        return warehouses.warehouse_scope(row) if row else ResourceScope(warehouse_id=scope.id)
    return ResourceScope()


async def warehouse_access(ctx: RequestContext, warehouse_id: uuid.UUID) -> list[DbRow]:
    """Role assignments that reach a warehouse: tenant-wide ones and those on its legal entity,
    its site or the warehouse itself. Needs ``user:read`` and read access to the warehouse."""
    require_permission(ctx.principal, P.USER_READ)
    row = await warehouses.find_warehouse(ctx, warehouse_id)
    if row is None or not ctx.principal.allows(P.WAREHOUSE_READ, warehouses.warehouse_scope(row)):
        raise not_found("warehouse", warehouse_id)
    return await repo.assignments_covering(
        ctx, legal_entity_id=row.legal_entity_id, site_id=row.site_id, warehouse_id=row.id
    )


async def _change_status(
    ctx: RequestContext, membership_id: uuid.UUID, version: int, *, deactivate: bool
) -> DbRow:
    require_permission(ctx.principal, P.USER_MANAGE)
    if not ctx.principal.allows(P.USER_MANAGE, ResourceScope()):
        raise ForbiddenError(P.USER_MANAGE, "managing members needs tenant-wide scope")
    if membership_id == ctx.principal.membership_id:
        raise ForbiddenError(
            P.USER_MANAGE,
            "you cannot change your own membership",
            code=ErrorCode.SELF_GRANT_FORBIDDEN,
            resource_type="membership",
            resource_id=membership_id,
        )
    member = await _member(ctx, membership_id, lock=True)
    if member.version != version:
        raise version_conflict(member.version)
    wanted, allowed_from = ("deactivated", "active") if deactivate else ("active", "deactivated")
    if member.status != allowed_from:
        raise ApiError(
            409,
            ErrorCode.INVALID_STATE_TRANSITION,
            "Invalid state transition",
            f"the member is {member.status}",
        )
    if deactivate and await repo.count_tenant_admins(ctx, lock=True) <= 1:
        roles = await repo.list_assignments(ctx, membership_id)
        if any(r.role == "tenant_admin" and r.scope_type == "tenant" for r in roles):
            raise _last_admin()
    values: dict[str, Any] = {"status": wanted}
    if deactivate:
        values |= {"deactivated_at": func.now(), "sessions_revoked_at": func.now()}
    else:
        values |= {"deactivated_at": None}
    if not await repo.update_membership(ctx, membership_id, version, values):
        raise version_conflict(member.version)
    await recorder.record(
        ctx,
        "membership.deactivated" if deactivate else "membership.reactivated",
        "membership",
        membership_id,
    )
    updated = await _member(ctx, membership_id)
    return updated


async def deactivate(ctx: RequestContext, membership_id: uuid.UUID, version: int) -> DbRow:
    return await _change_status(ctx, membership_id, version, deactivate=True)


async def reactivate(ctx: RequestContext, membership_id: uuid.UUID, version: int) -> DbRow:
    return await _change_status(ctx, membership_id, version, deactivate=False)


async def revoke_sessions(ctx: RequestContext, membership_id: uuid.UUID) -> datetime:
    """End every session of a member: tokens issued up to now are rejected from now on.
    Members may always revoke their own sessions ("sign out everywhere")."""
    if membership_id != ctx.principal.membership_id:
        require_permission(ctx.principal, P.USER_MANAGE)
        if not ctx.principal.allows(P.USER_MANAGE, ResourceScope()):
            raise ForbiddenError(P.USER_MANAGE, "managing members needs tenant-wide scope")
        await _member(ctx, membership_id, lock=True)
    revoked_at = datetime.now(UTC)
    await repo.update_membership(ctx, membership_id, None, {"sessions_revoked_at": revoked_at})
    await recorder.record(ctx, "auth.sessions_revoked", "membership", membership_id)
    return revoked_at


async def list_roles(ctx: RequestContext) -> list[DbRow]:
    require_permission(ctx.principal, P.ROLE_READ)
    return await repo.roles_with_permissions(ctx)
