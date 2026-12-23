"""Tenant-scoped queries. Every statement filters by the context's tenant (NFR-ISO-01) and, for
lists, by the caller's scope in SQL. Row-level security is the second, independent layer."""

import uuid
from typing import Any

from sqlalchemy import ColumnElement, false, func, or_, select, true, update

from scai.platform.database import DbRow
from scai.platform.security.context import RequestContext
from scai.platform.security.principal import ScopeFilter
from scai.tenancy.tables import legal_entity, site, tenant, tenant_settings


def legal_entity_visible(f: ScopeFilter) -> ColumnElement[bool]:
    """A legal entity is visible with tenant scope, its own scope, or a scope on one of its sites
    (so site-level users can see which entity their site belongs to)."""
    if f.tenant_wide:
        return true()
    conditions: list[ColumnElement[bool]] = []
    if f.legal_entity_ids:
        conditions.append(legal_entity.c.id.in_(f.legal_entity_ids))
    if f.site_ids:
        parents = select(site.c.legal_entity_id).where(site.c.id.in_(f.site_ids))
        conditions.append(legal_entity.c.id.in_(parents))
    return or_(*conditions) if conditions else false()


def site_visible(f: ScopeFilter) -> ColumnElement[bool]:
    if f.tenant_wide:
        return true()
    conditions: list[ColumnElement[bool]] = []
    if f.legal_entity_ids:
        conditions.append(site.c.legal_entity_id.in_(f.legal_entity_ids))
    if f.site_ids:
        conditions.append(site.c.id.in_(f.site_ids))
    return or_(*conditions) if conditions else false()


async def get_tenant(ctx: RequestContext) -> DbRow:
    tid = ctx.principal.tenant_id
    query = (
        select(tenant, func.coalesce(tenant_settings.c.require_mfa, False).label("require_mfa"))
        .select_from(tenant.outerjoin(tenant_settings, tenant_settings.c.tenant_id == tenant.c.id))
        .where(tenant.c.id == tid)
    )
    return (await ctx.db.execute(query)).one()


async def get_settings(ctx: RequestContext, *, lock: bool = False) -> DbRow:
    query = select(tenant_settings).where(tenant_settings.c.tenant_id == ctx.principal.tenant_id)
    if lock:
        query = query.with_for_update()
    return (await ctx.db.execute(query)).one()


async def update_settings(
    ctx: RequestContext, version: int, values: dict[str, Any]
) -> DbRow | None:
    statement = (
        update(tenant_settings)
        .where(
            tenant_settings.c.tenant_id == ctx.principal.tenant_id,
            tenant_settings.c.version == version,
        )
        .values(
            version=tenant_settings.c.version + 1,
            updated_at=func.now(),
            updated_by=ctx.principal.user_id,
            **values,
        )
        .returning(tenant_settings)
    )
    return (await ctx.db.execute(statement)).one_or_none()


async def list_legal_entities(
    ctx: RequestContext, f: ScopeFilter, *, after: uuid.UUID | None, limit: int
) -> list[DbRow]:
    query = select(legal_entity).where(
        legal_entity.c.tenant_id == ctx.principal.tenant_id, legal_entity_visible(f)
    )
    if after is not None:
        query = query.where(legal_entity.c.id > after)
    return list((await ctx.db.execute(query.order_by(legal_entity.c.id).limit(limit + 1))).all())


async def find_legal_entity(
    ctx: RequestContext, entity_id: uuid.UUID, f: ScopeFilter | None = None, *, lock: bool = False
) -> DbRow | None:
    query = select(legal_entity).where(
        legal_entity.c.tenant_id == ctx.principal.tenant_id, legal_entity.c.id == entity_id
    )
    if f is not None:
        query = query.where(legal_entity_visible(f))
    if lock:
        query = query.with_for_update()
    return (await ctx.db.execute(query)).one_or_none()


async def insert_legal_entity(ctx: RequestContext, values: dict[str, Any]) -> DbRow:
    statement = (
        legal_entity.insert()
        .values(
            tenant_id=ctx.principal.tenant_id,
            created_by=ctx.principal.user_id,
            updated_by=ctx.principal.user_id,
            **values,
        )
        .returning(legal_entity)
    )
    return (await ctx.db.execute(statement)).one()


async def update_legal_entity(
    ctx: RequestContext, entity_id: uuid.UUID, version: int, values: dict[str, Any]
) -> DbRow | None:
    statement = (
        update(legal_entity)
        .where(
            legal_entity.c.tenant_id == ctx.principal.tenant_id,
            legal_entity.c.id == entity_id,
            legal_entity.c.version == version,
        )
        .values(
            version=legal_entity.c.version + 1,
            updated_at=func.now(),
            updated_by=ctx.principal.user_id,
            **values,
        )
        .returning(legal_entity)
    )
    return (await ctx.db.execute(statement)).one_or_none()


async def count_active_sites(ctx: RequestContext, entity_id: uuid.UUID) -> int:
    query = select(func.count()).where(
        site.c.tenant_id == ctx.principal.tenant_id,
        site.c.legal_entity_id == entity_id,
        site.c.status == "active",
    )
    return int((await ctx.db.execute(query)).scalar_one())


async def list_sites(
    ctx: RequestContext,
    f: ScopeFilter,
    *,
    after: uuid.UUID | None,
    limit: int,
    legal_entity_id: uuid.UUID | None,
) -> list[DbRow]:
    query = select(site).where(site.c.tenant_id == ctx.principal.tenant_id, site_visible(f))
    if legal_entity_id is not None:
        query = query.where(site.c.legal_entity_id == legal_entity_id)
    if after is not None:
        query = query.where(site.c.id > after)
    return list((await ctx.db.execute(query.order_by(site.c.id).limit(limit + 1))).all())


async def find_site(
    ctx: RequestContext, site_id: uuid.UUID, f: ScopeFilter | None = None
) -> DbRow | None:
    query = select(site).where(site.c.tenant_id == ctx.principal.tenant_id, site.c.id == site_id)
    if f is not None:
        query = query.where(site_visible(f))
    return (await ctx.db.execute(query)).one_or_none()


async def insert_site(ctx: RequestContext, values: dict[str, Any]) -> DbRow:
    statement = (
        site.insert()
        .values(
            tenant_id=ctx.principal.tenant_id,
            created_by=ctx.principal.user_id,
            updated_by=ctx.principal.user_id,
            **values,
        )
        .returning(site)
    )
    return (await ctx.db.execute(statement)).one()


async def update_site(
    ctx: RequestContext, site_id: uuid.UUID, version: int, values: dict[str, Any]
) -> DbRow | None:
    statement = (
        update(site)
        .where(
            site.c.tenant_id == ctx.principal.tenant_id,
            site.c.id == site_id,
            site.c.version == version,
        )
        .values(
            version=site.c.version + 1,
            updated_at=func.now(),
            updated_by=ctx.principal.user_id,
            **values,
        )
        .returning(site)
    )
    return (await ctx.db.execute(statement)).one_or_none()
