"""What other business modules may use from suppliers (repository rule 5).

Later prompts call these checks before putting a supplier on an RFQ or a PO.
"""

import uuid
from typing import Any

from sqlalchemy import Select, select

from scai.catalog import api as catalog
from scai.platform.database import DbRow
from scai.platform.security.context import RequestContext
from scai.shared.errors import ApiError, ErrorCode, FieldError
from scai.suppliers import crossrefs, service
from scai.suppliers.tables import supplier_category

__all__ = ["find_supplier", "product_ids_for_supplier", "require_approved", "require_category"]


async def find_supplier(ctx: RequestContext, supplier_id: uuid.UUID) -> DbRow | None:
    return await service.find(ctx, supplier_id)


def product_ids_for_supplier(ctx: RequestContext, supplier_id: uuid.UUID) -> Select[Any]:
    return crossrefs.product_ids_for_supplier(ctx, supplier_id)


def _unprocessable(code: ErrorCode, title: str, field: str, message: str) -> ApiError:
    return ApiError(422, code, title, errors=[FieldError(field=field, code=code, message=message)])


async def require_approved(ctx: RequestContext, supplier_id: uuid.UUID, field: str) -> DbRow:
    """FR-SUP-02: only approved suppliers can be invited to RFQs or receive POs."""
    row = await service.find(ctx, supplier_id)
    if row is None:
        raise _unprocessable(ErrorCode.NOT_FOUND, "Not found", field, "no supplier with this id")
    if row.status != "approved":
        raise _unprocessable(
            ErrorCode.SUPPLIER_NOT_APPROVED,
            "Supplier not approved",
            field,
            f"{row.code} is {row.status}",
        )
    return row


async def require_category(
    ctx: RequestContext, supplier_id: uuid.UUID, category_id: uuid.UUID, field: str
) -> None:
    """FR-PRC-04 (where configured): the supplier must be approved for the line's category or
    one of its parent categories."""
    target = await catalog.find_category(ctx, category_id)
    links = (
        await ctx.db.execute(
            select(supplier_category.c.category_id).where(
                supplier_category.c.tenant_id == ctx.principal.tenant_id,
                supplier_category.c.supplier_id == supplier_id,
            )
        )
    ).all()
    for link in links:
        approved = await catalog.find_category(ctx, link.category_id)
        if target is not None and approved is not None and target.path.startswith(approved.path):
            return
    raise _unprocessable(
        ErrorCode.SUPPLIER_CATEGORY_NOT_APPROVED,
        "Supplier not approved for category",
        field,
        "the supplier is not approved for this product's category",
    )
