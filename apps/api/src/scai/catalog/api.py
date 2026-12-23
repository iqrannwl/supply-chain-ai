"""What other business modules may use from the catalog (repository rule 5).

Everything here is read-only and tenant-scoped through the caller's request context; callers
check their own permissions. Other modules never import catalog internals directly.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import and_, select

from scai.catalog import categories, products
from scai.catalog.quantities import DecimalStr
from scai.catalog.schemas import Code, Currency, Quantity, Ref
from scai.catalog.tables import product_uom, uom
from scai.platform.database import DbRow
from scai.platform.security.context import RequestContext

__all__ = [
    "Code",
    "Currency",
    "DecimalStr",
    "ProductUnit",
    "Quantity",
    "Ref",
    "find_category",
    "find_product",
    "product_unit",
    "require_orderable",
]

require_orderable = products.require_orderable


async def find_product(ctx: RequestContext, product_id: uuid.UUID) -> DbRow | None:
    """The product row (id, sku, name, status, ...) or None if it is not in the tenant."""
    return await products.find(ctx, product_id)


async def find_category(ctx: RequestContext, category_id: uuid.UUID) -> DbRow | None:
    return await categories.find(ctx, category_id)


@dataclass(frozen=True)
class ProductUnit:
    uom_id: uuid.UUID
    code: str
    name: str
    factor_to_base: DecimalStr
    purpose: tuple[str, ...]


async def product_unit(
    ctx: RequestContext, product_id: uuid.UUID, uom_id: uuid.UUID
) -> ProductUnit | None:
    """The product's unit ``uom_id`` if the product has it, else None."""
    row = (
        await ctx.db.execute(
            select(product_uom, uom.c.code.label("u_code"), uom.c.name.label("u_name"))
            .join(
                uom,
                and_(uom.c.tenant_id == product_uom.c.tenant_id, uom.c.id == product_uom.c.uom_id),
            )
            .where(
                product_uom.c.tenant_id == ctx.principal.tenant_id,
                product_uom.c.product_id == product_id,
                product_uom.c.uom_id == uom_id,
            )
        )
    ).one_or_none()
    if row is None:
        return None
    return ProductUnit(row.uom_id, row.u_code, row.u_name, row.factor_to_base, tuple(row.purpose))
