"""Units of measure (FR-CAT-03): tenant-defined code, name and allowed decimal places."""

import uuid
from typing import Any

from sqlalchemy import exists, func, select, update
from sqlalchemy.exc import IntegrityError

from scai.audit import recorder
from scai.catalog.common import P, conflict, duplicate, require_read, require_write
from scai.catalog.schemas import UomCreate, UomUpdate
from scai.catalog.tables import product, product_uom, uom
from scai.platform.concurrency import version_conflict
from scai.platform.database import DbRow
from scai.platform.security.authz import not_found
from scai.platform.security.context import RequestContext
from scai.shared.errors import ErrorCode
from scai.shared.ids import uuid7


def _tenant(ctx: RequestContext) -> Any:
    return uom.c.tenant_id == ctx.principal.tenant_id


async def find(ctx: RequestContext, uom_id: uuid.UUID, *, lock: bool = False) -> DbRow | None:
    query = select(uom).where(_tenant(ctx), uom.c.id == uom_id)
    if lock:
        query = query.with_for_update()
    return (await ctx.db.execute(query)).one_or_none()


async def list_uoms(
    ctx: RequestContext, *, after: uuid.UUID | None, limit: int, include_archived: bool
) -> list[DbRow]:
    require_read(ctx)
    query = select(uom).where(_tenant(ctx))
    if not include_archived:
        query = query.where(uom.c.status == "active")
    if after is not None:
        query = query.where(uom.c.id > after)
    return list((await ctx.db.execute(query.order_by(uom.c.id).limit(limit + 1))).all())


async def get_uom(ctx: RequestContext, uom_id: uuid.UUID) -> DbRow:
    require_read(ctx)
    row = await find(ctx, uom_id)
    if row is None:
        raise not_found("uom", uom_id)
    return row


async def create_uom(ctx: RequestContext, body: UomCreate) -> DbRow:
    require_write(ctx, P.CATALOG_MANAGE)
    uom_id = uuid7()
    try:
        row = (
            await ctx.db.execute(
                uom.insert()
                .values(
                    id=uom_id,
                    tenant_id=ctx.principal.tenant_id,
                    created_by=ctx.principal.user_id,
                    updated_by=ctx.principal.user_id,
                    **body.model_dump(),
                )
                .returning(uom)
            )
        ).one()
    except IntegrityError as exc:
        raise duplicate(exc, "uom_code_uq", "code", ErrorCode.DUPLICATE_CODE) or exc from None
    await recorder.record(
        ctx, "catalog.uom_created", "uom", uom_id, change_summary=body.model_dump()
    )
    return row


async def _in_use(ctx: RequestContext, uom_id: uuid.UUID) -> bool:
    used = select(product_uom.c.id).where(
        product_uom.c.tenant_id == ctx.principal.tenant_id,
        product_uom.c.uom_id == uom_id,
        exists().where(
            product.c.tenant_id == product_uom.c.tenant_id,
            product.c.id == product_uom.c.product_id,
            product.c.status != "archived",
        ),
    )
    return bool((await ctx.db.execute(select(exists(used)))).scalar_one())


async def _save(ctx: RequestContext, current: DbRow, version: int, values: dict[str, Any]) -> DbRow:
    row = (
        await ctx.db.execute(
            update(uom)
            .where(_tenant(ctx), uom.c.id == current.id, uom.c.version == version)
            .values(
                version=uom.c.version + 1,
                updated_at=func.now(),
                updated_by=ctx.principal.user_id,
                **values,
            )
            .returning(uom)
        )
    ).one_or_none()
    if row is None:
        raise version_conflict(current.version)
    return row


async def update_uom(
    ctx: RequestContext, uom_id: uuid.UUID, body: UomUpdate, version: int
) -> DbRow:
    require_write(ctx, P.CATALOG_MANAGE)
    current = await find(ctx, uom_id, lock=True)
    if current is None:
        raise not_found("uom", uom_id)
    if current.version != version:
        raise version_conflict(current.version)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if not changes:
        return current
    places = changes.get("decimal_places")
    if places is not None and places < current.decimal_places and await _in_use(ctx, uom_id):
        raise conflict(
            "decimal places cannot be reduced while products use this unit; "
            "existing quantities may have more decimals"
        )
    row = await _save(ctx, current, version, changes)
    await recorder.record(
        ctx,
        "catalog.uom_updated",
        "uom",
        uom_id,
        change_summary={k: {"old": getattr(current, k), "new": v} for k, v in changes.items()},
    )
    return row


async def archive_uom(ctx: RequestContext, uom_id: uuid.UUID, version: int) -> DbRow:
    require_write(ctx, P.CATALOG_MANAGE)
    current = await find(ctx, uom_id, lock=True)
    if current is None:
        raise not_found("uom", uom_id)
    if current.status == "archived":
        raise conflict("the unit is already archived")
    if current.version != version:
        raise version_conflict(current.version)
    if await _in_use(ctx, uom_id):
        raise conflict("products that are not archived still use this unit")
    row = await _save(ctx, current, version, {"status": "archived"})
    await recorder.record(ctx, "catalog.uom_archived", "uom", uom_id)
    return row
