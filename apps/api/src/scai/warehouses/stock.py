"""What the warehouse rules need to know about stock (FR-WH-03, endpoint catalogue §4).

The inventory module (Prompt 14) owns stock balances and replaces these with queries on them.
Until then no location holds stock, so nothing is blocked; the call sites, error codes and tests
for the blocked case are in place already.
"""

import uuid

from scai.platform.security.context import RequestContext


async def locations_with_stock(
    ctx: RequestContext, location_ids: list[uuid.UUID]
) -> set[uuid.UUID]:
    """The given locations that hold a non-zero balance in any stock state."""
    del ctx, location_ids
    return set()


async def warehouse_has_stock(ctx: RequestContext, warehouse_id: uuid.UUID) -> bool:
    del ctx, warehouse_id
    return False
