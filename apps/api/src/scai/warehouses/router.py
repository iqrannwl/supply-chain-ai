"""Warehouse and location endpoints (endpoint catalogue §4).

Routers only translate HTTP; services decide. Changes need ``If-Match`` with the resource's own
version; creates accept an optional ``Idempotency-Key``. Scope ``WH`` means a grant on the
tenant, the warehouse's legal entity, its site or the warehouse itself covers the call.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query, Request, Response, status
from fastapi.responses import JSONResponse

from scai.identity.dependencies import Ctx
from scai.platform import idempotency
from scai.platform.concurrency import required_version, set_etag
from scai.platform.idempotency import IdempotencyKey
from scai.platform.pagination import Cursor, Limit, PageInfo, decode_keyset, encode_keyset
from scai.warehouses import locations, service
from scai.warehouses.locations import LocationView
from scai.warehouses.schemas import (
    Level,
    LocationBulkCreate,
    LocationBulkResult,
    LocationCreate,
    LocationOut,
    LocationPage,
    LocationRef,
    LocationUpdate,
    Ref,
    WarehouseCreate,
    WarehouseOut,
    WarehousePage,
    WarehouseStatus,
    WarehouseUpdate,
)
from scai.warehouses.service import Action, WarehouseView

router = APIRouter(prefix="/api/v1", tags=["warehouses"])
IfMatch = Annotated[str | None, Header(alias="If-Match")]


def _perm(code: str, access: str, scope: str) -> dict[str, Any]:
    return {"x-permission": code, "x-access": access, "x-scope": scope}


READ = _perm("warehouse:read", "read", "WH")
CREATE = _perm("warehouse:manage", "write", "S")
MANAGE = _perm("warehouse:manage", "write", "WH")
LOCATIONS = _perm("location:manage", "write", "WH")


# ---------------------------------------------------------------- mapping


def warehouse_out(v: WarehouseView) -> WarehouseOut:
    m = v.row._mapping

    def ref(column: str) -> LocationRef | None:
        found = v.system_locations.get(m[column]) if m[column] else None
        if found is None:
            return None
        return LocationRef(id=found.id, code=found.code, full_path_code=found.full_path_code)

    return WarehouseOut(
        id=m["id"],
        version=m["version"],
        created_at=m["created_at"],
        updated_at=m["updated_at"],
        code=m["code"],
        name=m["name"],
        timezone=m["timezone"],
        status=m["status"],
        site=Ref(id=m["site_id"], code=m["site_code"], name=m["site_name"]),
        legal_entity_id=m["legal_entity_id"],
        default_receiving_location=ref("default_receiving_location_id"),
        default_quarantine_location=ref("default_quarantine_location_id"),
        transit_location=ref("transit_location_id"),
    )


def location_out(v: LocationView) -> LocationOut:
    return LocationOut.model_validate(v.row._mapping)


def _etag[T: WarehouseOut | LocationOut](response: Response, out: T) -> T:
    set_etag(response, out.version)
    return out


# ---------------------------------------------------------------- warehouses


@router.get("/warehouses", openapi_extra=READ)
async def list_warehouses(
    ctx: Ctx,
    limit: Limit = 50,
    cursor: Cursor = None,
    q: Annotated[
        str | None, Query(min_length=1, max_length=100, description="Code or name contains")
    ] = None,
    status_: Annotated[
        list[WarehouseStatus] | None,
        Query(alias="status", description="Default: active and inactive"),
    ] = None,
    site_id: uuid.UUID | None = None,
) -> WarehousePage:
    """Only warehouses inside the caller's ``warehouse:read`` scopes; sorted by code."""
    views = await service.list_warehouses(
        ctx,
        q=q,
        statuses=list(status_ or ["active", "inactive"]),
        site_id=site_id,
        after=decode_keyset(cursor),
        limit=limit,
    )
    next_cursor = None
    if len(views) > limit:
        next_cursor = encode_keyset(*service.cursor_for(views[limit - 1].row))
    return WarehousePage(
        data=[warehouse_out(v) for v in views[:limit]],
        page=PageInfo(next_cursor=next_cursor, limit=limit),
    )


@router.post(
    "/warehouses",
    status_code=status.HTTP_201_CREATED,
    response_model=WarehouseOut,
    openapi_extra=CREATE,
    responses={409: {"description": "DUPLICATE_CODE"}},
)
async def create_warehouse(
    ctx: Ctx, request: Request, body: WarehouseCreate, idempotency_key: IdempotencyKey = None
) -> JSONResponse:
    """Create a warehouse with its receiving, quarantine and transit system locations."""

    async def produce() -> WarehouseOut:
        return warehouse_out(await service.create_warehouse(ctx, body))

    return await idempotency.run(ctx, request, idempotency_key, body, 201, produce)


@router.get("/warehouses/{warehouse_id}", openapi_extra=READ)
async def get_warehouse(ctx: Ctx, warehouse_id: uuid.UUID, response: Response) -> WarehouseOut:
    return _etag(response, warehouse_out(await service.get_warehouse(ctx, warehouse_id)))


@router.patch("/warehouses/{warehouse_id}", openapi_extra=MANAGE)
async def update_warehouse(
    ctx: Ctx,
    warehouse_id: uuid.UUID,
    body: WarehouseUpdate,
    response: Response,
    if_match: IfMatch = None,
) -> WarehouseOut:
    """Name and timezone. The code and site never change."""
    v = await service.update_warehouse(ctx, warehouse_id, body, required_version(if_match))
    return _etag(response, warehouse_out(v))


_ACTIONS: dict[str, str] = {
    "deactivate": "Active → inactive: no new stock transactions. Blocked while it holds stock.",
    "reactivate": "Inactive → active.",
    "archive": "Active or inactive → archived (final, read-only). Blocked while it holds stock.",
}


def _status_route(action: Action) -> Any:
    async def handler(
        ctx: Ctx, warehouse_id: uuid.UUID, response: Response, if_match: IfMatch = None
    ) -> WarehouseOut:
        v = await service.change_status(ctx, warehouse_id, action, required_version(if_match))
        return _etag(response, warehouse_out(v))

    handler.__name__ = f"{action}_warehouse"
    handler.__doc__ = _ACTIONS[action]
    return handler


for _action in _ACTIONS:
    router.add_api_route(
        f"/warehouses/{{warehouse_id}}:{_action}",
        _status_route(_action),  # type: ignore[arg-type]
        methods=["POST"],
        response_model=WarehouseOut,
        openapi_extra=MANAGE,
    )


# ---------------------------------------------------------------- locations


@router.get("/warehouses/{warehouse_id}/locations", openapi_extra=READ)
async def list_locations(
    ctx: Ctx,
    warehouse_id: uuid.UUID,
    limit: Limit = 100,
    cursor: Cursor = None,
    parent_id: Annotated[uuid.UUID | None, Query(description="Children of this location")] = None,
    top_level: Annotated[bool, Query(description="Only locations without a parent")] = False,
    level: Annotated[list[Level] | None, Query()] = None,
    q: Annotated[
        str | None, Query(min_length=1, max_length=100, description="Path code or name contains")
    ] = None,
    is_active: bool | None = None,
) -> LocationPage:
    """Sorted by full path code."""
    views = await locations.list_locations(
        ctx,
        warehouse_id,
        parent_id=parent_id,
        top_level=top_level,
        levels=list(level or []),
        q=q,
        is_active=is_active,
        after=decode_keyset(cursor),
        limit=limit,
    )
    next_cursor = None
    if len(views) > limit:
        next_cursor = encode_keyset(*locations.cursor_for(views[limit - 1].row))
    return LocationPage(
        data=[location_out(v) for v in views[:limit]],
        page=PageInfo(next_cursor=next_cursor, limit=limit),
    )


@router.post(
    "/warehouses/{warehouse_id}/locations",
    status_code=status.HTTP_201_CREATED,
    response_model=LocationOut,
    openapi_extra=LOCATIONS,
    responses={409: {"description": "DUPLICATE_CODE"}},
)
async def create_location(
    ctx: Ctx,
    warehouse_id: uuid.UUID,
    request: Request,
    body: LocationCreate,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    """A parent must rank above its child: zone > aisle > rack > bin (levels may be skipped)."""

    async def produce() -> LocationOut:
        return location_out(await locations.create_location(ctx, warehouse_id, body))

    return await idempotency.run(ctx, request, idempotency_key, body, 201, produce)


@router.post(
    "/warehouses/{warehouse_id}/locations:bulk-create",
    status_code=status.HTTP_201_CREATED,
    response_model=LocationBulkResult,
    openapi_extra=LOCATIONS,
    responses={409: {"description": "DUPLICATE_CODE: some codes already exist; nothing created"}},
)
async def bulk_create_locations(
    ctx: Ctx,
    warehouse_id: uuid.UUID,
    request: Request,
    body: LocationBulkCreate,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    """Up to 200 numbered locations under one parent, all or nothing."""

    async def produce() -> LocationBulkResult:
        created = await locations.bulk_create(ctx, warehouse_id, body)
        return LocationBulkResult(data=[location_out(v) for v in created])

    return await idempotency.run(ctx, request, idempotency_key, body, 201, produce)


@router.get("/warehouses/{warehouse_id}/locations/{location_id}", openapi_extra=READ)
async def get_location(
    ctx: Ctx, warehouse_id: uuid.UUID, location_id: uuid.UUID, response: Response
) -> LocationOut:
    v = await locations.get_location(ctx, warehouse_id, location_id)
    return _etag(response, location_out(v))


@router.patch("/warehouses/{warehouse_id}/locations/{location_id}", openapi_extra=LOCATIONS)
async def update_location(
    ctx: Ctx,
    warehouse_id: uuid.UUID,
    location_id: uuid.UUID,
    body: LocationUpdate,
    response: Response,
    if_match: IfMatch = None,
) -> LocationOut:
    """Renaming or moving recomputes the path codes of everything below. Refused with
    ``LOCATION_REFERENCED`` once inventory has used the location or one below it."""
    v = await locations.update_location(
        ctx, warehouse_id, location_id, body, required_version(if_match)
    )
    return _etag(response, location_out(v))


@router.post(
    "/warehouses/{warehouse_id}/locations/{location_id}:deactivate", openapi_extra=LOCATIONS
)
async def deactivate_location(
    ctx: Ctx,
    warehouse_id: uuid.UUID,
    location_id: uuid.UUID,
    response: Response,
    if_match: IfMatch = None,
) -> LocationOut:
    """Needs every child inactive and a zero balance (``LOCATION_HAS_STOCK``)."""
    v = await locations.deactivate_location(
        ctx, warehouse_id, location_id, required_version(if_match)
    )
    return _etag(response, location_out(v))


@router.post(
    "/warehouses/{warehouse_id}/locations/{location_id}:reactivate", openapi_extra=LOCATIONS
)
async def reactivate_location(
    ctx: Ctx,
    warehouse_id: uuid.UUID,
    location_id: uuid.UUID,
    response: Response,
    if_match: IfMatch = None,
) -> LocationOut:
    """Needs an active parent."""
    v = await locations.reactivate_location(
        ctx, warehouse_id, location_id, required_version(if_match)
    )
    return _etag(response, location_out(v))


@router.delete(
    "/warehouses/{warehouse_id}/locations/{location_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    openapi_extra=LOCATIONS,
)
async def delete_location(
    ctx: Ctx, warehouse_id: uuid.UUID, location_id: uuid.UUID, if_match: IfMatch = None
) -> None:
    """Only a location inventory never used, with no children and not a system location."""
    await locations.delete_location(ctx, warehouse_id, location_id, required_version(if_match))
