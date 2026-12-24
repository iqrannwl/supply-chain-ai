"""Session, member and role endpoints (endpoint catalogue §1)."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Header, Response, status

from scai.identity import repository, service
from scai.identity.dependencies import Ctx
from scai.identity.schemas import (
    AccessEntry,
    AccessList,
    MemberOut,
    MemberPage,
    MeOut,
    MePermissionsOut,
    MeTenant,
    MeUser,
    PermissionGrantOut,
    RoleAssignmentCreate,
    RoleAssignmentList,
    RoleAssignmentOut,
    RoleGrantOut,
    RoleList,
    RoleOut,
    ScopeOut,
)
from scai.platform.concurrency import required_version, set_etag
from scai.platform.database import DbRow
from scai.platform.pagination import Cursor, Limit, decode_cursor, page_info
from scai.platform.security.principal import Scope, ScopeType

router = APIRouter(prefix="/api/v1", tags=["identity"])
IfMatch = Annotated[str | None, Header(alias="If-Match")]


def _perm(code: str, access: str, scope: str) -> dict[str, Any]:
    return {"x-permission": code, "x-access": access, "x-scope": scope}


def _scope(scope: Scope) -> ScopeOut:
    return ScopeOut(type=scope.type, id=scope.id)


def _assignment(row: DbRow) -> RoleAssignmentOut:
    return RoleAssignmentOut(
        id=row.id,
        membership_id=row.membership_id,
        role=row.role,
        created_at=row.created_at,
        scope=ScopeOut(type=ScopeType(row.scope_type), id=row.scope_id),
    )


def _sort_key(scope: Scope) -> tuple[str, str]:
    return scope.type.value, str(scope.id or "")


@router.get("/me", openapi_extra=_perm("(authenticated)", "read", "own"))
async def get_me(ctx: Ctx) -> MeOut:
    row = await repository.me(ctx)
    roles = sorted(ctx.principal.roles, key=lambda r: (r[0], *_sort_key(r[1])))
    return MeOut(
        user=MeUser(id=row.id, email=row.email, display_name=row.display_name),
        tenant=MeTenant(id=row.tenant_id, name=row.tenant_name, slug=row.tenant_slug),
        membership_id=ctx.principal.membership_id,
        roles=[RoleGrantOut(role=code, scope=_scope(scope)) for code, scope in roles],
    )


@router.get("/me/permissions", openapi_extra=_perm("(authenticated)", "read", "own"))
async def get_my_permissions(ctx: Ctx) -> MePermissionsOut:
    grants = ctx.principal.grants
    return MePermissionsOut(
        data=[
            PermissionGrantOut(
                permission=p.value, scopes=[_scope(s) for s in sorted(grants[p], key=_sort_key)]
            )
            for p in sorted(grants)
        ]
    )


@router.post(
    "/me:revoke-sessions",
    status_code=status.HTTP_204_NO_CONTENT,
    openapi_extra=_perm("(authenticated)", "write", "own"),
)
async def revoke_my_sessions(ctx: Ctx) -> None:
    await service.revoke_sessions(ctx, ctx.principal.membership_id)


@router.get("/users", openapi_extra=_perm("user:read", "read", "T"))
async def list_users(ctx: Ctx, limit: Limit = 50, cursor: Cursor = None) -> MemberPage:
    rows = await service.list_members(ctx, after=decode_cursor(cursor), limit=limit)
    data = [MemberOut.model_validate(r._mapping) for r in rows[:limit]]
    return MemberPage(
        data=data,
        page=page_info([d.membership_id for d in data], limit, has_more=len(rows) > limit),
    )


@router.post("/users/{membership_id}:deactivate", openapi_extra=_perm("user:manage", "write", "T"))
async def deactivate_user(
    ctx: Ctx, membership_id: uuid.UUID, response: Response, if_match: IfMatch = None
) -> MemberOut:
    row = await service.deactivate(ctx, membership_id, required_version(if_match))
    set_etag(response, row.version)
    return MemberOut.model_validate(row._mapping)


@router.post("/users/{membership_id}:reactivate", openapi_extra=_perm("user:manage", "write", "T"))
async def reactivate_user(
    ctx: Ctx, membership_id: uuid.UUID, response: Response, if_match: IfMatch = None
) -> MemberOut:
    row = await service.reactivate(ctx, membership_id, required_version(if_match))
    set_etag(response, row.version)
    return MemberOut.model_validate(row._mapping)


@router.post(
    "/users/{membership_id}:revoke-sessions",
    status_code=status.HTTP_204_NO_CONTENT,
    openapi_extra=_perm("user:manage", "write", "T"),
)
async def revoke_user_sessions(ctx: Ctx, membership_id: uuid.UUID) -> None:
    await service.revoke_sessions(ctx, membership_id)


@router.get(
    "/users/{membership_id}/role-assignments", openapi_extra=_perm("user:read", "read", "T")
)
async def list_role_assignments(ctx: Ctx, membership_id: uuid.UUID) -> RoleAssignmentList:
    rows = await service.list_assignments(ctx, membership_id)
    return RoleAssignmentList(data=[_assignment(r) for r in rows])


@router.post(
    "/users/{membership_id}/role-assignments",
    status_code=status.HTTP_201_CREATED,
    responses={200: {"description": "The same assignment already existed"}},
    openapi_extra=_perm("role:assign", "write", "T"),
)
async def assign_role(
    ctx: Ctx, membership_id: uuid.UUID, body: RoleAssignmentCreate, response: Response
) -> RoleAssignmentOut:
    row, created = await service.assign_role(ctx, membership_id, body)
    if not created:
        response.status_code = status.HTTP_200_OK
    return _assignment(row)


@router.delete(
    "/users/{membership_id}/role-assignments/{assignment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    openapi_extra=_perm("role:assign", "write", "T"),
)
async def remove_role(ctx: Ctx, membership_id: uuid.UUID, assignment_id: uuid.UUID) -> None:
    await service.remove_role(ctx, membership_id, assignment_id)


@router.get("/warehouses/{warehouse_id}/access", openapi_extra=_perm("user:read", "read", "WH"))
async def warehouse_access(ctx: Ctx, warehouse_id: uuid.UUID) -> AccessList:
    """Who reaches this warehouse: tenant-wide role assignments and those on its legal entity,
    site or the warehouse itself. Grant a warehouse-only role with ``POST
    /users/{membership_id}/role-assignments`` and ``scope_type: warehouse``."""
    rows = await service.warehouse_access(ctx, warehouse_id)
    return AccessList(
        data=[
            AccessEntry(
                **_assignment(r).model_dump(),
                email=r.email,
                display_name=r.display_name,
                member_status=r.member_status,
            )
            for r in rows
        ]
    )


@router.get("/roles", openapi_extra=_perm("role:read", "read", "T"))
async def list_roles(ctx: Ctx) -> RoleList:
    rows = await service.list_roles(ctx)
    return RoleList(
        data=[
            RoleOut(
                code=r.code, name=r.name, audience=r.audience, permissions=sorted(r.permissions)
            )
            for r in rows
        ]
    )
