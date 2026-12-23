"""Supplier endpoints (endpoint catalogue §3) and the supplier portal's own-profile endpoints.

Routers only translate HTTP; services decide. Changes to a supplier and to its contacts,
addresses and categories require ``If-Match`` with the supplier's version and return the whole
supplier. Creates accept an optional ``Idempotency-Key``.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Body, Header, Query, Request, Response, status
from fastapi.responses import JSONResponse

from scai.catalog.api import Ref
from scai.identity.dependencies import Ctx, PortalCtx
from scai.platform import idempotency
from scai.platform.concurrency import required_version, set_etag
from scai.platform.database import DbRow
from scai.platform.idempotency import IdempotencyKey
from scai.platform.pagination import Cursor, Limit, PageInfo, decode_keyset, encode_keyset
from scai.platform.security.authz import not_found
from scai.platform.security.context import RequestContext
from scai.suppliers import crossrefs, service
from scai.suppliers.crossrefs import CrossRefView
from scai.suppliers.identifiers import IdentifierField
from scai.suppliers.schemas import (
    AddressCreate,
    AddressOut,
    AddressUpdate,
    CategoryLink,
    ContactCreate,
    ContactOut,
    ContactUpdate,
    Country,
    DuplicateCandidate,
    DuplicateCheck,
    IdentifierFields,
    PortalSupplierOut,
    ScorecardPeriod,
    StatusChange,
    SupplierCreate,
    SupplierOut,
    SupplierPage,
    SupplierProductCreate,
    SupplierProductOut,
    SupplierProductUpdate,
    SupplierStatus,
    SupplierSummary,
    SupplierUpdate,
)
from scai.suppliers.service import Action, Sort, SupplierView

router = APIRouter(prefix="/api/v1", tags=["suppliers"])
portal_router = APIRouter(prefix="/portal/v1", tags=["supplier portal"])
IfMatch = Annotated[str | None, Header(alias="If-Match")]


def _perm(code: str, access: str, scope: str = "T") -> dict[str, Any]:
    return {"x-permission": code, "x-access": access, "x-scope": scope}


READ = _perm("supplier:read", "read")
CREATE = _perm("supplier:create", "write")
UPDATE = _perm("supplier:update", "write")
MANAGE_STATUS = _perm("supplier:manage_status", "write")
APPROVE = _perm("supplier:approve", "write")
CONFIGURE = _perm("tenant:configure", "write")
PORTAL_READ = _perm("supplier_profile:read", "read", "OWN")
PORTAL_UPDATE = _perm("supplier_profile:update", "write", "OWN")


# ---------------------------------------------------------------- mapping


def _summary(row: DbRow) -> SupplierSummary:
    return SupplierSummary.model_validate(row._mapping)


def supplier_out(v: SupplierView) -> SupplierOut:
    return SupplierOut(
        **v.row._mapping,
        contacts=[ContactOut.model_validate(c._mapping) for c in v.contacts],
        addresses=[AddressOut.model_validate(a._mapping) for a in v.addresses],
        categories=[Ref(id=c.id, code=c.code, name=c.name) for c in v.categories],
    )


def portal_out(v: SupplierView) -> PortalSupplierOut:
    m = v.row._mapping
    return PortalSupplierOut(
        **{k: m[k] for k in PortalSupplierOut.model_fields if k in m},
        contacts=[ContactOut.model_validate(c._mapping) for c in v.contacts],
        addresses=[AddressOut.model_validate(a._mapping) for a in v.addresses],
    )


def crossref_out(v: CrossRefView) -> SupplierProductOut:
    m = v.row._mapping
    unit = v.purchase_uom
    return SupplierProductOut(
        **{
            k: m[k]
            for k in (
                "id",
                "version",
                "created_at",
                "updated_at",
                "supplier_sku",
                "pack_size",
                "moq",
                "lead_time_days",
                "last_quoted_unit_price",
                "last_quoted_currency",
                "last_quoted_at",
                "is_preferred",
                "status",
            )
        },
        supplier=Ref(id=v.supplier.id, code=v.supplier.code, name=v.supplier.legal_name),
        product=Ref(id=v.product.id, code=v.product.sku, name=v.product.name),
        purchase_uom=Ref(
            id=m["purchase_uom_id"],
            code=unit.code if unit else "?",
            name=unit.name if unit else "unit no longer on the product",
        ),
    )


def _etag[T: SupplierOut | PortalSupplierOut | SupplierProductOut](response: Response, out: T) -> T:
    set_etag(response, out.version)
    return out


# ---------------------------------------------------------------- identifier fields


@router.get("/supplier-identifier-fields", openapi_extra=READ)
async def get_identifier_fields(ctx: Ctx, response: Response) -> IdentifierFields:
    """The tenant's supplier identifier fields (tax and registration numbers)."""
    fields, version = await service.get_identifier_fields(ctx)
    set_etag(response, version)
    return IdentifierFields(fields=fields)


@router.put("/supplier-identifier-fields", openapi_extra=CONFIGURE)
async def put_identifier_fields(
    ctx: Ctx, body: IdentifierFields, response: Response, if_match: IfMatch = None
) -> IdentifierFields:
    """Replace the identifier fields. ``If-Match`` takes the version from the GET."""
    fields, version = await service.set_identifier_fields(ctx, body, required_version(if_match))
    set_etag(response, version)
    return IdentifierFields(fields=list[IdentifierField](fields))


# ---------------------------------------------------------------- suppliers


@router.get("/suppliers", openapi_extra=READ)
async def list_suppliers(
    ctx: Ctx,
    limit: Limit = 50,
    cursor: Cursor = None,
    q: Annotated[
        str | None,
        Query(min_length=1, max_length=100, description="Code, legal or trading name contains"),
    ] = None,
    status_: Annotated[
        list[SupplierStatus] | None,
        Query(alias="status", description="Default: every status except archived"),
    ] = None,
    category_id: Annotated[
        uuid.UUID | None, Query(description="Approved for this category")
    ] = None,
    country: Country | None = None,
    sort: Annotated[Sort, Query()] = "code",
) -> SupplierPage:
    statuses = list(status_ or ["draft", "pending_approval", "approved", "rejected", "suspended"])
    rows = await service.list_suppliers(
        ctx,
        q=q,
        statuses=statuses,
        category_id=category_id,
        country=country,
        sort=sort,
        after=decode_keyset(cursor),
        limit=limit,
    )
    data = [_summary(r) for r in rows[:limit]]
    next_cursor = None
    if len(rows) > limit:
        next_cursor = encode_keyset(*service.cursor_for(rows[limit - 1], sort))
    return SupplierPage(data=data, page=PageInfo(next_cursor=next_cursor, limit=limit))


@router.post("/suppliers:check-duplicates", openapi_extra=READ)
async def check_duplicates(ctx: Ctx, body: DuplicateCheck) -> list[DuplicateCandidate]:
    """Possible duplicates for a supplier being entered (same identifier or similar name)."""
    return await service.check_duplicates(
        ctx, body.legal_name, body.country, body.identifiers, body.exclude_id
    )


@router.post(
    "/suppliers",
    status_code=status.HTTP_201_CREATED,
    response_model=SupplierOut,
    openapi_extra=CREATE,
    responses={409: {"description": "DUPLICATE_CODE, or POSSIBLE_DUPLICATE with the candidates"}},
)
async def create_supplier(
    ctx: Ctx, request: Request, body: SupplierCreate, idempotency_key: IdempotencyKey = None
) -> JSONResponse:
    """Create a supplier in ``draft``."""

    async def produce() -> SupplierOut:
        return supplier_out(await service.create_supplier(ctx, body))

    return await idempotency.run(ctx, request, idempotency_key, body, 201, produce)


@router.get("/suppliers/{supplier_id}", openapi_extra=READ)
async def get_supplier(ctx: Ctx, supplier_id: uuid.UUID, response: Response) -> SupplierOut:
    return _etag(response, supplier_out(await service.get_supplier(ctx, supplier_id)))


@router.patch("/suppliers/{supplier_id}", openapi_extra=UPDATE)
async def update_supplier(
    ctx: Ctx,
    supplier_id: uuid.UUID,
    body: SupplierUpdate,
    response: Response,
    if_match: IfMatch = None,
) -> SupplierOut:
    """``identifiers`` replaces the whole map. Not allowed while pending approval."""
    v = await service.update_supplier(ctx, supplier_id, body, required_version(if_match))
    return _etag(response, supplier_out(v))


_ACTIONS: dict[str, tuple[dict[str, Any], str]] = {
    "submit": (UPDATE, "Draft → pending approval; required identifier fields must be filled."),
    "approve": (APPROVE, "Pending approval → approved. Not by the person who submitted it."),
    "reject": (APPROVE, "Pending approval → rejected (reason required)."),
    "revise": (UPDATE, "Rejected → draft, to correct and resubmit."),
    "suspend": (MANAGE_STATUS, "Approved → suspended (reason required)."),
    "reinstate": (APPROVE, "Suspended → approved."),
    "archive": (MANAGE_STATUS, "Draft, rejected, approved or suspended → archived (final)."),
}


def _status_route(action: Action) -> Any:
    async def handler(
        ctx: Ctx,
        supplier_id: uuid.UUID,
        response: Response,
        body: Annotated[StatusChange | None, Body()] = None,
        if_match: IfMatch = None,
    ) -> SupplierOut:
        v = await service.change_status(
            ctx, supplier_id, action, required_version(if_match), body.reason if body else None
        )
        return _etag(response, supplier_out(v))

    handler.__name__ = f"{action}_supplier"
    handler.__doc__ = _ACTIONS[action][1]
    return handler


for _action in _ACTIONS:
    router.add_api_route(
        f"/suppliers/{{supplier_id}}:{_action}",
        _status_route(_action),  # type: ignore[arg-type]
        methods=["POST"],
        response_model=SupplierOut,
        openapi_extra=_ACTIONS[_action][0],
    )


@router.get("/suppliers/{supplier_id}/scorecard", openapi_extra=READ)
async def get_scorecard(ctx: Ctx, supplier_id: uuid.UUID) -> list[ScorecardPeriod]:
    """Up to 24 most recent periods. Filled by a computation job from receipts and quotes."""
    rows = await service.scorecard(ctx, supplier_id)
    return [ScorecardPeriod.model_validate(r._mapping) for r in rows]


# ---- contacts, addresses, categories (internal) ----


@router.post("/suppliers/{supplier_id}/contacts", openapi_extra=UPDATE)
async def add_contact(
    ctx: Ctx,
    supplier_id: uuid.UUID,
    body: ContactCreate,
    response: Response,
    if_match: IfMatch = None,
) -> SupplierOut:
    v = await service.add_contact(ctx, supplier_id, body, required_version(if_match))
    return _etag(response, supplier_out(v))


@router.patch("/suppliers/{supplier_id}/contacts/{contact_id}", openapi_extra=UPDATE)
async def update_contact(
    ctx: Ctx,
    supplier_id: uuid.UUID,
    contact_id: uuid.UUID,
    body: ContactUpdate,
    response: Response,
    if_match: IfMatch = None,
) -> SupplierOut:
    v = await service.update_contact(ctx, supplier_id, contact_id, body, required_version(if_match))
    return _etag(response, supplier_out(v))


@router.delete("/suppliers/{supplier_id}/contacts/{contact_id}", openapi_extra=UPDATE)
async def remove_contact(
    ctx: Ctx,
    supplier_id: uuid.UUID,
    contact_id: uuid.UUID,
    response: Response,
    if_match: IfMatch = None,
) -> SupplierOut:
    v = await service.remove_contact(ctx, supplier_id, contact_id, required_version(if_match))
    return _etag(response, supplier_out(v))


@router.post("/suppliers/{supplier_id}/addresses", openapi_extra=UPDATE)
async def add_address(
    ctx: Ctx,
    supplier_id: uuid.UUID,
    body: AddressCreate,
    response: Response,
    if_match: IfMatch = None,
) -> SupplierOut:
    v = await service.add_address(ctx, supplier_id, body, required_version(if_match))
    return _etag(response, supplier_out(v))


@router.patch("/suppliers/{supplier_id}/addresses/{address_id}", openapi_extra=UPDATE)
async def update_address(
    ctx: Ctx,
    supplier_id: uuid.UUID,
    address_id: uuid.UUID,
    body: AddressUpdate,
    response: Response,
    if_match: IfMatch = None,
) -> SupplierOut:
    v = await service.update_address(ctx, supplier_id, address_id, body, required_version(if_match))
    return _etag(response, supplier_out(v))


@router.delete("/suppliers/{supplier_id}/addresses/{address_id}", openapi_extra=UPDATE)
async def remove_address(
    ctx: Ctx,
    supplier_id: uuid.UUID,
    address_id: uuid.UUID,
    response: Response,
    if_match: IfMatch = None,
) -> SupplierOut:
    v = await service.remove_address(ctx, supplier_id, address_id, required_version(if_match))
    return _etag(response, supplier_out(v))


@router.post("/suppliers/{supplier_id}/categories", openapi_extra=UPDATE)
async def add_category(
    ctx: Ctx,
    supplier_id: uuid.UUID,
    body: CategoryLink,
    response: Response,
    if_match: IfMatch = None,
) -> SupplierOut:
    """Approve the supplier for a category (and so its subcategories)."""
    v = await service.add_category(ctx, supplier_id, body.category_id, required_version(if_match))
    return _etag(response, supplier_out(v))


@router.delete("/suppliers/{supplier_id}/categories/{category_id}", openapi_extra=UPDATE)
async def remove_category(
    ctx: Ctx,
    supplier_id: uuid.UUID,
    category_id: uuid.UUID,
    response: Response,
    if_match: IfMatch = None,
) -> SupplierOut:
    v = await service.remove_category(ctx, supplier_id, category_id, required_version(if_match))
    return _etag(response, supplier_out(v))


# ---- product cross-references ----


@router.get("/suppliers/{supplier_id}/products", openapi_extra=READ)
async def list_supplier_products(ctx: Ctx, supplier_id: uuid.UUID) -> list[SupplierProductOut]:
    return [crossref_out(v) for v in await crossrefs.list_for_supplier(ctx, supplier_id)]


@router.post(
    "/suppliers/{supplier_id}/products",
    status_code=status.HTTP_201_CREATED,
    response_model=SupplierProductOut,
    openapi_extra=UPDATE,
)
async def add_supplier_product(
    ctx: Ctx,
    request: Request,
    supplier_id: uuid.UUID,
    body: SupplierProductCreate,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    async def produce() -> SupplierProductOut:
        return crossref_out(await crossrefs.create(ctx, supplier_id, body))

    return await idempotency.run(ctx, request, idempotency_key, body, 201, produce)


@router.patch("/suppliers/{supplier_id}/products/{crossref_id}", openapi_extra=UPDATE)
async def update_supplier_product(
    ctx: Ctx,
    supplier_id: uuid.UUID,
    crossref_id: uuid.UUID,
    body: SupplierProductUpdate,
    response: Response,
    if_match: IfMatch = None,
) -> SupplierProductOut:
    """``If-Match`` takes the cross-reference's own version."""
    v = await crossrefs.update_crossref(
        ctx, supplier_id, crossref_id, body, required_version(if_match)
    )
    return _etag(response, crossref_out(v))


@router.get("/products/{product_id}/suppliers", openapi_extra=READ)
async def list_product_suppliers(ctx: Ctx, product_id: uuid.UUID) -> list[SupplierProductOut]:
    """Who sells this product; the preferred supplier first."""
    return [crossref_out(v) for v in await crossrefs.list_for_product(ctx, product_id)]


# ---------------------------------------------------------------- supplier portal


def _own(ctx: RequestContext) -> uuid.UUID:
    supplier_id = ctx.principal.supplier_id
    if supplier_id is None:  # pragma: no cover - portal sign-in refuses unlinked members
        raise not_found("supplier")
    return supplier_id


@portal_router.get("/supplier", openapi_extra=PORTAL_READ)
async def portal_get_supplier(ctx: PortalCtx, response: Response) -> PortalSupplierOut:
    """The signed-in supplier user's own supplier profile."""
    return _etag(response, portal_out(await service.get_supplier(ctx, _own(ctx))))


@portal_router.post("/supplier/contacts", openapi_extra=PORTAL_UPDATE)
async def portal_add_contact(
    ctx: PortalCtx, body: ContactCreate, response: Response, if_match: IfMatch = None
) -> PortalSupplierOut:
    v = await service.add_contact(ctx, _own(ctx), body, required_version(if_match))
    return _etag(response, portal_out(v))


@portal_router.patch("/supplier/contacts/{contact_id}", openapi_extra=PORTAL_UPDATE)
async def portal_update_contact(
    ctx: PortalCtx,
    contact_id: uuid.UUID,
    body: ContactUpdate,
    response: Response,
    if_match: IfMatch = None,
) -> PortalSupplierOut:
    v = await service.update_contact(ctx, _own(ctx), contact_id, body, required_version(if_match))
    return _etag(response, portal_out(v))


@portal_router.delete("/supplier/contacts/{contact_id}", openapi_extra=PORTAL_UPDATE)
async def portal_remove_contact(
    ctx: PortalCtx, contact_id: uuid.UUID, response: Response, if_match: IfMatch = None
) -> PortalSupplierOut:
    v = await service.remove_contact(ctx, _own(ctx), contact_id, required_version(if_match))
    return _etag(response, portal_out(v))


@portal_router.post("/supplier/addresses", openapi_extra=PORTAL_UPDATE)
async def portal_add_address(
    ctx: PortalCtx, body: AddressCreate, response: Response, if_match: IfMatch = None
) -> PortalSupplierOut:
    v = await service.add_address(ctx, _own(ctx), body, required_version(if_match))
    return _etag(response, portal_out(v))


@portal_router.patch("/supplier/addresses/{address_id}", openapi_extra=PORTAL_UPDATE)
async def portal_update_address(
    ctx: PortalCtx,
    address_id: uuid.UUID,
    body: AddressUpdate,
    response: Response,
    if_match: IfMatch = None,
) -> PortalSupplierOut:
    v = await service.update_address(ctx, _own(ctx), address_id, body, required_version(if_match))
    return _etag(response, portal_out(v))


@portal_router.delete("/supplier/addresses/{address_id}", openapi_extra=PORTAL_UPDATE)
async def portal_remove_address(
    ctx: PortalCtx, address_id: uuid.UUID, response: Response, if_match: IfMatch = None
) -> PortalSupplierOut:
    v = await service.remove_address(ctx, _own(ctx), address_id, required_version(if_match))
    return _etag(response, portal_out(v))
