"""Category tree with inherited, typed attributes (FR-CAT-02).

``path`` is the materialised list of ids from the root (``/root/child/``), so a subtree is a prefix
query. Depth is at most 6 levels (0-5). Moves rewrite the subtree's paths in one statement.
A change to a category's parent or attribute schema is rejected when it would make a product in
the subtree invalid, or clash with an attribute a descendant category defines.
"""

import uuid
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy import func, literal, select, update
from sqlalchemy.exc import IntegrityError

from scai.audit import recorder
from scai.catalog import attributes as attrs
from scai.catalog.attributes import AttributeDef
from scai.catalog.common import P, conflict, duplicate, field_error, require_read, require_write
from scai.catalog.schemas import CategoryCreate, CategoryUpdate
from scai.catalog.tables import category, product
from scai.platform.concurrency import version_conflict
from scai.platform.database import DbRow
from scai.platform.security.authz import not_found
from scai.platform.security.context import RequestContext
from scai.shared.errors import ErrorCode
from scai.shared.ids import uuid7

MAX_DEPTH = 5
_SCHEMA = TypeAdapter(list[AttributeDef])
c = category.c


def schema_of(row: Any) -> list[AttributeDef]:
    return _SCHEMA.validate_python(row.attribute_schema)


def path_ids(path: str) -> list[uuid.UUID]:
    return [uuid.UUID(part) for part in path.strip("/").split("/")]


def _tenant(ctx: RequestContext) -> Any:
    return c.tenant_id == ctx.principal.tenant_id


async def find(ctx: RequestContext, category_id: uuid.UUID, *, lock: bool = False) -> DbRow | None:
    query = select(category).where(_tenant(ctx), c.id == category_id)
    if lock:
        query = query.with_for_update()
    return (await ctx.db.execute(query)).one_or_none()


async def effective_schema(ctx: RequestContext, row: Any) -> list[AttributeDef]:
    """Ancestors' attributes (root first), then the category's own."""
    ancestors = [i for i in path_ids(row.path) if i != row.id]
    merged: list[AttributeDef] = []
    if ancestors:
        rows = (
            await ctx.db.execute(
                select(category).where(_tenant(ctx), c.id.in_(ancestors)).order_by(c.depth)
            )
        ).all()
        for ancestor in rows:
            merged = attrs.merge(merged, schema_of(ancestor))
    return attrs.merge(merged, schema_of(row))


async def list_categories(
    ctx: RequestContext,
    *,
    parent_id: uuid.UUID | None,
    roots_only: bool,
    include_archived: bool,
    after_path: str | None,
    limit: int,
) -> list[DbRow]:
    """Depth-first order (by path), so a client can render the tree from one list."""
    require_read(ctx)
    query = select(category).where(_tenant(ctx))
    if parent_id is not None:
        query = query.where(c.parent_id == parent_id)
    elif roots_only:
        query = query.where(c.parent_id.is_(None))
    if not include_archived:
        query = query.where(c.status == "active")
    if after_path is not None:
        query = query.where(c.path > after_path)
    return list((await ctx.db.execute(query.order_by(c.path).limit(limit + 1))).all())


async def get_category(
    ctx: RequestContext, category_id: uuid.UUID
) -> tuple[DbRow, list[AttributeDef]]:
    require_read(ctx)
    row = await find(ctx, category_id)
    if row is None:
        raise not_found("category", category_id)
    return row, await effective_schema(ctx, row)


async def _active_parent(ctx: RequestContext, parent_id: uuid.UUID) -> DbRow:
    parent = await find(ctx, parent_id)
    if parent is None or parent.status != "active":
        raise field_error("parent_id", "no active category with this id", ErrorCode.NOT_FOUND)
    return parent


def _check_own(own: list[AttributeDef]) -> None:
    try:
        attrs.check_unique(own)
    except ValueError as exc:
        raise field_error("attribute_schema", str(exc)) from None


async def create_category(ctx: RequestContext, body: CategoryCreate) -> DbRow:
    require_write(ctx, P.CATALOG_MANAGE)
    _check_own(body.attribute_schema)
    category_id = uuid7()
    depth, path = 0, f"/{category_id}/"
    if body.parent_id is not None:
        parent = await _active_parent(ctx, body.parent_id)
        depth, path = parent.depth + 1, f"{parent.path}{category_id}/"
        if depth > MAX_DEPTH:
            raise field_error("parent_id", f"categories can be at most {MAX_DEPTH + 1} levels deep")
        try:
            attrs.merge(await effective_schema(ctx, parent), body.attribute_schema)
        except ValueError as exc:
            raise field_error("attribute_schema", str(exc)) from None
    values = body.model_dump()
    try:
        row = (
            await ctx.db.execute(
                category.insert()
                .values(
                    id=category_id,
                    tenant_id=ctx.principal.tenant_id,
                    path=path,
                    depth=depth,
                    created_by=ctx.principal.user_id,
                    updated_by=ctx.principal.user_id,
                    **values,
                )
                .returning(category)
            )
        ).one()
    except IntegrityError as exc:
        raise duplicate(exc, "category_code_uq", "code", ErrorCode.DUPLICATE_CODE) or exc from None
    await recorder.record(
        ctx,
        "catalog.category_created",
        "category",
        category_id,
        change_summary={"code": body.code, "parent_id": body.parent_id},
    )
    return row


async def _subtree(ctx: RequestContext, path: str) -> list[DbRow]:
    query = (
        select(category)
        .where(_tenant(ctx), c.path.startswith(path, autoescape=True))
        .order_by(c.depth)
    )
    return list((await ctx.db.execute(query)).all())


async def _revalidate(
    ctx: RequestContext,
    moved: Any,
    new_own: list[AttributeDef],
    inherited: list[AttributeDef],
) -> None:
    """Check the subtree against its future schemas: no attribute clashes in descendant
    categories, and every non-archived product still valid."""
    rows = await _subtree(ctx, moved.path)
    schemas: dict[uuid.UUID, list[AttributeDef]] = {}
    for row in rows:  # parents come before children (ordered by depth)
        own = new_own if row.id == moved.id else schema_of(row)
        base = inherited if row.id == moved.id else schemas[row.parent_id]
        try:
            schemas[row.id] = attrs.merge(base, own)
        except ValueError as exc:
            raise conflict(f"category {row.code}: {exc}") from None
    products = (
        await ctx.db.execute(
            select(product.c.sku, product.c.category_id, product.c.attributes).where(
                product.c.tenant_id == ctx.principal.tenant_id,
                product.c.category_id.in_(list(schemas)),
                product.c.status != "archived",
            )
        )
    ).all()
    invalid = [p.sku for p in products if attrs.validate(schemas[p.category_id], p.attributes)[1]]
    if invalid:
        sample = ", ".join(sorted(invalid)[:5])
        raise conflict(
            f"{len(invalid)} product(s) would no longer match the attributes ({sample}); "
            "update them first"
        )


async def update_category(
    ctx: RequestContext, category_id: uuid.UUID, body: CategoryUpdate, version: int
) -> DbRow:
    require_write(ctx, P.CATALOG_MANAGE)
    current = await find(ctx, category_id, lock=True)
    if current is None:
        raise not_found("category", category_id)
    if current.status == "archived":
        raise conflict("the category is archived")
    if current.version != version:
        raise version_conflict(current.version)

    fields = body.model_fields_set
    moving = "parent_id" in fields and body.parent_id != current.parent_id
    new_own = body.attribute_schema if body.attribute_schema is not None else schema_of(current)
    _check_own(new_own)
    new_path, new_depth, parent = current.path, current.depth, None
    if moving:
        if body.parent_id is None:
            new_path, new_depth = f"/{current.id}/", 0
        else:
            parent = await _active_parent(ctx, body.parent_id)
            if parent.path.startswith(current.path):
                raise field_error("parent_id", "a category cannot move under itself")
            new_path, new_depth = f"{parent.path}{current.id}/", parent.depth + 1
        deepest = max(r.depth for r in await _subtree(ctx, current.path))
        if new_depth + (deepest - current.depth) > MAX_DEPTH:
            raise field_error("parent_id", f"the tree would be deeper than {MAX_DEPTH + 1} levels")

    if moving or body.attribute_schema is not None:
        target_parent = body.parent_id if moving else current.parent_id
        if parent is None and target_parent is not None:
            parent = await find(ctx, target_parent)
        inherited = await effective_schema(ctx, parent) if parent is not None else []
        await _revalidate(ctx, current, new_own, inherited)

    values: dict[str, Any] = {}
    if body.name is not None:
        values["name"] = body.name
    if body.attribute_schema is not None:
        values["attribute_schema"] = [a.model_dump() for a in body.attribute_schema]
    if moving:
        values["parent_id"] = body.parent_id
        # Rewrite the paths and depths of the category and all its descendants.
        await ctx.db.execute(
            update(category)
            .where(
                _tenant(ctx), c.path.startswith(current.path, autoescape=True), c.id != current.id
            )
            .values(
                path=literal(new_path) + func.substr(c.path, len(current.path) + 1),
                depth=c.depth + (new_depth - current.depth),
            )
        )
        values["path"], values["depth"] = new_path, new_depth
    if not values:
        return current
    row = (
        await ctx.db.execute(
            update(category)
            .where(_tenant(ctx), c.id == category_id, c.version == version)
            .values(
                version=c.version + 1,
                updated_at=func.now(),
                updated_by=ctx.principal.user_id,
                **values,
            )
            .returning(category)
        )
    ).one_or_none()
    if row is None:
        raise version_conflict(current.version)
    await recorder.record(
        ctx,
        "catalog.category_updated",
        "category",
        category_id,
        change_summary={"fields": sorted(k for k in values if k not in ("path", "depth"))},
    )
    return row


async def archive_category(ctx: RequestContext, category_id: uuid.UUID, version: int) -> DbRow:
    require_write(ctx, P.CATALOG_MANAGE)
    current = await find(ctx, category_id, lock=True)
    if current is None:
        raise not_found("category", category_id)
    if current.status == "archived":
        raise conflict("the category is already archived")
    if current.version != version:
        raise version_conflict(current.version)
    children = await ctx.db.execute(
        select(func.count()).where(_tenant(ctx), c.parent_id == category_id, c.status == "active")
    )
    if children.scalar_one():
        raise conflict("archive or move the category's active subcategories first")
    products = await ctx.db.execute(
        select(func.count()).where(
            product.c.tenant_id == ctx.principal.tenant_id,
            product.c.category_id == category_id,
            product.c.status != "archived",
        )
    )
    if products.scalar_one():
        raise conflict("products that are not archived still use this category")
    row = (
        await ctx.db.execute(
            update(category)
            .where(_tenant(ctx), c.id == category_id, c.version == version)
            .values(
                status="archived",
                version=c.version + 1,
                updated_at=func.now(),
                updated_by=ctx.principal.user_id,
            )
            .returning(category)
        )
    ).one()
    await recorder.record(ctx, "catalog.category_archived", "category", category_id)
    return row
