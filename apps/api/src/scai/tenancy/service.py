"""Tenancy commands and queries. Each function authorizes before touching data and audits every
change in the same transaction."""

import uuid

from sqlalchemy.exc import IntegrityError

from scai.audit import recorder
from scai.platform.concurrency import version_conflict
from scai.platform.database import DbRow
from scai.platform.security.authz import (
    ForbiddenError,
    Target,
    authorize_action,
    not_found,
    require_permission,
)
from scai.platform.security.context import RequestContext
from scai.platform.security.permissions import Permission
from scai.platform.security.principal import ResourceScope
from scai.shared.errors import ApiError, ErrorCode, FieldError
from scai.shared.ids import uuid7
from scai.tenancy import repository as repo
from scai.tenancy.schemas import (
    LegalEntityCreate,
    LegalEntityUpdate,
    SiteCreate,
    SiteUpdate,
    TenantSettingsUpdate,
)

P = Permission


def _duplicate(error: IntegrityError, field: str) -> ApiError | None:
    if "_code_uq" in str(error.orig):
        return ApiError(
            409,
            ErrorCode.DUPLICATE_CODE,
            "Duplicate code",
            errors=[
                FieldError(
                    field=field, code=ErrorCode.DUPLICATE_CODE, message="this code is already used"
                )
            ],
        )
    return None


def _archived_conflict(kind: str) -> ApiError:
    return ApiError(
        409,
        ErrorCode.INVALID_STATE_TRANSITION,
        "Invalid state transition",
        f"the {kind} is already archived",
    )


async def get_tenant(ctx: RequestContext) -> DbRow:
    require_permission(ctx.principal, P.TENANT_READ)
    return await repo.get_tenant(ctx)


# ---- Tenant settings ------------------------------------------------------------------------


async def get_settings(ctx: RequestContext) -> DbRow:
    require_permission(ctx.principal, P.TENANT_READ)
    return await repo.get_settings(ctx)


async def update_settings(ctx: RequestContext, body: TenantSettingsUpdate, version: int) -> DbRow:
    require_permission(ctx.principal, P.TENANT_CONFIGURE)
    if not ctx.principal.allows(P.TENANT_CONFIGURE, ResourceScope()):
        raise ForbiddenError(P.TENANT_CONFIGURE, "tenant settings need tenant-wide scope")
    current = await repo.get_settings(ctx, lock=True)
    if current.version != version:
        raise version_conflict(current.version)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if not changes:
        return current
    row = await repo.update_settings(ctx, version, changes)
    if row is None:
        raise version_conflict(current.version)
    await recorder.record(
        ctx,
        "tenant.settings_updated",
        "tenant_settings",
        current.id,
        change_summary={k: {"old": getattr(current, k), "new": v} for k, v in changes.items()},
    )
    return row


# ---- Legal entities -------------------------------------------------------------------------


def _le_target(entity_id: uuid.UUID) -> Target:
    return Target("legal_entity", entity_id, ResourceScope(legal_entity_id=entity_id))


async def list_legal_entities(
    ctx: RequestContext, *, after: uuid.UUID | None, limit: int
) -> list[DbRow]:
    require_permission(ctx.principal, P.ORG_READ)
    return await repo.list_legal_entities(
        ctx, ctx.principal.scope_filter(P.ORG_READ), after=after, limit=limit
    )


async def get_legal_entity(ctx: RequestContext, entity_id: uuid.UUID) -> DbRow:
    require_permission(ctx.principal, P.ORG_READ)
    row = await repo.find_legal_entity(ctx, entity_id, ctx.principal.scope_filter(P.ORG_READ))
    if row is None:
        raise not_found("legal_entity", entity_id)
    return row


async def create_legal_entity(ctx: RequestContext, body: LegalEntityCreate) -> DbRow:
    # A new legal entity widens the tenant's structure: tenant-wide org:manage only.
    require_permission(ctx.principal, P.ORG_MANAGE)
    if not ctx.principal.allows(P.ORG_MANAGE, ResourceScope()):
        raise ForbiddenError(P.ORG_MANAGE, "creating a legal entity needs tenant-wide scope")
    entity_id = uuid7()
    try:
        row = await repo.insert_legal_entity(ctx, {"id": entity_id, **body.model_dump()})
    except IntegrityError as exc:
        raise _duplicate(exc, "code") or exc from None
    await recorder.record(
        ctx,
        "org.legal_entity_created",
        "legal_entity",
        entity_id,
        change_summary={"code": body.code, "name": body.name},
    )
    return row


async def update_legal_entity(
    ctx: RequestContext, entity_id: uuid.UUID, body: LegalEntityUpdate, version: int
) -> DbRow:
    await get_legal_entity(ctx, entity_id)
    authorize_action(ctx.principal, P.ORG_READ, P.ORG_MANAGE, _le_target(entity_id))
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    current = await repo.find_legal_entity(ctx, entity_id, lock=True)
    if current is None:
        raise not_found("legal_entity", entity_id)
    if current.status == "archived":
        raise _archived_conflict("legal entity")
    if current.version != version:
        raise version_conflict(current.version)
    if not changes:
        return current
    row = await repo.update_legal_entity(ctx, entity_id, version, changes)
    if row is None:
        raise version_conflict(current.version)
    await recorder.record(
        ctx,
        "org.legal_entity_updated",
        "legal_entity",
        entity_id,
        change_summary={"fields": sorted(changes)},
    )
    return row


async def archive_legal_entity(ctx: RequestContext, entity_id: uuid.UUID, version: int) -> DbRow:
    await get_legal_entity(ctx, entity_id)
    authorize_action(ctx.principal, P.ORG_READ, P.ORG_MANAGE, _le_target(entity_id))
    current = await repo.find_legal_entity(ctx, entity_id, lock=True)
    if current is None:
        raise not_found("legal_entity", entity_id)
    if current.status == "archived":
        raise _archived_conflict("legal entity")
    if current.version != version:
        raise version_conflict(current.version)
    if await repo.count_active_sites(ctx, entity_id):
        raise ApiError(
            409,
            ErrorCode.INVALID_STATE_TRANSITION,
            "Invalid state transition",
            "archive the legal entity's active sites first",
        )
    row = await repo.update_legal_entity(ctx, entity_id, version, {"status": "archived"})
    if row is None:
        raise version_conflict(current.version)
    await recorder.record(ctx, "org.legal_entity_archived", "legal_entity", entity_id)
    return row


# ---- Sites ----------------------------------------------------------------------------------


def _site_target(row: DbRow) -> Target:
    return Target(
        "site", row.id, ResourceScope(legal_entity_id=row.legal_entity_id, site_id=row.id)
    )


async def list_sites(
    ctx: RequestContext,
    *,
    after: uuid.UUID | None,
    limit: int,
    legal_entity_id: uuid.UUID | None,
) -> list[DbRow]:
    require_permission(ctx.principal, P.ORG_READ)
    return await repo.list_sites(
        ctx,
        ctx.principal.scope_filter(P.ORG_READ),
        after=after,
        limit=limit,
        legal_entity_id=legal_entity_id,
    )


async def get_site(ctx: RequestContext, site_id: uuid.UUID) -> DbRow:
    require_permission(ctx.principal, P.ORG_READ)
    row = await repo.find_site(ctx, site_id, ctx.principal.scope_filter(P.ORG_READ))
    if row is None:
        raise not_found("site", site_id)
    return row


async def create_site(ctx: RequestContext, body: SiteCreate) -> DbRow:
    require_permission(ctx.principal, P.ORG_MANAGE)
    parent = await repo.find_legal_entity(
        ctx, body.legal_entity_id, ctx.principal.scope_filter(P.ORG_READ)
    )
    if parent is None or parent.status != "active":
        raise ApiError(
            400,
            ErrorCode.VALIDATION_ERROR,
            "Validation error",
            errors=[
                FieldError(
                    field="legal_entity_id",
                    code=ErrorCode.NOT_FOUND,
                    message="no active legal entity with this id",
                )
            ],
        )
    authorize_action(ctx.principal, P.ORG_READ, P.ORG_MANAGE, _le_target(parent.id))
    site_id = uuid7()
    try:
        row = await repo.insert_site(ctx, {"id": site_id, **body.model_dump()})
    except IntegrityError as exc:
        raise _duplicate(exc, "code") or exc from None
    await recorder.record(
        ctx,
        "org.site_created",
        "site",
        site_id,
        change_summary={"code": body.code, "legal_entity_id": str(parent.id)},
    )
    return row


async def _site_for_change(ctx: RequestContext, site_id: uuid.UUID, version: int) -> DbRow:
    current = await get_site(ctx, site_id)
    authorize_action(ctx.principal, P.ORG_READ, P.ORG_MANAGE, _site_target(current))
    if current.status == "archived":
        raise _archived_conflict("site")
    if current.version != version:
        raise version_conflict(current.version)
    return current


async def update_site(
    ctx: RequestContext, site_id: uuid.UUID, body: SiteUpdate, version: int
) -> DbRow:
    current = await _site_for_change(ctx, site_id, version)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if not changes:
        return current
    row = await repo.update_site(ctx, site_id, version, changes)
    if row is None:
        raise version_conflict(current.version)
    await recorder.record(
        ctx, "org.site_updated", "site", site_id, change_summary={"fields": sorted(changes)}
    )
    return row


async def archive_site(ctx: RequestContext, site_id: uuid.UUID, version: int) -> DbRow:
    current = await _site_for_change(ctx, site_id, version)
    row = await repo.update_site(ctx, site_id, version, {"status": "archived"})
    if row is None:
        raise version_conflict(current.version)
    await recorder.record(ctx, "org.site_archived", "site", site_id)
    return row
