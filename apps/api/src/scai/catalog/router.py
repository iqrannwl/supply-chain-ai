"""Catalog endpoints (endpoint catalogue §2). Routers only translate HTTP; services decide.

POST creates and commands accept an optional ``Idempotency-Key``; changes to an existing resource
require ``If-Match``. Unit and barcode sub-resources change the product, so they take the
product's version and return the whole product.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query, Request, Response, status
from fastapi.responses import JSONResponse

from scai.catalog import categories, products, uoms
from scai.catalog.products import ProductView, Sort
from scai.catalog.schemas import (
    BarcodeCreate,
    BarcodeOut,
    CategoryCreate,
    CategoryDetail,
    CategoryOut,
    CategoryPage,
    CategoryUpdate,
    ConvertRequest,
    ConvertResult,
    ProductCreate,
    ProductOut,
    ProductPage,
    ProductStatus,
    ProductSummary,
    ProductUomCreate,
    ProductUomOut,
    ProductUomUpdate,
    ProductUpdate,
    Ref,
    UomCreate,
    UomOut,
    UomPage,
    UomUpdate,
)
from scai.identity.dependencies import Ctx
from scai.platform import idempotency
from scai.platform.concurrency import required_version, set_etag
from scai.platform.database import DbRow
from scai.platform.idempotency import IdempotencyKey
from scai.platform.pagination import (
    Cursor,
    Limit,
    PageInfo,
    decode_cursor,
    decode_keyset,
    encode_keyset,
    page_info,
)
from scai.suppliers import api as suppliers

router = APIRouter(prefix="/api/v1", tags=["catalog"])
IfMatch = Annotated[str | None, Header(alias="If-Match")]


def _perm(code: str, access: str) -> dict[str, Any]:
    return {"x-permission": code, "x-access": access, "x-scope": "T"}


READ = _perm("catalog:read", "read")
MANAGE = _perm("catalog:manage", "write")
CREATE = _perm("product:create", "write")
UPDATE = _perm("product:update", "write")


# ---------------------------------------------------------------- mapping


def _uom(row: DbRow) -> UomOut:
    return UomOut.model_validate(row._mapping)


def _category(row: DbRow) -> CategoryOut:
    return CategoryOut.model_validate(row._mapping)


def _ref(row: Any, prefix: str = "") -> Ref:
    m = row._mapping
    return Ref(id=m[f"{prefix}id"], code=m[f"{prefix}code"], name=m[f"{prefix}name"])


def _summary(row: DbRow) -> ProductSummary:
    m = row._mapping
    return ProductSummary(
        **{k: m[k] for k in ("id", "version", "created_at", "updated_at", "sku", "name", "status")},
        category=Ref(id=m["category_id"], code=m["category_code"], name=m["category_name"]),
        base_uom=Ref(id=m["base_uom_id"], code=m["base_uom_code"], name=m["base_uom_name"]),
    )


def product_out(view: ProductView) -> ProductOut:
    m = view.row._mapping
    return ProductOut(
        **{
            k: m[k]
            for k in (
                "id",
                "version",
                "created_at",
                "updated_at",
                "sku",
                "name",
                "status",
                "description",
                "attributes",
                "standard_cost",
                "standard_cost_currency",
                "external_ref",
            )
        },
        category=_ref(view.category),
        base_uom=_ref(view.base_uom),
        uoms=[
            ProductUomOut(
                id=u.id,
                version=u.version,
                created_at=u.created_at,
                updated_at=u.updated_at,
                uom=Ref(id=u.uom_id, code=u.u_code, name=u.u_name),
                factor_to_base=u.factor_to_base,
                is_base=u.is_base,
                purpose=u.purpose,
                locked=u.locked_at is not None,
            )
            for u in view.uoms
        ],
        barcodes=[BarcodeOut.model_validate(b._mapping) for b in view.barcodes],
    )


def _with_etag[T: UomOut | CategoryOut | ProductOut](response: Response, out: T) -> T:
    set_etag(response, out.version)
    return out


# ---------------------------------------------------------------- units of measure


@router.get("/uoms", openapi_extra=READ)
async def list_uoms(
    ctx: Ctx,
    limit: Limit = 50,
    cursor: Cursor = None,
    include_archived: Annotated[bool, Query()] = False,
) -> UomPage:
    rows = await uoms.list_uoms(
        ctx, after=decode_cursor(cursor), limit=limit, include_archived=include_archived
    )
    data = [_uom(r) for r in rows[:limit]]
    return UomPage(
        data=data, page=page_info([d.id for d in data], limit, has_more=len(rows) > limit)
    )


@router.post(
    "/uoms", status_code=status.HTTP_201_CREATED, response_model=UomOut, openapi_extra=MANAGE
)
async def create_uom(
    ctx: Ctx, request: Request, body: UomCreate, idempotency_key: IdempotencyKey = None
) -> JSONResponse:
    async def produce() -> UomOut:
        return _uom(await uoms.create_uom(ctx, body))

    return await idempotency.run(ctx, request, idempotency_key, body, 201, produce)


@router.get("/uoms/{uom_id}", openapi_extra=READ)
async def get_uom(ctx: Ctx, uom_id: uuid.UUID, response: Response) -> UomOut:
    return _with_etag(response, _uom(await uoms.get_uom(ctx, uom_id)))


@router.patch("/uoms/{uom_id}", openapi_extra=MANAGE)
async def update_uom(
    ctx: Ctx, uom_id: uuid.UUID, body: UomUpdate, response: Response, if_match: IfMatch = None
) -> UomOut:
    row = await uoms.update_uom(ctx, uom_id, body, required_version(if_match))
    return _with_etag(response, _uom(row))


@router.post("/uoms/{uom_id}:archive", openapi_extra=MANAGE)
async def archive_uom(
    ctx: Ctx, uom_id: uuid.UUID, response: Response, if_match: IfMatch = None
) -> UomOut:
    row = await uoms.archive_uom(ctx, uom_id, required_version(if_match))
    return _with_etag(response, _uom(row))


# ---------------------------------------------------------------- categories


@router.get("/categories", openapi_extra=READ)
async def list_categories(
    ctx: Ctx,
    limit: Annotated[int, Query(ge=1, le=200)] = 200,
    cursor: Cursor = None,
    parent_id: Annotated[uuid.UUID | None, Query()] = None,
    roots_only: Annotated[bool, Query(description="Only top-level categories")] = False,
    include_archived: Annotated[bool, Query()] = False,
) -> CategoryPage:
    """Depth-first (tree) order: every category follows its parent."""
    after = decode_keyset(cursor)
    rows = await categories.list_categories(
        ctx,
        parent_id=parent_id,
        roots_only=roots_only,
        include_archived=include_archived,
        after_path=after[0] if after else None,
        limit=limit,
    )
    data = [_category(r) for r in rows[:limit]]
    more = len(rows) > limit
    next_cursor = encode_keyset(rows[limit - 1].path, rows[limit - 1].id) if more else None
    return CategoryPage(data=data, page=PageInfo(next_cursor=next_cursor, limit=limit))


@router.post(
    "/categories",
    status_code=status.HTTP_201_CREATED,
    response_model=CategoryOut,
    openapi_extra=MANAGE,
)
async def create_category(
    ctx: Ctx, request: Request, body: CategoryCreate, idempotency_key: IdempotencyKey = None
) -> JSONResponse:
    async def produce() -> CategoryOut:
        return _category(await categories.create_category(ctx, body))

    return await idempotency.run(ctx, request, idempotency_key, body, 201, produce)


@router.get("/categories/{category_id}", openapi_extra=READ)
async def get_category(ctx: Ctx, category_id: uuid.UUID, response: Response) -> CategoryDetail:
    row, effective = await categories.get_category(ctx, category_id)
    out = CategoryDetail(**_category(row).model_dump(), effective_attribute_schema=effective)
    return _with_etag(response, out)


@router.patch("/categories/{category_id}", openapi_extra=MANAGE)
async def update_category(
    ctx: Ctx,
    category_id: uuid.UUID,
    body: CategoryUpdate,
    response: Response,
    if_match: IfMatch = None,
) -> CategoryOut:
    row = await categories.update_category(ctx, category_id, body, required_version(if_match))
    return _with_etag(response, _category(row))


@router.post("/categories/{category_id}:archive", openapi_extra=MANAGE)
async def archive_category(
    ctx: Ctx, category_id: uuid.UUID, response: Response, if_match: IfMatch = None
) -> CategoryOut:
    row = await categories.archive_category(ctx, category_id, required_version(if_match))
    return _with_etag(response, _category(row))


# ---------------------------------------------------------------- products


@router.get("/products", openapi_extra=READ)
async def list_products(
    ctx: Ctx,
    limit: Limit = 50,
    cursor: Cursor = None,
    q: Annotated[
        str | None, Query(min_length=1, max_length=100, description="SKU or name contains")
    ] = None,
    category_id: Annotated[uuid.UUID | None, Query(description="Includes subcategories")] = None,
    status_: Annotated[
        list[ProductStatus] | None,
        Query(alias="status", description="Default: active and inactive"),
    ] = None,
    barcode: Annotated[str | None, Query(max_length=64, description="Exact barcode")] = None,
    supplier_id: Annotated[
        uuid.UUID | None, Query(description="Has a cross-reference with this supplier")
    ] = None,
    sort: Annotated[Sort, Query()] = "sku",
) -> ProductPage:
    rows = await products.list_products(
        ctx,
        q=q,
        category_id=category_id,
        statuses=list(status_ or ["active", "inactive"]),
        barcode=barcode,
        sort=sort,
        after=decode_keyset(cursor),
        limit=limit,
        restrict_to=(suppliers.product_ids_for_supplier(ctx, supplier_id) if supplier_id else None),
    )
    data = [_summary(r) for r in rows[:limit]]
    next_cursor = None
    if len(rows) > limit:
        next_cursor = encode_keyset(*products.cursor_for(rows[limit - 1], sort))
    return ProductPage(data=data, page=PageInfo(next_cursor=next_cursor, limit=limit))


@router.post(
    "/products",
    status_code=status.HTTP_201_CREATED,
    response_model=ProductOut,
    openapi_extra=CREATE,
)
async def create_product(
    ctx: Ctx, request: Request, body: ProductCreate, idempotency_key: IdempotencyKey = None
) -> JSONResponse:
    async def produce() -> ProductOut:
        return product_out(await products.create_product(ctx, body))

    return await idempotency.run(ctx, request, idempotency_key, body, 201, produce)


@router.get("/products/{product_id}", openapi_extra=READ)
async def get_product(ctx: Ctx, product_id: uuid.UUID, response: Response) -> ProductOut:
    return _with_etag(response, product_out(await products.get_product(ctx, product_id)))


@router.patch("/products/{product_id}", openapi_extra=UPDATE)
async def update_product(
    ctx: Ctx,
    product_id: uuid.UUID,
    body: ProductUpdate,
    response: Response,
    if_match: IfMatch = None,
) -> ProductOut:
    view = await products.update_product(ctx, product_id, body, required_version(if_match))
    return _with_etag(response, product_out(view))


def _status_route(action: str) -> Any:
    async def handler(
        ctx: Ctx, product_id: uuid.UUID, response: Response, if_match: IfMatch = None
    ) -> ProductOut:
        view = await products.change_status(ctx, product_id, action, required_version(if_match))
        return _with_etag(response, product_out(view))

    handler.__name__ = f"{action}_product"
    handler.__doc__ = {
        "activate": "Inactive → active.",
        "deactivate": "Active → inactive: readable, but not allowed on new transactions.",
        "archive": "Active or inactive → archived (final); stays visible in history.",
    }[action]
    return handler


for _action in ("activate", "deactivate", "archive"):
    router.add_api_route(
        f"/products/{{product_id}}:{_action}",
        _status_route(_action),
        methods=["POST"],
        response_model=ProductOut,
        openapi_extra=UPDATE,
    )


@router.get("/products/{product_id}/uoms", openapi_extra=READ)
async def list_product_uoms(ctx: Ctx, product_id: uuid.UUID) -> list[ProductUomOut]:
    return product_out(await products.get_product(ctx, product_id)).uoms


@router.post(
    "/products/{product_id}/uoms", status_code=status.HTTP_201_CREATED, openapi_extra=UPDATE
)
async def add_product_uom(
    ctx: Ctx,
    product_id: uuid.UUID,
    body: ProductUomCreate,
    response: Response,
    if_match: IfMatch = None,
) -> ProductOut:
    view = await products.add_unit(ctx, product_id, body, required_version(if_match))
    return _with_etag(response, product_out(view))


@router.patch("/products/{product_id}/uoms/{uom_id}", openapi_extra=UPDATE)
async def update_product_uom(
    ctx: Ctx,
    product_id: uuid.UUID,
    uom_id: uuid.UUID,
    body: ProductUomUpdate,
    response: Response,
    if_match: IfMatch = None,
) -> ProductOut:
    view = await products.update_unit(ctx, product_id, uom_id, body, required_version(if_match))
    return _with_etag(response, product_out(view))


@router.delete("/products/{product_id}/uoms/{uom_id}", openapi_extra=UPDATE)
async def remove_product_uom(
    ctx: Ctx, product_id: uuid.UUID, uom_id: uuid.UUID, response: Response, if_match: IfMatch = None
) -> ProductOut:
    view = await products.remove_unit(ctx, product_id, uom_id, required_version(if_match))
    return _with_etag(response, product_out(view))


@router.post(
    "/products/{product_id}/barcodes",
    status_code=status.HTTP_201_CREATED,
    response_model=ProductOut,
    openapi_extra=UPDATE,
)
async def add_barcode(
    ctx: Ctx,
    request: Request,
    product_id: uuid.UUID,
    body: BarcodeCreate,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    async def produce() -> ProductOut:
        return product_out(await products.add_barcode(ctx, product_id, body))

    return await idempotency.run(ctx, request, idempotency_key, body, 201, produce)


@router.delete("/products/{product_id}/barcodes/{barcode_id}", openapi_extra=UPDATE)
async def remove_barcode(
    ctx: Ctx, product_id: uuid.UUID, barcode_id: uuid.UUID, response: Response
) -> ProductOut:
    view = await products.remove_barcode(ctx, product_id, barcode_id)
    return _with_etag(response, product_out(view))


@router.post("/products/{product_id}:convert-quantity", openapi_extra=READ)
async def convert_quantity(ctx: Ctx, product_id: uuid.UUID, body: ConvertRequest) -> ConvertResult:
    """Exact conversion between two of the product's units; never rounds silently."""
    result, base_uom_id = await products.convert_quantity(ctx, product_id, body)
    return ConvertResult(
        quantity=result.quantity,
        uom_id=body.to_uom_id,
        base_quantity=result.base_quantity,
        base_uom_id=base_uom_id,
        exact=result.exact,
        fits_target_precision=result.fits_target_precision,
    )
