"""Storage locations inside a warehouse (FR-WH-01..03).

Rules enforced here (the database backs up uniqueness, same-warehouse parents and the shape of
system locations):

- Levels rank zone < aisle < rack < bin. A parent must rank above its child; levels in between
  are optional, so a warehouse may have bins only (TC-WH-01). Ranking also makes cycles
  impossible when a location moves.
- A code is unique among its siblings ignoring case; ``full_path_code`` (warehouse code, then
  each ancestor's code, joined with ``-``) is unique in the warehouse (TC-WH-02).
- System locations (receiving, quarantine, transit) are created with the warehouse. Only their
  name and attributes can change; they are never deactivated, moved or deleted (TC-WH-04).
- Once inventory has used a location (``referenced_at``) it, and every location above it, can no
  longer be renamed, moved or deleted — only deactivated, and only with no stock (TC-WH-03).
- Deactivating needs every child deactivated first; reactivating needs an active parent.
- Every structural change locks the warehouse row first, so path recomputation never races a
  concurrent insert or move in the same warehouse.

Changing locations needs ``location:manage`` covering the warehouse; reading needs
``warehouse:read``. A location of a warehouse the caller cannot read is reported as not found.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, literal, or_, select, tuple_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql import ColumnElement

from scai.audit import recorder
from scai.platform import outbox
from scai.platform.concurrency import version_conflict
from scai.platform.database import DbRow
from scai.platform.problems import conflict, duplicate, field_error
from scai.platform.security.authz import authorize_action, not_found
from scai.platform.security.context import RequestContext
from scai.platform.security.permissions import Permission
from scai.shared.errors import ApiError, ErrorCode, FieldError
from scai.shared.ids import uuid7
from scai.warehouses import service as warehouses
from scai.warehouses import stock
from scai.warehouses.schemas import LocationBulkCreate, LocationCreate, LocationUpdate
from scai.warehouses.tables import location

LOCATION_DEACTIVATED = outbox.register(
    "location.deactivated", 1, warehouses.EVENT_SCHEMAS / "location.deactivated.v1.json"
)

LEVEL_RANK = {"zone": 1, "aisle": 2, "rack": 3, "bin": 4}
SEPARATOR = "-"
lc = location.c
_child = location.alias("child")


@dataclass(frozen=True)
class LocationView:
    row: DbRow  # location columns plus child_count


def _child_count() -> Any:
    return (
        select(func.count())
        .where(_child.c.tenant_id == lc.tenant_id, _child.c.parent_id == lc.id)
        .scalar_subquery()
        .label("child_count")
    )


def _in_warehouse(ctx: RequestContext, warehouse_id: uuid.UUID) -> ColumnElement[bool]:
    return (lc.tenant_id == ctx.principal.tenant_id) & (lc.warehouse_id == warehouse_id)


def path_of(parent_path: str, code: str) -> str:
    return f"{parent_path}{SEPARATOR}{code}"


# ---------------------------------------------------------------- authorization


async def _managed_warehouse(ctx: RequestContext, warehouse_id: uuid.UUID) -> DbRow:
    """The warehouse, locked, if the caller may change its locations."""
    wh = await warehouses.readable(ctx, warehouse_id, lock=True)
    authorize_action(
        ctx.principal, Permission.WAREHOUSE_READ, Permission.LOCATION_MANAGE, warehouses.target(wh)
    )
    if wh.status == "archived":
        raise conflict("the warehouse is archived; its locations can no longer change")
    return wh


# ---------------------------------------------------------------- reads


async def _find(
    ctx: RequestContext, warehouse_id: uuid.UUID, location_id: uuid.UUID, *, lock: bool = False
) -> DbRow | None:
    query = select(location, _child_count()).where(
        _in_warehouse(ctx, warehouse_id), lc.id == location_id
    )
    if lock:
        query = query.with_for_update(of=location)
    return (await ctx.db.execute(query)).one_or_none()


async def get_location(
    ctx: RequestContext, warehouse_id: uuid.UUID, location_id: uuid.UUID
) -> LocationView:
    await warehouses.readable(ctx, warehouse_id)
    row = await _find(ctx, warehouse_id, location_id)
    if row is None:
        raise not_found("location", location_id)
    return LocationView(row)


def cursor_for(row: Any) -> tuple[str, uuid.UUID]:
    return str(row.full_path_code).lower(), row.id


async def list_locations(
    ctx: RequestContext,
    warehouse_id: uuid.UUID,
    *,
    parent_id: uuid.UUID | None,
    top_level: bool,
    levels: list[str],
    q: str | None,
    is_active: bool | None,
    after: tuple[str | None, uuid.UUID] | None,
    limit: int,
) -> list[LocationView]:
    """Sorted by path, so a page reads like the tree flattened depth-first."""
    await warehouses.readable(ctx, warehouse_id)
    query = select(location, _child_count()).where(_in_warehouse(ctx, warehouse_id))
    if top_level:
        query = query.where(lc.parent_id.is_(None))
    elif parent_id is not None:
        query = query.where(lc.parent_id == parent_id)
    if levels:
        query = query.where(lc.level.in_(levels))
    if is_active is not None:
        query = query.where(lc.is_active.is_(is_active))
    if q:
        pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(or_(lc.full_path_code.ilike(pattern), lc.name.ilike(pattern)))
    key = func.lower(lc.full_path_code)
    if after is not None:
        value, last = after
        query = query.where(tuple_(key, lc.id) > tuple_(value or "", last))
    rows = (await ctx.db.execute(query.order_by(key, lc.id).limit(limit + 1))).all()
    return [LocationView(r) for r in rows]


# ---------------------------------------------------------------- validation helpers


async def _parent(
    ctx: RequestContext, wh: DbRow, parent_id: uuid.UUID | None, level: str
) -> DbRow | None:
    if parent_id is None:
        return None
    parent = await _find(ctx, wh.id, parent_id, lock=True)
    if parent is None:
        raise field_error(
            "parent_id", "no location with this id in this warehouse", ErrorCode.NOT_FOUND
        )
    if parent.system_type is not None:
        raise field_error("parent_id", "system locations cannot have children")
    if not parent.is_active:
        raise field_error("parent_id", "the parent location is inactive")
    if LEVEL_RANK[parent.level] >= LEVEL_RANK[level]:
        raise field_error(
            "parent_id", f"a {level} cannot sit inside a {parent.level}; parents rank higher"
        )
    return parent


def _parent_path(wh: DbRow, parent: DbRow | None) -> str:
    return str(parent.full_path_code if parent is not None else wh.code)


async def _existing_sibling_codes(
    ctx: RequestContext, wh: DbRow, parent_id: uuid.UUID | None, codes: list[str]
) -> list[str]:
    query = select(lc.code).where(
        _in_warehouse(ctx, wh.id),
        lc.parent_id.is_(None) if parent_id is None else lc.parent_id == parent_id,
        func.lower(lc.code).in_([c.lower() for c in codes]),
    )
    return sorted((await ctx.db.execute(query)).scalars())


def _duplicate_sibling(codes: list[str], field: str) -> ApiError:
    listed = ", ".join(codes[:10]) + (" …" if len(codes) > 10 else "")
    return ApiError(
        409,
        ErrorCode.DUPLICATE_CODE,
        "Duplicate",
        errors=[
            FieldError(
                field=field,
                code=ErrorCode.DUPLICATE_CODE,
                message=f"already used in this parent: {listed}",
            )
        ],
    )


def _integrity(exc: IntegrityError) -> Exception:
    for index in ("location_sibling_code_uq", "location_path_uq"):
        found = duplicate(exc, index, "code", ErrorCode.DUPLICATE_CODE)
        if found is not None:
            return found
    return exc


async def _subtree_referenced(ctx: RequestContext, wh: DbRow, row: DbRow) -> bool:
    """Whether inventory has used this location or anything below it."""
    query = select(lc.id).where(
        _in_warehouse(ctx, wh.id),
        lc.referenced_at.is_not(None),
        or_(
            lc.id == row.id,
            func.starts_with(lc.full_path_code, row.full_path_code + SEPARATOR),
        ),
    )
    return (await ctx.db.execute(query.limit(1))).first() is not None


async def _locked(ctx: RequestContext, wh: DbRow, location_id: uuid.UUID, version: int) -> DbRow:
    current = await _find(ctx, wh.id, location_id, lock=True)
    if current is None:
        raise not_found("location", location_id)
    if current.version != version:
        raise version_conflict(current.version)
    return current


def _summary(row: Any) -> dict[str, Any]:
    return {
        "warehouse_id": str(row.warehouse_id),
        "code": row.code,
        "full_path_code": row.full_path_code,
        "level": row.level,
    }


# ---------------------------------------------------------------- commands


async def create_location(
    ctx: RequestContext, warehouse_id: uuid.UUID, body: LocationCreate
) -> LocationView:
    wh = await _managed_warehouse(ctx, warehouse_id)
    parent = await _parent(ctx, wh, body.parent_id, body.level)
    if await _existing_sibling_codes(ctx, wh, body.parent_id, [body.code]):
        raise _duplicate_sibling([body.code], "code")
    location_id, user = uuid7(), ctx.principal.user_id
    try:
        await ctx.db.execute(
            location.insert().values(
                id=location_id,
                tenant_id=ctx.principal.tenant_id,
                warehouse_id=wh.id,
                parent_id=body.parent_id,
                level=body.level,
                code=body.code,
                full_path_code=path_of(_parent_path(wh, parent), body.code),
                name=body.name,
                is_stockable=body.level == "bin"
                if body.is_stockable is None
                else body.is_stockable,
                attributes=body.attributes,
                created_by=user,
                updated_by=user,
            )
        )
    except IntegrityError as exc:
        raise _integrity(exc) from None
    row = await _find(ctx, wh.id, location_id)
    if row is None:  # pragma: no cover - inserted above
        raise RuntimeError("location vanished inside its own transaction")
    await recorder.record(
        ctx, "location.created", "location", location_id, change_summary=_summary(row)
    )
    return LocationView(row)


async def bulk_create(
    ctx: RequestContext, warehouse_id: uuid.UUID, body: LocationBulkCreate
) -> list[LocationView]:
    """All or nothing: one existing code refuses the whole batch."""
    wh = await _managed_warehouse(ctx, warehouse_id)
    parent = await _parent(ctx, wh, body.parent_id, body.level)
    codes = body.codes()
    existing = await _existing_sibling_codes(ctx, wh, body.parent_id, codes)
    if existing:
        raise _duplicate_sibling(existing, "start")
    user, base = ctx.principal.user_id, _parent_path(wh, parent)
    stockable = body.level == "bin" if body.is_stockable is None else body.is_stockable
    ids = [uuid7() for _ in codes]
    try:
        await ctx.db.execute(
            location.insert(),
            [
                {
                    "id": location_id,
                    "tenant_id": ctx.principal.tenant_id,
                    "warehouse_id": wh.id,
                    "parent_id": body.parent_id,
                    "level": body.level,
                    "code": code,
                    "full_path_code": path_of(base, code),
                    "name": None,
                    "system_type": None,
                    "is_stockable": stockable,
                    "attributes": body.attributes,
                    "created_by": user,
                    "updated_by": user,
                }
                for location_id, code in zip(ids, codes, strict=True)
            ],
        )
    except IntegrityError as exc:
        raise _integrity(exc) from None
    rows = (
        await ctx.db.execute(
            select(location, _child_count())
            .where(_in_warehouse(ctx, wh.id), lc.id.in_(ids))
            .order_by(func.lower(lc.full_path_code))
        )
    ).all()
    await recorder.record(
        ctx,
        "location.bulk_created",
        "warehouse",
        wh.id,
        change_summary={
            "parent_id": str(body.parent_id) if body.parent_id else None,
            "level": body.level,
            "count": len(codes),
            "first": codes[0],
            "last": codes[-1],
        },
    )
    return [LocationView(r) for r in rows]


async def update_location(
    ctx: RequestContext,
    warehouse_id: uuid.UUID,
    location_id: uuid.UUID,
    body: LocationUpdate,
    version: int,
) -> LocationView:
    wh = await _managed_warehouse(ctx, warehouse_id)
    current = await _locked(ctx, wh, location_id, version)
    sent = body.model_fields_set
    values: dict[str, Any] = {}
    if "name" in sent and body.name != current.name:
        values["name"] = body.name
    if "attributes" in sent:
        attributes = body.attributes or {}
        if attributes != current.attributes:
            values["attributes"] = attributes

    structural = {"code", "parent_id", "is_stockable"} & sent
    if structural and current.system_type is not None:
        raise conflict("system locations keep their code, place and stockable flag")

    new_code = body.code if "code" in sent and body.code is not None else current.code
    if "code" in sent and body.code is None:
        raise field_error("code", "code cannot be cleared")
    new_parent_id = body.parent_id if "parent_id" in sent else current.parent_id
    moves = new_parent_id != current.parent_id
    renames = new_code != current.code
    if moves or renames:
        if await _subtree_referenced(ctx, wh, current):
            raise conflict(
                "inventory has used this location or one below it; its code and place are fixed "
                "now (deactivate it and create a new one instead)",
                ErrorCode.LOCATION_REFERENCED,
            )
        parent = await _parent(ctx, wh, new_parent_id, current.level)
        same_place = [
            c
            for c in await _existing_sibling_codes(ctx, wh, new_parent_id, [new_code])
            if not (c.lower() == current.code.lower() and not moves)
        ]
        if same_place:
            raise _duplicate_sibling(same_place, "code")
        values |= {
            "code": new_code,
            "parent_id": new_parent_id,
            "full_path_code": path_of(_parent_path(wh, parent), new_code),
        }

    stockable = body.is_stockable
    if "is_stockable" in sent and stockable is not None and stockable != current.is_stockable:
        if not stockable and await stock.locations_with_stock(ctx, [current.id]):
            raise conflict(
                "the location holds stock; move it before marking the location not stockable",
                ErrorCode.LOCATION_HAS_STOCK,
            )
        values["is_stockable"] = stockable

    if not values:
        return LocationView(current)
    user = ctx.principal.user_id
    try:
        await ctx.db.execute(
            update(location)
            .where(_in_warehouse(ctx, wh.id), lc.id == current.id)
            .values(version=lc.version + 1, updated_at=func.now(), updated_by=user, **values)
        )
        new_path = values.get("full_path_code")
        if new_path is not None and new_path != current.full_path_code:
            old_prefix = current.full_path_code + SEPARATOR
            await ctx.db.execute(
                update(location)
                .where(
                    _in_warehouse(ctx, wh.id),
                    func.starts_with(lc.full_path_code, old_prefix),
                )
                .values(
                    full_path_code=literal(new_path + SEPARATOR)
                    + func.substr(lc.full_path_code, len(old_prefix) + 1),
                    version=lc.version + 1,
                    updated_at=func.now(),
                    updated_by=user,
                )
            )
    except IntegrityError as exc:
        raise _integrity(exc) from None
    row = await _find(ctx, wh.id, current.id)
    if row is None:  # pragma: no cover - the row is locked
        raise version_conflict(current.version)
    summary: dict[str, Any] = {
        **_summary(row),
        "fields": sorted(k for k in values if k != "full_path_code"),
    }
    if "full_path_code" in values and current.full_path_code != row.full_path_code:
        summary["previous_full_path_code"] = current.full_path_code
    await recorder.record(ctx, "location.updated", "location", current.id, change_summary=summary)
    return LocationView(row)


async def deactivate_location(
    ctx: RequestContext, warehouse_id: uuid.UUID, location_id: uuid.UUID, version: int
) -> LocationView:
    wh = await _managed_warehouse(ctx, warehouse_id)
    current = await _locked(ctx, wh, location_id, version)
    if current.system_type is not None:
        raise conflict("system locations cannot be deactivated")
    if not current.is_active:
        raise conflict("the location is already inactive")
    active_child = (
        await ctx.db.execute(
            select(lc.code)
            .where(_in_warehouse(ctx, wh.id), lc.parent_id == current.id, lc.is_active)
            .limit(1)
        )
    ).first()
    if active_child is not None:
        raise conflict("deactivate the locations inside it first")
    if await stock.locations_with_stock(ctx, [current.id]):
        raise conflict(
            "the location holds stock; move or adjust it to zero first",
            ErrorCode.LOCATION_HAS_STOCK,
        )
    row = await _set_active(ctx, wh, current, active=False)
    await recorder.record(
        ctx, "location.deactivated", "location", current.id, change_summary=_summary(row)
    )
    await outbox.emit(
        ctx,
        LOCATION_DEACTIVATED,
        aggregate_type="location",
        aggregate_id=row.id,
        aggregate_version=row.version,
        payload={
            "location_id": str(row.id),
            "warehouse_id": str(wh.id),
            "code": row.code,
            "full_path_code": row.full_path_code,
        },
    )
    return LocationView(row)


async def reactivate_location(
    ctx: RequestContext, warehouse_id: uuid.UUID, location_id: uuid.UUID, version: int
) -> LocationView:
    wh = await _managed_warehouse(ctx, warehouse_id)
    current = await _locked(ctx, wh, location_id, version)
    if current.is_active:
        raise conflict("the location is already active")
    if current.parent_id is not None:
        parent = await _find(ctx, wh.id, current.parent_id)
        if parent is not None and not parent.is_active:
            raise conflict("reactivate the parent location first")
    row = await _set_active(ctx, wh, current, active=True)
    await recorder.record(
        ctx, "location.reactivated", "location", current.id, change_summary=_summary(row)
    )
    return LocationView(row)


async def _set_active(ctx: RequestContext, wh: DbRow, current: DbRow, *, active: bool) -> DbRow:
    await ctx.db.execute(
        update(location)
        .where(_in_warehouse(ctx, wh.id), lc.id == current.id)
        .values(
            is_active=active,
            version=lc.version + 1,
            updated_at=func.now(),
            updated_by=ctx.principal.user_id,
        )
    )
    row = await _find(ctx, wh.id, current.id)
    if row is None:  # pragma: no cover - the row is locked
        raise version_conflict(current.version)
    return row


async def delete_location(
    ctx: RequestContext, warehouse_id: uuid.UUID, location_id: uuid.UUID, version: int
) -> None:
    """Only for mistakes: never used by inventory, no children, not a system location."""
    wh = await _managed_warehouse(ctx, warehouse_id)
    current = await _locked(ctx, wh, location_id, version)
    if current.system_type is not None:
        raise conflict("system locations cannot be deleted")
    if current.referenced_at is not None:
        raise conflict(
            "inventory has used this location; it can only be deactivated",
            ErrorCode.LOCATION_REFERENCED,
        )
    if current.child_count:
        raise conflict("delete or move the locations inside it first")
    await ctx.db.execute(delete(location).where(_in_warehouse(ctx, wh.id), lc.id == current.id))
    await recorder.record(
        ctx, "location.deleted", "location", current.id, change_summary=_summary(current)
    )
