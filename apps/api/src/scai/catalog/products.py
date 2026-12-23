"""Products (one stockable SKU per row), their units and barcodes (FR-CAT-01..06, WF-02).

Rules enforced here (the database backs up uniqueness and shape):

- SKU is unique per tenant ignoring case (``DUPLICATE_SKU``); barcodes are unique per tenant.
- Attributes are validated against the effective schema of the product's category.
- Every product has exactly one base unit (factor 1); alternates convert to it exactly.
- A unit factor is locked once a transaction uses it (``lock_units``, called by inventory and
  procurement from Prompt 14); a locked factor or a used base unit cannot change
  (``UOM_FACTOR_LOCKED``).
- Products are never deleted: ``active`` ⇄ ``inactive`` → ``archived`` (final). Inactive and
  archived products cannot be put on new transactions (``require_orderable``) but stay readable.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import Select, and_, func, or_, select, tuple_, update
from sqlalchemy.exc import IntegrityError

from scai.audit import recorder
from scai.catalog import attributes as attrs
from scai.catalog import categories, quantities, uoms
from scai.catalog.common import (
    P,
    conflict,
    duplicate,
    field_error,
    field_errors,
    require_read,
    require_write,
)
from scai.catalog.schemas import (
    BarcodeCreate,
    ConvertRequest,
    ProductCreate,
    ProductUomCreate,
    ProductUomUpdate,
    ProductUpdate,
)
from scai.catalog.tables import category, product, product_barcode, product_uom, uom
from scai.platform import outbox
from scai.platform.concurrency import version_conflict
from scai.platform.database import DbRow
from scai.platform.security.authz import not_found
from scai.platform.security.context import RequestContext
from scai.shared.errors import ApiError, ErrorCode, FieldError
from scai.shared.ids import uuid7

_SCHEMAS = Path(__file__).parent / "events" / "schemas"
PRODUCT_CREATED = outbox.register("product.created", 1, _SCHEMAS / "product.created.v1.json")
PRODUCT_UPDATED = outbox.register("product.updated", 1, _SCHEMAS / "product.updated.v1.json")
PRODUCT_STATUS_CHANGED = outbox.register(
    "product.status_changed", 1, _SCHEMAS / "product.status_changed.v1.json"
)

REGISTRY_NAMES = (PRODUCT_CREATED.name, PRODUCT_UPDATED.name, PRODUCT_STATUS_CHANGED.name)
Sort = Literal["sku", "name", "-updated_at"]
pc, uc, bc = product.c, product_uom.c, product_barcode.c

# status transitions: action -> (allowed from, to)
TRANSITIONS: dict[str, tuple[frozenset[str], str]] = {
    "activate": (frozenset({"inactive"}), "active"),
    "deactivate": (frozenset({"active"}), "inactive"),
    "archive": (frozenset({"active", "inactive"}), "archived"),
}


@dataclass(frozen=True)
class ProductView:
    row: DbRow
    category: DbRow
    base_uom: DbRow
    uoms: list[DbRow]  # product_uom joined with its unit's u_code, u_name, u_places
    barcodes: list[DbRow]


def _tenant(ctx: RequestContext) -> Any:
    return pc.tenant_id == ctx.principal.tenant_id


# ---------------------------------------------------------------- reads


async def find(ctx: RequestContext, product_id: uuid.UUID, *, lock: bool = False) -> DbRow | None:
    query = select(product).where(_tenant(ctx), pc.id == product_id)
    if lock:
        query = query.with_for_update()
    return (await ctx.db.execute(query)).one_or_none()


async def _view(ctx: RequestContext, row: DbRow) -> ProductView:
    tenant = ctx.principal.tenant_id
    cat = (
        await ctx.db.execute(
            select(category).where(category.c.tenant_id == tenant, category.c.id == row.category_id)
        )
    ).one()
    units = (
        await ctx.db.execute(
            select(
                product_uom,
                uom.c.code.label("u_code"),
                uom.c.name.label("u_name"),
                uom.c.decimal_places.label("u_places"),
            )
            .join(uom, and_(uom.c.tenant_id == uc.tenant_id, uom.c.id == uc.uom_id))
            .where(uc.tenant_id == tenant, uc.product_id == row.id)
            .order_by(uc.is_base.desc(), uc.factor_to_base)
        )
    ).all()
    base = await uoms.find(ctx, row.base_uom_id)
    if base is None:  # pragma: no cover - guaranteed by the foreign key
        raise not_found("uom", row.base_uom_id)
    barcodes = (
        await ctx.db.execute(
            select(product_barcode)
            .where(bc.tenant_id == tenant, bc.product_id == row.id)
            .order_by(bc.id)
        )
    ).all()
    return ProductView(row, cat, base, list(units), list(barcodes))


async def get_product(ctx: RequestContext, product_id: uuid.UUID) -> ProductView:
    require_read(ctx)
    row = await find(ctx, product_id)
    if row is None:
        raise not_found("product", product_id)
    return await _view(ctx, row)


def _sort_value(row: Any, sort: Sort) -> str:
    if sort == "sku":
        return str(row.sku).lower()
    if sort == "name":
        return str(row.name).lower()
    return datetime.isoformat(row.updated_at)


async def list_products(
    ctx: RequestContext,
    *,
    q: str | None,
    category_id: uuid.UUID | None,
    statuses: list[str],
    barcode: str | None,
    sort: Sort,
    after: tuple[str | None, uuid.UUID] | None,
    limit: int,
    restrict_to: Select[Any] | None = None,
) -> list[DbRow]:
    """Returns rows with category/base unit codes joined. Keyset on (sort key, id)."""
    require_read(ctx)
    tenant = ctx.principal.tenant_id
    cat, base = category.alias("cat"), uom.alias("base")
    query = (
        select(
            product,
            cat.c.code.label("category_code"),
            cat.c.name.label("category_name"),
            base.c.code.label("base_uom_code"),
            base.c.name.label("base_uom_name"),
        )
        .join(cat, and_(cat.c.tenant_id == pc.tenant_id, cat.c.id == pc.category_id))
        .join(base, and_(base.c.tenant_id == pc.tenant_id, base.c.id == pc.base_uom_id))
        .where(pc.tenant_id == tenant)
    )
    if statuses:
        query = query.where(pc.status.in_(statuses))
    if q:
        pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(or_(pc.sku.ilike(pattern), pc.name.ilike(pattern)))
    if barcode:
        query = query.where(
            pc.id.in_(select(bc.product_id).where(bc.tenant_id == tenant, bc.barcode == barcode))
        )
    if restrict_to is not None:  # a subquery of product ids, e.g. a supplier's cross-references
        query = query.where(pc.id.in_(restrict_to))
    if category_id is not None:
        root = await categories.find(ctx, category_id)
        if root is None:
            return []
        query = query.where(cat.c.path.startswith(root.path, autoescape=True))

    if sort == "-updated_at":
        key: Any = pc.updated_at
        order = [pc.updated_at.desc(), pc.id.desc()]
        if after is not None:
            value, last = after
            query = query.where(
                tuple_(pc.updated_at, pc.id) < tuple_(datetime.fromisoformat(value or ""), last)
            )
    else:
        key = func.lower(pc.sku if sort == "sku" else pc.name)
        order = [key, pc.id.asc()]
        if after is not None:
            value, last = after
            query = query.where(tuple_(key, pc.id) > tuple_(value or "", last))
    del key
    return list((await ctx.db.execute(query.order_by(*order).limit(limit + 1))).all())


def cursor_for(row: Any, sort: Sort) -> tuple[str, uuid.UUID]:
    return _sort_value(row, sort), row.id


# ---------------------------------------------------------------- helpers


async def _active_category(ctx: RequestContext, category_id: uuid.UUID) -> DbRow:
    row = await categories.find(ctx, category_id)
    if row is None or row.status != "active":
        raise field_error("category_id", "no active category with this id", ErrorCode.NOT_FOUND)
    return row


async def _active_uom(ctx: RequestContext, uom_id: uuid.UUID, field: str) -> DbRow:
    row = await uoms.find(ctx, uom_id)
    if row is None or row.status != "active":
        raise field_error(field, "no active unit of measure with this id", ErrorCode.NOT_FOUND)
    return row


async def _checked_attributes(
    ctx: RequestContext, cat: DbRow, values: dict[str, Any]
) -> dict[str, Any]:
    schema = await categories.effective_schema(ctx, cat)
    clean, errors = attrs.validate(schema, values)
    if errors:
        raise field_errors({f"attributes.{k}": v for k, v in errors.items()})
    return clean


def _check_cost(cost: Decimal | None, currency: str | None) -> None:
    if (cost is None) != (currency is None):
        raise field_error(
            "standard_cost_currency", "standard_cost and standard_cost_currency go together"
        )


async def _emit(ctx: RequestContext, event: outbox.EventType, row: DbRow, **extra: Any) -> None:
    await outbox.emit(
        ctx,
        event,
        aggregate_type="product",
        aggregate_id=row.id,
        aggregate_version=row.version,
        payload={"product_id": str(row.id), "sku": row.sku, "status": row.status, **extra},
    )


async def _bump(ctx: RequestContext, current: DbRow, version: int, values: dict[str, Any]) -> DbRow:
    row = (
        await ctx.db.execute(
            update(product)
            .where(_tenant(ctx), pc.id == current.id, pc.version == version)
            .values(
                version=pc.version + 1,
                updated_at=func.now(),
                updated_by=ctx.principal.user_id,
                **values,
            )
            .returning(product)
        )
    ).one_or_none()
    if row is None:
        raise version_conflict(current.version)
    return row


async def _locked_for_change(ctx: RequestContext, product_id: uuid.UUID, version: int) -> DbRow:
    current = await find(ctx, product_id, lock=True)
    if current is None:
        raise not_found("product", product_id)
    if current.version != version:
        raise version_conflict(current.version)
    if current.status == "archived":
        raise conflict("the product is archived and can no longer change")
    return current


# ---------------------------------------------------------------- commands


async def create_product(ctx: RequestContext, body: ProductCreate) -> ProductView:
    require_write(ctx, P.PRODUCT_CREATE)
    cat = await _active_category(ctx, body.category_id)
    await _active_uom(ctx, body.base_uom_id, "base_uom_id")
    _check_cost(body.standard_cost, body.standard_cost_currency)
    clean = await _checked_attributes(ctx, cat, body.attributes)
    product_id, user = uuid7(), ctx.principal.user_id
    stamp = {"tenant_id": ctx.principal.tenant_id, "created_by": user, "updated_by": user}
    try:
        row = (
            await ctx.db.execute(
                product.insert()
                .values(id=product_id, **stamp, **(body.model_dump() | {"attributes": clean}))
                .returning(product)
            )
        ).one()
    except IntegrityError as exc:
        raise duplicate(exc, "product_sku_uq", "sku", ErrorCode.DUPLICATE_SKU) or exc from None
    await ctx.db.execute(
        product_uom.insert().values(
            id=uuid7(),
            product_id=product_id,
            uom_id=body.base_uom_id,
            factor_to_base=Decimal(1),
            is_base=True,
            purpose=["stock", "purchase", "sales"],
            **stamp,
        )
    )
    await recorder.record(
        ctx,
        "catalog.product_created",
        "product",
        product_id,
        change_summary={"sku": body.sku, "status": body.status, "category_id": body.category_id},
    )
    await _emit(ctx, PRODUCT_CREATED, row)
    return await _view(ctx, row)


async def update_product(
    ctx: RequestContext, product_id: uuid.UUID, body: ProductUpdate, version: int
) -> ProductView:
    require_write(ctx, P.PRODUCT_UPDATE)
    current = await _locked_for_change(ctx, product_id, version)
    fields = body.model_fields_set
    values: dict[str, Any] = {}
    for name in ("name", "description", "external_ref", "standard_cost", "standard_cost_currency"):
        if name in fields:
            value = getattr(body, name)
            if name == "name" and value is None:
                raise field_error("name", "name cannot be cleared")
            values[name] = value
    _check_cost(
        values.get("standard_cost", current.standard_cost),
        values.get("standard_cost_currency", current.standard_cost_currency),
    )

    if body.base_uom_id is not None and body.base_uom_id != current.base_uom_id:
        await _change_base_uom(ctx, current, body.base_uom_id)
        values["base_uom_id"] = body.base_uom_id

    if body.category_id is not None or body.attributes is not None:
        cat_id = body.category_id or current.category_id
        cat = await (
            _active_category(ctx, cat_id)
            if cat_id != current.category_id
            else _category(ctx, cat_id)
        )
        new_attributes = body.attributes if body.attributes is not None else current.attributes
        values["attributes"] = await _checked_attributes(ctx, cat, new_attributes)
        if cat_id != current.category_id:
            values["category_id"] = cat_id

    changed = {k: v for k, v in values.items() if getattr(current, k) != v}
    if not changed:
        return await _view(ctx, current)
    row = await _bump(ctx, current, version, changed)
    await recorder.record(
        ctx,
        "catalog.product_updated",
        "product",
        product_id,
        change_summary={"fields": sorted(changed)},
    )
    await _emit(ctx, PRODUCT_UPDATED, row, changed_fields=sorted(changed))
    return await _view(ctx, row)


async def _category(ctx: RequestContext, category_id: uuid.UUID) -> DbRow:
    row = await categories.find(ctx, category_id)
    if row is None:  # pragma: no cover - guaranteed by the foreign key
        raise not_found("category", category_id)
    return row


async def _change_base_uom(ctx: RequestContext, current: DbRow, new_uom_id: uuid.UUID) -> None:
    """Only before use, and only while the product has no alternate units: every factor is
    relative to the base, so changing it would silently change what each alternate means."""
    await _active_uom(ctx, new_uom_id, "base_uom_id")
    units = (
        await ctx.db.execute(
            select(product_uom).where(
                uc.tenant_id == ctx.principal.tenant_id, uc.product_id == current.id
            )
        )
    ).all()
    if any(u.locked_at is not None for u in units):
        raise conflict(
            "the base unit is used by transactions and cannot change", ErrorCode.UOM_FACTOR_LOCKED
        )
    if len(units) > 1:
        raise conflict("remove the product's alternate units before changing its base unit")
    await ctx.db.execute(
        update(product_uom)
        .where(uc.tenant_id == ctx.principal.tenant_id, uc.product_id == current.id, uc.is_base)
        .values(
            uom_id=new_uom_id,
            version=uc.version + 1,
            updated_at=func.now(),
            updated_by=ctx.principal.user_id,
        )
    )


async def change_status(
    ctx: RequestContext, product_id: uuid.UUID, action: str, version: int
) -> ProductView:
    require_write(ctx, P.PRODUCT_UPDATE)
    allowed, target = TRANSITIONS[action]
    current = await find(ctx, product_id, lock=True)
    if current is None:
        raise not_found("product", product_id)
    if current.version != version:
        raise version_conflict(current.version)
    if current.status not in allowed:
        raise conflict(f"a product that is {current.status} cannot be {target}")
    row = await _bump(ctx, current, version, {"status": target})
    await recorder.record(
        ctx,
        "catalog.product_status_changed",
        "product",
        product_id,
        change_summary={"status": {"old": current.status, "new": target}},
    )
    await _emit(ctx, PRODUCT_STATUS_CHANGED, row, previous_status=current.status)
    return await _view(ctx, row)


# ---------------------------------------------------------------- units


async def _product_unit(
    ctx: RequestContext, product_id: uuid.UUID, uom_id: uuid.UUID, *, lock: bool = False
) -> DbRow | None:
    query = select(product_uom).where(
        uc.tenant_id == ctx.principal.tenant_id, uc.product_id == product_id, uc.uom_id == uom_id
    )
    if lock:
        query = query.with_for_update()
    return (await ctx.db.execute(query)).one_or_none()


async def _unit_change(ctx: RequestContext, product_id: uuid.UUID, version: int) -> DbRow:
    """Lock the product row: unit changes serialise on their product."""
    require_write(ctx, P.PRODUCT_UPDATE)
    return await _locked_for_change(ctx, product_id, version)


async def add_unit(
    ctx: RequestContext, product_id: uuid.UUID, body: ProductUomCreate, version: int
) -> ProductView:
    current = await _unit_change(ctx, product_id, version)
    await _active_uom(ctx, body.uom_id, "uom_id")
    if await _product_unit(ctx, product_id, body.uom_id) is not None:
        raise ApiError(
            409,
            ErrorCode.DUPLICATE_CODE,
            "Duplicate",
            errors=[
                FieldError(
                    field="uom_id",
                    code=ErrorCode.DUPLICATE_CODE,
                    message="this unit is already defined for the product",
                )
            ],
        )
    user = ctx.principal.user_id
    await ctx.db.execute(
        product_uom.insert().values(
            id=uuid7(),
            tenant_id=ctx.principal.tenant_id,
            product_id=product_id,
            uom_id=body.uom_id,
            factor_to_base=body.factor_to_base,
            is_base=False,
            purpose=sorted(set(body.purpose)),
            created_by=user,
            updated_by=user,
        )
    )
    row = await _bump(ctx, current, version, {})
    await recorder.record(
        ctx,
        "catalog.product_uom_added",
        "product",
        product_id,
        change_summary={"uom_id": body.uom_id, "factor_to_base": body.factor_to_base},
    )
    await _emit(ctx, PRODUCT_UPDATED, row, changed_fields=["uoms"])
    return await _view(ctx, row)


async def update_unit(
    ctx: RequestContext,
    product_id: uuid.UUID,
    uom_id: uuid.UUID,
    body: ProductUomUpdate,
    version: int,
) -> ProductView:
    current = await _unit_change(ctx, product_id, version)
    unit = await _product_unit(ctx, product_id, uom_id, lock=True)
    if unit is None:
        raise not_found("product_uom", uom_id)
    values: dict[str, Any] = {}
    if body.factor_to_base is not None and body.factor_to_base != unit.factor_to_base:
        if unit.is_base:
            raise field_error("factor_to_base", "the base unit's factor is always 1")
        if unit.locked_at is not None:
            raise conflict(
                "this unit is used by transactions; its factor can no longer change",
                ErrorCode.UOM_FACTOR_LOCKED,
            )
        values["factor_to_base"] = body.factor_to_base
    if body.purpose is not None and sorted(set(body.purpose)) != sorted(unit.purpose):
        values["purpose"] = sorted(set(body.purpose))
    if not values:
        return await _view(ctx, current)
    await ctx.db.execute(
        update(product_uom)
        .where(uc.tenant_id == ctx.principal.tenant_id, uc.id == unit.id)
        .values(
            version=uc.version + 1,
            updated_at=func.now(),
            updated_by=ctx.principal.user_id,
            **values,
        )
    )
    row = await _bump(ctx, current, version, {})
    await recorder.record(
        ctx,
        "catalog.product_uom_changed",
        "product",
        product_id,
        change_summary={
            "uom_id": uom_id,
            **{k: {"old": getattr(unit, k), "new": v} for k, v in values.items()},
        },
    )
    await _emit(ctx, PRODUCT_UPDATED, row, changed_fields=["uoms"])
    return await _view(ctx, row)


async def remove_unit(
    ctx: RequestContext, product_id: uuid.UUID, uom_id: uuid.UUID, version: int
) -> ProductView:
    current = await _unit_change(ctx, product_id, version)
    unit = await _product_unit(ctx, product_id, uom_id, lock=True)
    if unit is None:
        raise not_found("product_uom", uom_id)
    if unit.is_base:
        raise conflict("the base unit cannot be removed")
    if unit.locked_at is not None:
        raise conflict("this unit is used by transactions", ErrorCode.UOM_FACTOR_LOCKED)
    used = await ctx.db.execute(
        select(func.count()).where(
            bc.tenant_id == ctx.principal.tenant_id, bc.product_uom_id == unit.id
        )
    )
    if used.scalar_one():
        raise conflict("remove the barcodes for this unit first")
    await ctx.db.execute(
        product_uom.delete().where(uc.tenant_id == ctx.principal.tenant_id, uc.id == unit.id)
    )
    row = await _bump(ctx, current, version, {})
    await recorder.record(
        ctx, "catalog.product_uom_removed", "product", product_id, change_summary={"uom_id": uom_id}
    )
    await _emit(ctx, PRODUCT_UPDATED, row, changed_fields=["uoms"])
    return await _view(ctx, row)


async def lock_units(ctx: RequestContext, product_id: uuid.UUID, uom_ids: list[uuid.UUID]) -> None:
    """Called in the same transaction as the first stock movement or PO line that uses these
    units (Prompt 14 onwards). Idempotent; the base unit is always locked with them."""
    await ctx.db.execute(
        update(product_uom)
        .where(
            uc.tenant_id == ctx.principal.tenant_id,
            uc.product_id == product_id,
            or_(uc.uom_id.in_(uom_ids), uc.is_base),
            uc.locked_at.is_(None),
        )
        .values(locked_at=func.now())
    )


async def require_orderable(ctx: RequestContext, product_id: uuid.UUID, field: str) -> DbRow:
    """For later prompts: a product on a new requisition, RFQ, PO or movement must be active."""
    row = await find(ctx, product_id)
    if row is None:
        raise field_error(field, "no product with this id", ErrorCode.NOT_FOUND)
    if row.status != "active":
        raise ApiError(
            422,
            ErrorCode.PRODUCT_INACTIVE,
            "Product inactive",
            errors=[
                FieldError(
                    field=field,
                    code=ErrorCode.PRODUCT_INACTIVE,
                    message=f"{row.sku} is {row.status}",
                )
            ],
        )
    return row


# ---------------------------------------------------------------- barcodes

_GS1_LENGTH = {"ean13": 13, "upc": 12, "gtin14": 14}


def gs1_check_digit_ok(code: str) -> bool:
    digits = [int(d) for d in code]
    body, check = digits[:-1], digits[-1]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


async def add_barcode(
    ctx: RequestContext, product_id: uuid.UUID, body: BarcodeCreate
) -> ProductView:
    require_write(ctx, P.PRODUCT_UPDATE)
    current = await find(ctx, product_id, lock=True)
    if current is None:
        raise not_found("product", product_id)
    if current.status == "archived":
        raise conflict("the product is archived and can no longer change")
    length = _GS1_LENGTH.get(body.barcode_type)
    if length is not None and (
        len(body.barcode) != length
        or not body.barcode.isdigit()
        or not gs1_check_digit_ok(body.barcode)
    ):
        raise field_error(
            "barcode",
            f"not a valid {body.barcode_type.upper()} ({length} digits with a check digit)",
        )
    if body.product_uom_id is not None:
        owned = await ctx.db.execute(
            select(uc.id).where(
                uc.tenant_id == ctx.principal.tenant_id,
                uc.product_id == product_id,
                uc.id == body.product_uom_id,
            )
        )
        if owned.first() is None:
            raise field_error(
                "product_uom_id", "not a unit of this product", ErrorCode.UOM_NOT_ALLOWED
            )
    user = ctx.principal.user_id
    barcode_id = uuid7()
    try:
        await ctx.db.execute(
            product_barcode.insert().values(
                id=barcode_id,
                tenant_id=ctx.principal.tenant_id,
                product_id=product_id,
                created_by=user,
                updated_by=user,
                **body.model_dump(),
            )
        )
    except IntegrityError as exc:
        raise (
            duplicate(
                exc, "product_barcode_tenant_id_barcode_key", "barcode", ErrorCode.DUPLICATE_CODE
            )
            or exc
        ) from None
    row = await _bump(ctx, current, current.version, {})
    await recorder.record(
        ctx,
        "catalog.barcode_added",
        "product",
        product_id,
        change_summary={"barcode": body.barcode, "barcode_type": body.barcode_type},
    )
    await _emit(ctx, PRODUCT_UPDATED, row, changed_fields=["barcodes"])
    return await _view(ctx, row)


async def remove_barcode(
    ctx: RequestContext, product_id: uuid.UUID, barcode_id: uuid.UUID
) -> ProductView:
    require_write(ctx, P.PRODUCT_UPDATE)
    current = await find(ctx, product_id, lock=True)
    if current is None:
        raise not_found("product", product_id)
    deleted = (
        await ctx.db.execute(
            product_barcode.delete()
            .where(
                bc.tenant_id == ctx.principal.tenant_id,
                bc.product_id == product_id,
                bc.id == barcode_id,
            )
            .returning(bc.barcode)
        )
    ).one_or_none()
    if deleted is None:
        raise not_found("product_barcode", barcode_id)
    row = await _bump(ctx, current, current.version, {})
    await recorder.record(
        ctx,
        "catalog.barcode_removed",
        "product",
        product_id,
        change_summary={"barcode": deleted.barcode},
    )
    await _emit(ctx, PRODUCT_UPDATED, row, changed_fields=["barcodes"])
    return await _view(ctx, row)


# ---------------------------------------------------------------- conversion


async def convert_quantity(
    ctx: RequestContext, product_id: uuid.UUID, body: ConvertRequest
) -> tuple[quantities.Conversion, uuid.UUID]:
    view = await get_product(ctx, product_id)
    units = {u.uom_id: u for u in view.uoms}
    errors = {}
    for field, uom_id in (("from_uom_id", body.from_uom_id), ("to_uom_id", body.to_uom_id)):
        if uom_id not in units:
            errors[field] = f"not a unit of {view.row.sku}"
    if errors:
        raise ApiError(
            422,
            ErrorCode.UOM_NOT_ALLOWED,
            "Unit not allowed",
            errors=[
                FieldError(field=f, code=ErrorCode.UOM_NOT_ALLOWED, message=m)
                for f, m in errors.items()
            ],
        )
    source, target = units[body.from_uom_id], units[body.to_uom_id]
    if quantities.decimal_places(body.quantity) > source.u_places:
        raise field_error(
            "quantity", f"{source.u_code} allows at most {source.u_places} decimal places"
        )
    result = quantities.convert(
        body.quantity, source.factor_to_base, target.factor_to_base, target.u_places
    )
    return result, view.row.base_uom_id
