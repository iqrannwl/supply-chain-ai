"""Tenancy endpoints (endpoint catalogue §1). Routers only translate HTTP; services decide."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query, Response, status

from scai.identity.dependencies import Ctx
from scai.platform.concurrency import required_version, set_etag
from scai.platform.database import DbRow
from scai.platform.pagination import Cursor, Limit, decode_cursor, page_info
from scai.tenancy import service
from scai.tenancy.schemas import (
    LegalEntityCreate,
    LegalEntityOut,
    LegalEntityPage,
    LegalEntityUpdate,
    SiteCreate,
    SiteOut,
    SitePage,
    SiteUpdate,
    TenantOut,
    TenantSettingsOut,
    TenantSettingsUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["tenancy"])
IfMatch = Annotated[str | None, Header(alias="If-Match")]


def _perm(code: str, access: str, scope: str) -> dict[str, Any]:
    return {"x-permission": code, "x-access": access, "x-scope": scope}


def _le(row: DbRow) -> LegalEntityOut:
    return LegalEntityOut.model_validate(row._mapping)


def _site(row: DbRow) -> SiteOut:
    return SiteOut.model_validate(row._mapping)


@router.get("/tenant", openapi_extra=_perm("tenant:read", "read", "T"))
async def get_tenant(ctx: Ctx) -> TenantOut:
    return TenantOut.model_validate((await service.get_tenant(ctx))._mapping)


@router.get("/tenant/settings", openapi_extra=_perm("tenant:read", "read", "T"))
async def get_tenant_settings(ctx: Ctx, response: Response) -> TenantSettingsOut:
    out = TenantSettingsOut.model_validate((await service.get_settings(ctx))._mapping)
    set_etag(response, out.version)
    return out


@router.patch("/tenant/settings", openapi_extra=_perm("tenant:configure", "write", "T"))
async def update_tenant_settings(
    ctx: Ctx, body: TenantSettingsUpdate, response: Response, if_match: IfMatch = None
) -> TenantSettingsOut:
    row = await service.update_settings(ctx, body, required_version(if_match))
    out = TenantSettingsOut.model_validate(row._mapping)
    set_etag(response, out.version)
    return out


@router.get("/legal-entities", openapi_extra=_perm("org:read", "read", "LE"))
async def list_legal_entities(
    ctx: Ctx, limit: Limit = 50, cursor: Cursor = None
) -> LegalEntityPage:
    rows = await service.list_legal_entities(ctx, after=decode_cursor(cursor), limit=limit)
    data = [_le(r) for r in rows[:limit]]
    return LegalEntityPage(
        data=data, page=page_info([d.id for d in data], limit, has_more=len(rows) > limit)
    )


@router.post(
    "/legal-entities",
    status_code=status.HTTP_201_CREATED,
    openapi_extra=_perm("org:manage", "write", "T"),
)
async def create_legal_entity(
    ctx: Ctx, body: LegalEntityCreate, response: Response
) -> LegalEntityOut:
    out = _le(await service.create_legal_entity(ctx, body))
    set_etag(response, out.version)
    return out


@router.get("/legal-entities/{entity_id}", openapi_extra=_perm("org:read", "read", "LE"))
async def get_legal_entity(ctx: Ctx, entity_id: uuid.UUID, response: Response) -> LegalEntityOut:
    out = _le(await service.get_legal_entity(ctx, entity_id))
    set_etag(response, out.version)
    return out


@router.patch("/legal-entities/{entity_id}", openapi_extra=_perm("org:manage", "write", "LE"))
async def update_legal_entity(
    ctx: Ctx,
    entity_id: uuid.UUID,
    body: LegalEntityUpdate,
    response: Response,
    if_match: IfMatch = None,
) -> LegalEntityOut:
    row = await service.update_legal_entity(ctx, entity_id, body, required_version(if_match))
    out = _le(row)
    set_etag(response, out.version)
    return out


@router.post(
    "/legal-entities/{entity_id}:archive", openapi_extra=_perm("org:manage", "write", "LE")
)
async def archive_legal_entity(
    ctx: Ctx, entity_id: uuid.UUID, response: Response, if_match: IfMatch = None
) -> LegalEntityOut:
    out = _le(await service.archive_legal_entity(ctx, entity_id, required_version(if_match)))
    set_etag(response, out.version)
    return out


@router.get("/sites", openapi_extra=_perm("org:read", "read", "S"))
async def list_sites(
    ctx: Ctx,
    limit: Limit = 50,
    cursor: Cursor = None,
    legal_entity_id: Annotated[uuid.UUID | None, Query()] = None,
) -> SitePage:
    rows = await service.list_sites(
        ctx, after=decode_cursor(cursor), limit=limit, legal_entity_id=legal_entity_id
    )
    data = [_site(r) for r in rows[:limit]]
    return SitePage(
        data=data, page=page_info([d.id for d in data], limit, has_more=len(rows) > limit)
    )


@router.post(
    "/sites", status_code=status.HTTP_201_CREATED, openapi_extra=_perm("org:manage", "write", "LE")
)
async def create_site(ctx: Ctx, body: SiteCreate, response: Response) -> SiteOut:
    out = _site(await service.create_site(ctx, body))
    set_etag(response, out.version)
    return out


@router.get("/sites/{site_id}", openapi_extra=_perm("org:read", "read", "S"))
async def get_site(ctx: Ctx, site_id: uuid.UUID, response: Response) -> SiteOut:
    out = _site(await service.get_site(ctx, site_id))
    set_etag(response, out.version)
    return out


@router.patch("/sites/{site_id}", openapi_extra=_perm("org:manage", "write", "S"))
async def update_site(
    ctx: Ctx, site_id: uuid.UUID, body: SiteUpdate, response: Response, if_match: IfMatch = None
) -> SiteOut:
    out = _site(await service.update_site(ctx, site_id, body, required_version(if_match)))
    set_etag(response, out.version)
    return out


@router.post("/sites/{site_id}:archive", openapi_extra=_perm("org:manage", "write", "S"))
async def archive_site(
    ctx: Ctx, site_id: uuid.UUID, response: Response, if_match: IfMatch = None
) -> SiteOut:
    out = _site(await service.archive_site(ctx, site_id, required_version(if_match)))
    set_etag(response, out.version)
    return out
