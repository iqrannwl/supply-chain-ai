"""Supplier product cross-references (FR-CAT-04): which supplier sells which product, under
which supplier SKU, purchase unit, pack size, MOQ and lead time.

- The purchase unit must be one of the product's units with the ``purchase`` purpose
  (``UOM_NOT_ALLOWED``).
- A supplier SKU is unique per supplier ignoring case (``DUPLICATE_CODE``).
- At most one preferred supplier per product: marking one preferred clears the others.
- ``last_quoted_*`` is read-only here; accepted quotations set it (Prompt 18).
- Cross-references are never deleted; they become ``inactive``.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, func, select, update
from sqlalchemy.exc import IntegrityError

from scai.audit import recorder
from scai.catalog import api as catalog
from scai.platform.concurrency import version_conflict
from scai.platform.database import DbRow
from scai.platform.problems import conflict, duplicate, field_error
from scai.platform.security.authz import not_found, require_permission, require_tenant_wide
from scai.platform.security.context import RequestContext
from scai.platform.security.permissions import Permission
from scai.shared.errors import ApiError, ErrorCode, FieldError
from scai.shared.ids import uuid7
from scai.suppliers import service
from scai.suppliers.schemas import SupplierProductCreate, SupplierProductUpdate
from scai.suppliers.tables import supplier, supplier_product

spc = supplier_product.c


@dataclass(frozen=True)
class CrossRefView:
    row: DbRow
    supplier: DbRow
    product: DbRow
    purchase_uom: catalog.ProductUnit | None


async def _view(ctx: RequestContext, row: DbRow) -> CrossRefView:
    sup = await service.find(ctx, row.supplier_id)
    product = await catalog.find_product(ctx, row.product_id)
    if sup is None or product is None:  # pragma: no cover - guaranteed by foreign keys
        raise not_found("supplier_product", row.id)
    unit = await catalog.product_unit(ctx, row.product_id, row.purchase_uom_id)
    return CrossRefView(row, sup, product, unit)


async def _find(ctx: RequestContext, crossref_id: uuid.UUID, *, lock: bool = False) -> DbRow | None:
    query = select(supplier_product).where(
        spc.tenant_id == ctx.principal.tenant_id, spc.id == crossref_id
    )
    if lock:
        query = query.with_for_update()
    return (await ctx.db.execute(query)).one_or_none()


def _read(ctx: RequestContext) -> None:
    require_permission(ctx.principal, Permission.SUPPLIER_READ)


async def list_for_supplier(ctx: RequestContext, supplier_id: uuid.UUID) -> list[CrossRefView]:
    _read(ctx)
    if await service.find(ctx, supplier_id) is None:
        raise not_found("supplier", supplier_id)
    rows = (
        await ctx.db.execute(
            select(supplier_product)
            .where(spc.tenant_id == ctx.principal.tenant_id, spc.supplier_id == supplier_id)
            .order_by(func.lower(spc.supplier_sku))
        )
    ).all()
    return [await _view(ctx, r) for r in rows]


async def list_for_product(ctx: RequestContext, product_id: uuid.UUID) -> list[CrossRefView]:
    _read(ctx)
    if await catalog.find_product(ctx, product_id) is None:
        raise not_found("product", product_id)
    rows = (
        await ctx.db.execute(
            select(supplier_product)
            .join(
                supplier,
                (supplier.c.tenant_id == spc.tenant_id) & (supplier.c.id == spc.supplier_id),
            )
            .where(spc.tenant_id == ctx.principal.tenant_id, spc.product_id == product_id)
            .order_by(spc.is_preferred.desc(), func.lower(supplier.c.code))
        )
    ).all()
    return [await _view(ctx, r) for r in rows]


def product_ids_for_supplier(ctx: RequestContext, supplier_id: uuid.UUID) -> Select[Any]:
    """Subquery for the product list's ``supplier_id`` filter (FR-CAT-06)."""
    return select(spc.product_id).where(
        spc.tenant_id == ctx.principal.tenant_id, spc.supplier_id == supplier_id
    )


async def _purchase_unit(
    ctx: RequestContext, product_id: uuid.UUID, uom_id: uuid.UUID
) -> catalog.ProductUnit:
    unit = await catalog.product_unit(ctx, product_id, uom_id)
    if unit is None or "purchase" not in unit.purpose:
        raise ApiError(
            422,
            ErrorCode.UOM_NOT_ALLOWED,
            "Unit not allowed",
            errors=[
                FieldError(
                    field="purchase_uom_id",
                    code=ErrorCode.UOM_NOT_ALLOWED,
                    message="must be one of the product's purchase units",
                )
            ],
        )
    return unit


async def _clear_preferred(ctx: RequestContext, product_id: uuid.UUID) -> None:
    await ctx.db.execute(
        update(supplier_product)
        .where(
            spc.tenant_id == ctx.principal.tenant_id,
            spc.product_id == product_id,
            spc.is_preferred,
        )
        .values(is_preferred=False, version=spc.version + 1, updated_at=func.now())
    )


async def create(
    ctx: RequestContext, supplier_id: uuid.UUID, body: SupplierProductCreate
) -> CrossRefView:
    require_tenant_wide(ctx.principal, Permission.SUPPLIER_UPDATE)
    sup = await service.find(ctx, supplier_id)
    if sup is None:
        raise not_found("supplier", supplier_id)
    if sup.status == "archived":
        raise conflict("the supplier is archived")
    product = await catalog.find_product(ctx, body.product_id)
    if product is None or product.status == "archived":
        raise field_error(
            "product_id", "no product with this id that is not archived", ErrorCode.NOT_FOUND
        )
    await _purchase_unit(ctx, body.product_id, body.purchase_uom_id)
    if body.is_preferred:
        await _clear_preferred(ctx, body.product_id)
    crossref_id, user = uuid7(), ctx.principal.user_id
    try:
        row = (
            await ctx.db.execute(
                supplier_product.insert()
                .values(
                    id=crossref_id,
                    tenant_id=ctx.principal.tenant_id,
                    supplier_id=supplier_id,
                    created_by=user,
                    updated_by=user,
                    **body.model_dump(),
                )
                .returning(supplier_product)
            )
        ).one()
    except IntegrityError as exc:
        raise (
            duplicate(exc, "supplier_product_sku_uq", "supplier_sku", ErrorCode.DUPLICATE_CODE)
            or exc
        ) from None
    await recorder.record(
        ctx,
        "supplier.product_added",
        "supplier",
        supplier_id,
        change_summary={
            "supplier_product_id": crossref_id,
            "product_sku": product.sku,
            "supplier_sku": body.supplier_sku,
        },
    )
    return await _view(ctx, row)


async def update_crossref(
    ctx: RequestContext,
    supplier_id: uuid.UUID,
    crossref_id: uuid.UUID,
    body: SupplierProductUpdate,
    version: int,
) -> CrossRefView:
    require_tenant_wide(ctx.principal, Permission.SUPPLIER_UPDATE)
    current = await _find(ctx, crossref_id, lock=True)
    if current is None or current.supplier_id != supplier_id:
        raise not_found("supplier_product", crossref_id)
    if current.version != version:
        raise version_conflict(current.version)
    values = {k: getattr(body, k) for k in body.model_fields_set}
    for required in ("supplier_sku", "purchase_uom_id", "pack_size", "is_preferred", "status"):
        if required in values and values[required] is None:
            raise field_error(required, f"{required} cannot be cleared")
    changed = {k: v for k, v in values.items() if getattr(current, k) != v}
    if not changed:
        return await _view(ctx, current)
    if "purchase_uom_id" in changed:
        await _purchase_unit(ctx, current.product_id, changed["purchase_uom_id"])
    if changed.get("is_preferred"):
        await _clear_preferred(ctx, current.product_id)
    try:
        row = (
            await ctx.db.execute(
                update(supplier_product)
                .where(spc.tenant_id == ctx.principal.tenant_id, spc.id == crossref_id)
                .values(
                    version=spc.version + 1,
                    updated_at=func.now(),
                    updated_by=ctx.principal.user_id,
                    **changed,
                )
                .returning(supplier_product)
            )
        ).one()
    except IntegrityError as exc:
        raise (
            duplicate(exc, "supplier_product_sku_uq", "supplier_sku", ErrorCode.DUPLICATE_CODE)
            or exc
        ) from None
    await recorder.record(
        ctx,
        "supplier.product_changed",
        "supplier",
        supplier_id,
        change_summary={"supplier_product_id": crossref_id, "fields": sorted(changed)},
    )
    return await _view(ctx, row)
