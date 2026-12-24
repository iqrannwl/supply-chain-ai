"""Identity queries. Tenant-owned tables are filtered by the context tenant (and by RLS)."""

import uuid
from typing import Any

from sqlalchemy import and_, func, or_, select, update

from scai.identity.tables import (
    app_user,
    membership,
    permission,
    role,
    role_assignment,
    role_permission,
)
from scai.platform.database import DbRow
from scai.platform.security.context import RequestContext
from scai.tenancy.tables import tenant


async def me(ctx: RequestContext) -> DbRow:
    p = ctx.principal
    query = (
        select(
            app_user.c.id,
            app_user.c.email,
            app_user.c.display_name,
            tenant.c.id.label("tenant_id"),
            tenant.c.name.label("tenant_name"),
            tenant.c.slug.label("tenant_slug"),
        )
        .select_from(app_user.join(tenant, tenant.c.id == p.tenant_id))
        .where(app_user.c.id == p.user_id)
    )
    return (await ctx.db.execute(query)).one()


def _member_query(ctx: RequestContext) -> Any:
    return (
        select(
            membership.c.id.label("membership_id"),
            membership.c.user_id,
            membership.c.kind,
            membership.c.status,
            membership.c.version,
            app_user.c.email,
            app_user.c.display_name,
            app_user.c.last_login_at,
        )
        .select_from(membership.join(app_user, app_user.c.id == membership.c.user_id))
        .where(membership.c.tenant_id == ctx.principal.tenant_id)
    )


async def list_members(ctx: RequestContext, *, after: uuid.UUID | None, limit: int) -> list[DbRow]:
    query = _member_query(ctx)
    if after is not None:
        query = query.where(membership.c.id > after)
    return list((await ctx.db.execute(query.order_by(membership.c.id).limit(limit + 1))).all())


async def find_member(
    ctx: RequestContext, membership_id: uuid.UUID, *, lock: bool = False
) -> DbRow | None:
    query = _member_query(ctx).where(membership.c.id == membership_id)
    if lock:
        query = query.with_for_update(of=membership)
    return (await ctx.db.execute(query)).one_or_none()


async def update_membership(
    ctx: RequestContext, membership_id: uuid.UUID, version: int | None, values: dict[str, Any]
) -> bool:
    conditions = [
        membership.c.tenant_id == ctx.principal.tenant_id,
        membership.c.id == membership_id,
    ]
    if version is not None:
        conditions.append(membership.c.version == version)
    result = await ctx.db.execute(
        update(membership)
        .where(*conditions)
        .values(
            version=membership.c.version + 1,
            updated_at=func.now(),
            updated_by=ctx.principal.user_id,
            **values,
        )
    )
    return result.rowcount == 1


def _assignment_query(ctx: RequestContext) -> Any:
    return (
        select(
            role_assignment.c.id,
            role_assignment.c.membership_id,
            role.c.code.label("role"),
            role_assignment.c.scope_type,
            role_assignment.c.scope_id,
            role_assignment.c.created_at,
        )
        .select_from(role_assignment.join(role, role.c.id == role_assignment.c.role_id))
        .where(role_assignment.c.tenant_id == ctx.principal.tenant_id)
    )


async def list_assignments(ctx: RequestContext, membership_id: uuid.UUID) -> list[DbRow]:
    query = _assignment_query(ctx).where(role_assignment.c.membership_id == membership_id)
    return list((await ctx.db.execute(query.order_by(role_assignment.c.id))).all())


async def find_assignment(
    ctx: RequestContext, membership_id: uuid.UUID, assignment_id: uuid.UUID
) -> DbRow | None:
    query = _assignment_query(ctx).where(
        role_assignment.c.membership_id == membership_id, role_assignment.c.id == assignment_id
    )
    return (await ctx.db.execute(query.with_for_update(of=role_assignment))).one_or_none()


async def find_matching_assignment(
    ctx: RequestContext,
    membership_id: uuid.UUID,
    role_id: uuid.UUID,
    scope_type: str,
    scope_id: uuid.UUID | None,
) -> DbRow | None:
    query = _assignment_query(ctx).where(
        role_assignment.c.membership_id == membership_id,
        role_assignment.c.role_id == role_id,
        role_assignment.c.scope_type == scope_type,
        role_assignment.c.scope_id.is_(None)
        if scope_id is None
        else role_assignment.c.scope_id == scope_id,
    )
    return (await ctx.db.execute(query)).one_or_none()


async def insert_assignment(ctx: RequestContext, values: dict[str, Any]) -> None:
    await ctx.db.execute(
        role_assignment.insert().values(
            tenant_id=ctx.principal.tenant_id,
            created_by=ctx.principal.user_id,
            updated_by=ctx.principal.user_id,
            **values,
        )
    )


async def delete_assignment(ctx: RequestContext, assignment_id: uuid.UUID) -> None:
    await ctx.db.execute(
        role_assignment.delete().where(
            role_assignment.c.tenant_id == ctx.principal.tenant_id,
            role_assignment.c.id == assignment_id,
        )
    )


async def find_role(ctx: RequestContext, code: str) -> DbRow | None:
    query = select(role).where(
        role.c.code == code,
        (role.c.tenant_id.is_(None)) | (role.c.tenant_id == ctx.principal.tenant_id),
    )
    return (await ctx.db.execute(query)).one_or_none()


async def count_tenant_admins(ctx: RequestContext, *, lock: bool) -> int:
    """Active members holding tenant_admin at tenant scope (lock them to serialize removals)."""
    query = (
        select(role_assignment.c.id)
        .select_from(
            role_assignment.join(role, role.c.id == role_assignment.c.role_id).join(
                membership,
                and_(
                    membership.c.tenant_id == role_assignment.c.tenant_id,
                    membership.c.id == role_assignment.c.membership_id,
                ),
            )
        )
        .where(
            role_assignment.c.tenant_id == ctx.principal.tenant_id,
            role.c.code == "tenant_admin",
            role_assignment.c.scope_type == "tenant",
            membership.c.status == "active",
        )
    )
    if lock:
        query = query.with_for_update(of=role_assignment)
    return len((await ctx.db.execute(query)).all())


async def roles_with_permissions(ctx: RequestContext) -> list[DbRow]:
    query = (
        select(
            role.c.code,
            role.c.name,
            role.c.audience,
            func.array_remove(func.array_agg(permission.c.code), None).label("permissions"),
        )
        .select_from(
            role.outerjoin(role_permission, role_permission.c.role_id == role.c.id).outerjoin(
                permission, permission.c.id == role_permission.c.permission_id
            )
        )
        .where((role.c.tenant_id.is_(None)) | (role.c.tenant_id == ctx.principal.tenant_id))
        .group_by(role.c.id)
        .order_by(role.c.code)
    )
    return list((await ctx.db.execute(query)).all())


async def assignments_covering(
    ctx: RequestContext,
    *,
    legal_entity_id: uuid.UUID,
    site_id: uuid.UUID,
    warehouse_id: uuid.UUID,
) -> list[DbRow]:
    """Internal members' assignments whose scope covers a warehouse, with who holds them.
    Supplier portal roles never reach warehouses, so portal members are left out."""
    ra = role_assignment.c
    query = (
        _assignment_query(ctx)
        .add_columns(
            app_user.c.email,
            app_user.c.display_name,
            membership.c.status.label("member_status"),
        )
        .join(membership, membership.c.id == ra.membership_id)
        .join(app_user, app_user.c.id == membership.c.user_id)
        .where(
            membership.c.kind == "internal",
            or_(
                ra.scope_type == "tenant",
                and_(ra.scope_type == "legal_entity", ra.scope_id == legal_entity_id),
                and_(ra.scope_type == "site", ra.scope_id == site_id),
                and_(ra.scope_type == "warehouse", ra.scope_id == warehouse_id),
            ),
        )
        .order_by(func.lower(app_user.c.email), role.c.code, ra.id)
    )
    return list((await ctx.db.execute(query)).all())
