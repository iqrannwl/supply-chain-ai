"""What other business modules may use from warehouses (repository rule 5).

Identity uses ``grant_scope`` to validate warehouse-scoped role assignments. Inventory
(Prompt 14) uses the location checks before posting stock and marks locations it has used.
"""

import uuid
from typing import Any

from sqlalchemy import func, select, update

from scai.platform.database import DbRow
from scai.platform.security.context import RequestContext
from scai.platform.security.principal import ResourceScope
from scai.shared.errors import ApiError, ErrorCode, FieldError
from scai.warehouses import service
from scai.warehouses.tables import location

__all__ = [
    "find_warehouse",
    "grant_scope",
    "mark_referenced",
    "require_stockable_location",
    "warehouse_scope",
]


async def find_warehouse(ctx: RequestContext, warehouse_id: uuid.UUID) -> DbRow | None:
    """No authorization: callers check the caller's scope with ``warehouse_scope``."""
    return await service.find(ctx, warehouse_id)


def warehouse_scope(row: Any) -> ResourceScope:
    return service.scope_of(row)


async def grant_scope(ctx: RequestContext, warehouse_id: uuid.UUID) -> ResourceScope | None:
    """Where a warehouse-scoped role assignment would sit, or None when the warehouse does not
    exist in this tenant or is archived."""
    row = await service.find(ctx, warehouse_id)
    if row is None or row.status == "archived":
        return None
    return service.scope_of(row)


def _unprocessable(code: ErrorCode, title: str, field: str, message: str) -> ApiError:
    return ApiError(422, code, title, errors=[FieldError(field=field, code=code, message=message)])


async def require_stockable_location(
    ctx: RequestContext, warehouse_id: uuid.UUID, location_id: uuid.UUID, field: str
) -> DbRow:
    """A location stock may be posted to: in this warehouse, active and stockable, in an active
    warehouse."""
    wh = await service.find(ctx, warehouse_id)
    if wh is None or wh.status != "active":
        raise _unprocessable(
            ErrorCode.INVALID_STATE_TRANSITION,
            "Warehouse not active",
            field,
            "the warehouse is not active",
        )
    row = (
        await ctx.db.execute(
            select(location).where(
                location.c.tenant_id == ctx.principal.tenant_id,
                location.c.warehouse_id == warehouse_id,
                location.c.id == location_id,
            )
        )
    ).one_or_none()
    if row is None:
        raise _unprocessable(
            ErrorCode.NOT_FOUND, "Not found", field, "no location with this id here"
        )
    if not row.is_active or not row.is_stockable:
        raise _unprocessable(
            ErrorCode.VALIDATION_ERROR,
            "Location not stockable",
            field,
            f"{row.full_path_code} is {'inactive' if not row.is_active else 'not stockable'}",
        )
    return row


async def mark_referenced(ctx: RequestContext, location_ids: list[uuid.UUID]) -> None:
    """Called by inventory in the same transaction as the first stock movement that uses these
    locations. From then on they are never deleted, renamed or moved (FR-WH-03)."""
    if not location_ids:
        return
    await ctx.db.execute(
        update(location)
        .where(
            location.c.tenant_id == ctx.principal.tenant_id,
            location.c.id.in_(location_ids),
            location.c.referenced_at.is_(None),
        )
        .values(referenced_at=func.now())
    )
