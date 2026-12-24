"""Warehouses (FR-WH-04, endpoint catalogue §4).

Rules enforced here (the database backs up uniqueness and shape):

- A warehouse belongs to an active site; its legal entity is the site's. Its code is unique in
  the tenant ignoring case (``DUPLICATE_CODE``) and never changes, because location path codes
  start with it. The timezone defaults to the site's.
- Creating a warehouse also creates its receiving, quarantine and transit system locations and
  links them as the warehouse defaults, in the same transaction (FR-WH-04, TC-WH-04).
- Status: active ⇄ inactive, either → archived (final). Deactivating or archiving is refused
  while the warehouse holds stock (``WAREHOUSE_HAS_STOCK``). An archived warehouse and its
  locations no longer change.

Who may act comes from the server-side principal: ``warehouse:read`` and ``warehouse:manage``
are scoped — a grant on the tenant, the legal entity, the site or the warehouse itself covers it.
Warehouses outside every read scope are reported as not found, in lists (SQL filter) and by id.
"""

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import Select, and_, false, func, or_, select, true, tuple_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql import ColumnElement

from scai.audit import recorder
from scai.platform import outbox
from scai.platform.concurrency import version_conflict
from scai.platform.database import DbRow
from scai.platform.problems import conflict, duplicate, field_error
from scai.platform.security.authz import (
    Target,
    authorize_action,
    authorize_read,
    not_found,
    require_permission,
)
from scai.platform.security.context import RequestContext
from scai.platform.security.permissions import Permission
from scai.platform.security.principal import ResourceScope, ScopeFilter
from scai.shared.errors import ApiError, ErrorCode, FieldError
from scai.shared.ids import uuid7
from scai.tenancy import repository as tenancy_repo
from scai.tenancy.tables import site
from scai.warehouses import stock
from scai.warehouses.schemas import WarehouseCreate, WarehouseUpdate
from scai.warehouses.tables import location, warehouse

EVENT_SCHEMAS = Path(__file__).parent / "events" / "schemas"
WAREHOUSE_CREATED = outbox.register(
    "warehouse.created", 1, EVENT_SCHEMAS / "warehouse.created.v1.json"
)
WAREHOUSE_UPDATED = outbox.register(
    "warehouse.updated", 1, EVENT_SCHEMAS / "warehouse.updated.v1.json"
)
WAREHOUSE_STATUS_CHANGED = outbox.register(
    "warehouse.status_changed", 1, EVENT_SCHEMAS / "warehouse.status_changed.v1.json"
)

Action = Literal["deactivate", "reactivate", "archive"]
wc = warehouse.c
lc = location.c

# System locations created with every warehouse: (system_type, code, name, warehouse column).
SYSTEM_LOCATIONS: tuple[tuple[str, str, str, str], ...] = (
    ("receiving", "RECEIVING", "Receiving", "default_receiving_location_id"),
    ("quarantine", "QUARANTINE", "Quarantine", "default_quarantine_location_id"),
    ("transit", "TRANSIT", "Inbound in transit", "transit_location_id"),
)


@dataclass(frozen=True)
class Transition:
    allowed_from: frozenset[str]
    to: str
    blocked_by_stock: bool


TRANSITIONS: dict[str, Transition] = {
    "deactivate": Transition(frozenset({"active"}), "inactive", blocked_by_stock=True),
    "reactivate": Transition(frozenset({"inactive"}), "active", blocked_by_stock=False),
    "archive": Transition(frozenset({"active", "inactive"}), "archived", blocked_by_stock=True),
}


@dataclass(frozen=True)
class WarehouseView:
    row: DbRow  # warehouse columns plus site_code, site_name, legal_entity_id
    system_locations: dict[uuid.UUID, DbRow]  # id → (id, code, full_path_code)


# ---------------------------------------------------------------- scope


def scope_of(row: Any) -> ResourceScope:
    return ResourceScope(
        legal_entity_id=row.legal_entity_id, site_id=row.site_id, warehouse_id=row.id
    )


def target(row: Any) -> Target:
    return Target("warehouse", row.id, scope_of(row))


def visible(f: ScopeFilter) -> ColumnElement[bool]:
    """Warehouses a scope filter covers. Expects ``site`` joined (see ``_query``)."""
    if f.tenant_wide:
        return true()
    conditions: list[ColumnElement[bool]] = []
    if f.legal_entity_ids:
        conditions.append(site.c.legal_entity_id.in_(f.legal_entity_ids))
    if f.site_ids:
        conditions.append(wc.site_id.in_(f.site_ids))
    if f.warehouse_ids:
        conditions.append(wc.id.in_(f.warehouse_ids))
    return or_(*conditions) if conditions else false()


def _query(ctx: RequestContext) -> Select[Any]:
    return (
        select(
            warehouse,
            site.c.code.label("site_code"),
            site.c.name.label("site_name"),
            site.c.legal_entity_id,
        )
        .join(site, and_(site.c.tenant_id == wc.tenant_id, site.c.id == wc.site_id))
        .where(wc.tenant_id == ctx.principal.tenant_id)
    )


# ---------------------------------------------------------------- reads


async def find(ctx: RequestContext, warehouse_id: uuid.UUID, *, lock: bool = False) -> DbRow | None:
    """No authorization: for this module and its facade only. ``lock`` takes FOR NO KEY UPDATE,
    which serializes structural changes to the warehouse's locations without blocking the
    foreign-key checks of other transactions."""
    query = _query(ctx).where(wc.id == warehouse_id)
    if lock:
        query = query.with_for_update(of=warehouse, key_share=True)
    return (await ctx.db.execute(query)).one_or_none()


async def readable(ctx: RequestContext, warehouse_id: uuid.UUID, *, lock: bool = False) -> DbRow:
    """The warehouse if the caller may read it, else 404 (whatever the reason)."""
    require_permission(ctx.principal, Permission.WAREHOUSE_READ)
    row = await find(ctx, warehouse_id, lock=lock)
    if row is None:
        raise not_found("warehouse", warehouse_id)
    authorize_read(ctx.principal, Permission.WAREHOUSE_READ, target(row))
    return row


async def view(ctx: RequestContext, row: DbRow) -> WarehouseView:
    return (await views(ctx, [row]))[0]


async def views(ctx: RequestContext, rows: list[DbRow]) -> list[WarehouseView]:
    ids = [r.id for r in rows]
    found: dict[uuid.UUID, DbRow] = {}
    if ids:
        query = select(lc.id, lc.code, lc.full_path_code).where(
            lc.tenant_id == ctx.principal.tenant_id,
            lc.warehouse_id.in_(ids),
            lc.system_type.is_not(None),
        )
        found = {r.id: r for r in (await ctx.db.execute(query)).all()}
    return [WarehouseView(r, found) for r in rows]


async def get_warehouse(ctx: RequestContext, warehouse_id: uuid.UUID) -> WarehouseView:
    return await view(ctx, await readable(ctx, warehouse_id))


def cursor_for(row: Any) -> tuple[str, uuid.UUID]:
    return str(row.code).lower(), row.id


async def list_warehouses(
    ctx: RequestContext,
    *,
    q: str | None,
    statuses: list[str],
    site_id: uuid.UUID | None,
    after: tuple[str | None, uuid.UUID] | None,
    limit: int,
) -> list[WarehouseView]:
    require_permission(ctx.principal, Permission.WAREHOUSE_READ)
    query = _query(ctx).where(visible(ctx.principal.scope_filter(Permission.WAREHOUSE_READ)))
    if statuses:
        query = query.where(wc.status.in_(statuses))
    if site_id is not None:
        query = query.where(wc.site_id == site_id)
    if q:
        pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(or_(wc.code.ilike(pattern), wc.name.ilike(pattern)))
    key = func.lower(wc.code)
    if after is not None:
        value, last = after
        query = query.where(tuple_(key, wc.id) > tuple_(value or "", last))
    rows = (await ctx.db.execute(query.order_by(key, wc.id).limit(limit + 1))).all()
    return await views(ctx, list(rows))


# ---------------------------------------------------------------- helpers


async def _emit(ctx: RequestContext, event: outbox.EventType, row: Any, **extra: Any) -> None:
    await outbox.emit(
        ctx,
        event,
        aggregate_type="warehouse",
        aggregate_id=row.id,
        aggregate_version=row.version,
        payload={
            "warehouse_id": str(row.id),
            "code": row.code,
            "site_id": str(row.site_id),
            "status": row.status,
            **extra,
        },
    )


async def _for_change(ctx: RequestContext, warehouse_id: uuid.UUID, version: int) -> DbRow:
    current = await readable(ctx, warehouse_id, lock=True)
    authorize_action(
        ctx.principal, Permission.WAREHOUSE_READ, Permission.WAREHOUSE_MANAGE, target(current)
    )
    if current.version != version:
        raise version_conflict(current.version)
    return current


async def _bump(ctx: RequestContext, current: DbRow, values: dict[str, Any]) -> DbRow:
    await ctx.db.execute(
        update(warehouse)
        .where(wc.tenant_id == ctx.principal.tenant_id, wc.id == current.id)
        .values(
            version=wc.version + 1,
            updated_at=func.now(),
            updated_by=ctx.principal.user_id,
            **values,
        )
    )
    row = await find(ctx, current.id)
    if row is None:  # pragma: no cover - the row is locked
        raise version_conflict(current.version)
    return row


# ---------------------------------------------------------------- commands


async def create_warehouse(ctx: RequestContext, body: WarehouseCreate) -> WarehouseView:
    require_permission(ctx.principal, Permission.WAREHOUSE_MANAGE)
    # Only sites where the caller's warehouse:manage applies count: tenant, legal entity or site
    # scope. A warehouse-scoped manager cannot add warehouses.
    parent = await tenancy_repo.find_site(
        ctx, body.site_id, ctx.principal.scope_filter(Permission.WAREHOUSE_MANAGE)
    )
    if parent is None or parent.status != "active":
        raise field_error(
            "site_id",
            "no active site with this id where you manage warehouses",
            ErrorCode.NOT_FOUND,
        )
    same_code = (
        await ctx.db.execute(
            select(wc.id).where(
                wc.tenant_id == ctx.principal.tenant_id, func.lower(wc.code) == body.code.lower()
            )
        )
    ).first()
    if same_code is not None:
        raise duplicate_code()

    tenant, user = ctx.principal.tenant_id, ctx.principal.user_id
    warehouse_id = uuid7()
    system_ids = {system_type: uuid7() for system_type, *_ in SYSTEM_LOCATIONS}
    defaults = {column: system_ids[t] for t, _, _, column in SYSTEM_LOCATIONS}
    try:
        # The defaults point at locations inserted just below; those keys are DEFERRABLE.
        await ctx.db.execute(
            warehouse.insert().values(
                id=warehouse_id,
                tenant_id=tenant,
                site_id=parent.id,
                code=body.code,
                name=body.name,
                timezone=body.timezone or parent.timezone,
                created_by=user,
                updated_by=user,
                **defaults,
            )
        )
    except IntegrityError as exc:
        raise duplicate(exc, "warehouse_code_uq", "code", ErrorCode.DUPLICATE_CODE) or exc from None
    await ctx.db.execute(
        location.insert(),
        [
            {
                "id": system_ids[system_type],
                "tenant_id": tenant,
                "warehouse_id": warehouse_id,
                "parent_id": None,
                "level": "bin",
                "code": code,
                "full_path_code": f"{body.code}-{code}",
                "name": name,
                "system_type": system_type,
                "is_stockable": True,
                "attributes": {},
                "created_by": user,
                "updated_by": user,
            }
            for system_type, code, name, _ in SYSTEM_LOCATIONS
        ],
    )
    row = await find(ctx, warehouse_id)
    if row is None:  # pragma: no cover - inserted above
        raise RuntimeError("warehouse vanished inside its own transaction")
    await recorder.record(
        ctx,
        "warehouse.created",
        "warehouse",
        warehouse_id,
        change_summary={"code": body.code, "site_id": str(parent.id), "timezone": row.timezone},
    )
    await _emit(ctx, WAREHOUSE_CREATED, row)
    return await view(ctx, row)


def duplicate_code(field: str = "code") -> ApiError:
    return ApiError(
        409,
        ErrorCode.DUPLICATE_CODE,
        "Duplicate",
        errors=[
            FieldError(
                field=field, code=ErrorCode.DUPLICATE_CODE, message="this value is already used"
            )
        ],
    )


async def update_warehouse(
    ctx: RequestContext, warehouse_id: uuid.UUID, body: WarehouseUpdate, version: int
) -> WarehouseView:
    current = await _for_change(ctx, warehouse_id, version)
    if current.status == "archived":
        raise conflict("the warehouse is archived and can no longer change")
    values: dict[str, Any] = {}
    for name in ("name", "timezone"):
        if name in body.model_fields_set:
            value = getattr(body, name)
            if value is None:
                raise field_error(name, f"{name} cannot be cleared")
            values[name] = value
    changed = {k: v for k, v in values.items() if getattr(current, k) != v}
    if not changed:
        return await view(ctx, current)
    row = await _bump(ctx, current, changed)
    fields = sorted(changed)
    await recorder.record(
        ctx, "warehouse.updated", "warehouse", warehouse_id, change_summary={"fields": fields}
    )
    await _emit(ctx, WAREHOUSE_UPDATED, row, changed_fields=fields)
    return await view(ctx, row)


async def change_status(
    ctx: RequestContext, warehouse_id: uuid.UUID, action: Action, version: int
) -> WarehouseView:
    rule = TRANSITIONS[action]
    current = await _for_change(ctx, warehouse_id, version)
    if current.status not in rule.allowed_from:
        raise conflict(f"cannot {action} a warehouse that is {current.status}")
    if rule.blocked_by_stock and await stock.warehouse_has_stock(ctx, warehouse_id):
        raise conflict(
            f"the warehouse still holds stock; move or adjust it to zero before you {action} it",
            ErrorCode.WAREHOUSE_HAS_STOCK,
        )
    row = await _bump(ctx, current, {"status": rule.to})
    await recorder.record(
        ctx,
        "warehouse.status_changed",
        "warehouse",
        warehouse_id,
        change_summary={"action": action, "from": current.status, "to": rule.to},
    )
    await _emit(ctx, WAREHOUSE_STATUS_CHANGED, row, previous_status=current.status, action=action)
    return await view(ctx, row)
