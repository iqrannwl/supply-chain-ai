"""Suppliers and onboarding (FR-SUP-01..05, WF-03, SM-SUPPLIER).

Rules enforced here (the database backs up uniqueness and shape):

- Supplier codes are unique per tenant ignoring case (``DUPLICATE_CODE``).
- Possible duplicates (same normalised identifier, or a similar legal name) block creation with
  ``409 POSSIBLE_DUPLICATE`` until the caller confirms with a reason, which is audited.
- Identifier fields come from tenant configuration (``identifiers.py``); required ones are
  enforced on submit, so drafts may be saved incomplete.
- Lifecycle per SM-SUPPLIER (``TRANSITIONS``). Nobody approves or rejects a supplier they
  submitted (``SELF_APPROVAL_FORBIDDEN``). A supplier cannot change while it waits for approval
  or once archived.
- Contacts, addresses and approved categories are part of the supplier: they take and bump the
  supplier's version.

Who may act is decided from the server-side principal: internal users need the ``supplier:*``
permission tenant-wide; supplier portal users (``supplier_profile:*``) reach only their own
supplier (``membership.supplier_id``) and only contacts and addresses.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import and_, delete, func, literal, or_, select, tuple_, update
from sqlalchemy.exc import IntegrityError

from scai.audit import recorder
from scai.catalog import api as catalog
from scai.platform import outbox
from scai.platform.concurrency import version_conflict
from scai.platform.database import DbRow
from scai.platform.problems import conflict, duplicate, field_error, field_errors
from scai.platform.security.authz import (
    ForbiddenError,
    not_found,
    require_own_supplier,
    require_permission,
    require_tenant_wide,
)
from scai.platform.security.context import RequestContext
from scai.platform.security.permissions import Permission
from scai.shared.errors import ApiError, ErrorCode, FieldError
from scai.shared.ids import uuid7
from scai.suppliers import identifiers as ids
from scai.suppliers.schemas import (
    AddressCreate,
    AddressUpdate,
    ContactCreate,
    ContactUpdate,
    DuplicateCandidate,
    IdentifierFields,
    SupplierCreate,
    SupplierUpdate,
)
from scai.suppliers.tables import (
    supplier,
    supplier_address,
    supplier_category,
    supplier_contact,
    supplier_scorecard,
)
from scai.tenancy.tables import tenant_settings

_SCHEMAS = Path(__file__).parent / "events" / "schemas"
SUPPLIER_CREATED = outbox.register("supplier.created", 1, _SCHEMAS / "supplier.created.v1.json")
SUPPLIER_UPDATED = outbox.register("supplier.updated", 1, _SCHEMAS / "supplier.updated.v1.json")
SUPPLIER_STATUS_CHANGED = outbox.register(
    "supplier.status_changed", 1, _SCHEMAS / "supplier.status_changed.v1.json"
)
REGISTRY_NAMES = (SUPPLIER_CREATED.name, SUPPLIER_UPDATED.name, SUPPLIER_STATUS_CHANGED.name)

Sort = Literal["code", "legal_name", "-updated_at"]
Action = Literal["submit", "approve", "reject", "revise", "suspend", "reinstate", "archive"]
sc = supplier.c

# Similarity (pg_trgm, 0..1) at or above which two legal names are reported as possible
# duplicates. Proposed value; tune with the design partner's supplier list.
NAME_SIMILARITY = 0.5
MAX_CANDIDATES = 10

EDITABLE = frozenset({"draft", "rejected", "approved", "suspended"})


@dataclass(frozen=True)
class Transition:
    permission: Permission
    allowed_from: frozenset[str]
    to: str
    reason_required: bool = False


TRANSITIONS: dict[str, Transition] = {
    "submit": Transition(Permission.SUPPLIER_UPDATE, frozenset({"draft"}), "pending_approval"),
    "approve": Transition(Permission.SUPPLIER_APPROVE, frozenset({"pending_approval"}), "approved"),
    "reject": Transition(
        Permission.SUPPLIER_APPROVE, frozenset({"pending_approval"}), "rejected", True
    ),
    "revise": Transition(Permission.SUPPLIER_UPDATE, frozenset({"rejected"}), "draft"),
    "suspend": Transition(
        Permission.SUPPLIER_MANAGE_STATUS, frozenset({"approved"}), "suspended", True
    ),
    "reinstate": Transition(Permission.SUPPLIER_APPROVE, frozenset({"suspended"}), "approved"),
    "archive": Transition(
        Permission.SUPPLIER_MANAGE_STATUS,
        frozenset({"draft", "rejected", "approved", "suspended"}),
        "archived",
    ),
}


@dataclass(frozen=True)
class SupplierView:
    row: DbRow
    contacts: list[DbRow]
    addresses: list[DbRow]
    categories: list[DbRow]  # category id, code, name


# ---------------------------------------------------------------- authorization


def _authorize_read(ctx: RequestContext, supplier_id: uuid.UUID | None = None) -> None:
    principal = ctx.principal
    if principal.kind == "supplier":
        require_permission(principal, Permission.SUPPLIER_PROFILE_READ)
        require_own_supplier(principal, supplier_id)
    else:
        require_permission(principal, Permission.SUPPLIER_READ)


def _authorize_profile_write(ctx: RequestContext, supplier_id: uuid.UUID) -> None:
    """Contacts and addresses: internal ``supplier:update`` or the supplier's own portal user."""
    principal = ctx.principal
    if principal.kind == "supplier":
        require_permission(principal, Permission.SUPPLIER_PROFILE_UPDATE)
        require_own_supplier(principal, supplier_id)
    else:
        require_tenant_wide(principal, Permission.SUPPLIER_UPDATE)


def _require_internal(ctx: RequestContext, permission: Permission) -> None:
    if ctx.principal.kind != "internal":  # pragma: no cover - portal routes never call these
        raise ForbiddenError(permission, "internal users only")
    require_tenant_wide(ctx.principal, permission)


def _tenant(ctx: RequestContext) -> Any:
    return sc.tenant_id == ctx.principal.tenant_id


# ---------------------------------------------------------------- identifier configuration


async def _settings_row(ctx: RequestContext, *, lock: bool = False) -> DbRow:
    query = select(tenant_settings).where(tenant_settings.c.tenant_id == ctx.principal.tenant_id)
    if lock:
        query = query.with_for_update()
    return (await ctx.db.execute(query)).one()


async def identifier_fields(ctx: RequestContext) -> list[ids.IdentifierField]:
    row = await _settings_row(ctx)
    return [ids.IdentifierField.model_validate(f) for f in row.supplier_identifier_fields]


async def get_identifier_fields(ctx: RequestContext) -> tuple[list[ids.IdentifierField], int]:
    _authorize_read(ctx, ctx.principal.supplier_id)
    row = await _settings_row(ctx)
    fields = [ids.IdentifierField.model_validate(f) for f in row.supplier_identifier_fields]
    return fields, row.version


async def set_identifier_fields(
    ctx: RequestContext, body: IdentifierFields, version: int
) -> tuple[list[ids.IdentifierField], int]:
    """Replace the tenant's identifier fields. Existing values stay stored; they are checked
    against the new definitions the next time the supplier is saved or submitted."""
    require_tenant_wide(ctx.principal, Permission.TENANT_CONFIGURE)
    current = await _settings_row(ctx, lock=True)
    if current.version != version:
        raise version_conflict(current.version)
    new = [f.model_dump(mode="json") for f in body.fields]
    row = (
        await ctx.db.execute(
            update(tenant_settings)
            .where(tenant_settings.c.id == current.id)
            .values(
                supplier_identifier_fields=new,
                version=tenant_settings.c.version + 1,
                updated_at=func.now(),
                updated_by=ctx.principal.user_id,
            )
            .returning(tenant_settings)
        )
    ).one()
    await recorder.record(
        ctx,
        "supplier.identifier_fields_updated",
        "tenant_settings",
        current.id,
        change_summary={
            "before": [f["key"] for f in current.supplier_identifier_fields],
            "after": [f["key"] for f in new],
        },
    )
    return list(body.fields), row.version


# ---------------------------------------------------------------- reads


async def find(ctx: RequestContext, supplier_id: uuid.UUID, *, lock: bool = False) -> DbRow | None:
    query = select(supplier).where(_tenant(ctx), sc.id == supplier_id)
    if lock:
        query = query.with_for_update()
    return (await ctx.db.execute(query)).one_or_none()


async def view(ctx: RequestContext, row: DbRow) -> SupplierView:
    tenant = ctx.principal.tenant_id
    contacts = (
        await ctx.db.execute(
            select(supplier_contact)
            .where(supplier_contact.c.tenant_id == tenant, supplier_contact.c.supplier_id == row.id)
            .order_by(supplier_contact.c.is_primary.desc(), supplier_contact.c.name)
        )
    ).all()
    addresses = (
        await ctx.db.execute(
            select(supplier_address)
            .where(supplier_address.c.tenant_id == tenant, supplier_address.c.supplier_id == row.id)
            .order_by(supplier_address.c.type, supplier_address.c.is_default.desc())
        )
    ).all()
    categories: list[DbRow] = []
    if ctx.principal.kind == "internal":
        links = (
            await ctx.db.execute(
                select(supplier_category.c.category_id).where(
                    supplier_category.c.tenant_id == tenant,
                    supplier_category.c.supplier_id == row.id,
                )
            )
        ).all()
        for link in links:
            cat = await catalog.find_category(ctx, link.category_id)
            if cat is not None:
                categories.append(cat)
        categories.sort(key=lambda c: str(c.code).lower())
    return SupplierView(row, list(contacts), list(addresses), categories)


async def get_supplier(ctx: RequestContext, supplier_id: uuid.UUID) -> SupplierView:
    _authorize_read(ctx, supplier_id)
    row = await find(ctx, supplier_id)
    if row is None:
        raise not_found("supplier", supplier_id)
    return await view(ctx, row)


def _sort_value(row: Any, sort: Sort) -> str:
    if sort == "code":
        return str(row.code).lower()
    if sort == "legal_name":
        return str(row.legal_name).lower()
    return datetime.isoformat(row.updated_at)


def cursor_for(row: Any, sort: Sort) -> tuple[str, uuid.UUID]:
    return _sort_value(row, sort), row.id


async def list_suppliers(
    ctx: RequestContext,
    *,
    q: str | None,
    statuses: list[str],
    category_id: uuid.UUID | None,
    country: str | None,
    sort: Sort,
    after: tuple[str | None, uuid.UUID] | None,
    limit: int,
) -> list[DbRow]:
    _require_internal_read(ctx)
    query = select(supplier).where(_tenant(ctx))
    if statuses:
        query = query.where(sc.status.in_(statuses))
    if q:
        pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(
            or_(
                sc.code.ilike(pattern), sc.legal_name.ilike(pattern), sc.trading_name.ilike(pattern)
            )
        )
    if country:
        query = query.where(sc.country == country)
    if category_id is not None:
        query = query.where(
            sc.id.in_(
                select(supplier_category.c.supplier_id).where(
                    supplier_category.c.tenant_id == ctx.principal.tenant_id,
                    supplier_category.c.category_id == category_id,
                )
            )
        )
    if sort == "-updated_at":
        order: list[Any] = [sc.updated_at.desc(), sc.id.desc()]
        if after is not None:
            value, last = after
            query = query.where(
                tuple_(sc.updated_at, sc.id) < tuple_(datetime.fromisoformat(value or ""), last)
            )
    else:
        key = func.lower(sc.code if sort == "code" else sc.legal_name)
        order = [key, sc.id.asc()]
        if after is not None:
            value, last = after
            query = query.where(tuple_(key, sc.id) > tuple_(value or "", last))
    return list((await ctx.db.execute(query.order_by(*order).limit(limit + 1))).all())


def _require_internal_read(ctx: RequestContext) -> None:
    if ctx.principal.kind != "internal":  # pragma: no cover - portal routes never call this
        raise ForbiddenError(Permission.SUPPLIER_READ, "internal users only")
    require_permission(ctx.principal, Permission.SUPPLIER_READ)


async def scorecard(ctx: RequestContext, supplier_id: uuid.UUID) -> list[DbRow]:
    _require_internal_read(ctx)
    if await find(ctx, supplier_id) is None:
        raise not_found("supplier", supplier_id)
    t = supplier_scorecard.c
    return list(
        (
            await ctx.db.execute(
                select(supplier_scorecard)
                .where(t.tenant_id == ctx.principal.tenant_id, t.supplier_id == supplier_id)
                .order_by(t.period_start.desc())
                .limit(24)
            )
        ).all()
    )


# ---------------------------------------------------------------- duplicates


async def find_duplicates(
    ctx: RequestContext,
    legal_name: str,
    index: list[str],
    exclude_id: uuid.UUID | None = None,
) -> list[DuplicateCandidate]:
    """Suppliers with the same normalised identifier or a similar legal name (FR-SUP-03)."""
    similarity = func.similarity(func.lower(sc.legal_name), legal_name.lower())
    id_match = sc.identifier_index.overlap(index) if index else literal(False)
    query = (
        select(
            sc.id, sc.code, sc.legal_name, sc.status, sc.identifier_index, similarity.label("sim")
        )
        .where(_tenant(ctx), or_(similarity >= NAME_SIMILARITY, id_match))
        .order_by(similarity.desc(), sc.code)
        .limit(MAX_CANDIDATES)
    )
    if exclude_id is not None:
        query = query.where(sc.id != exclude_id)
    candidates = []
    for row in (await ctx.db.execute(query)).all():
        shared = sorted(set(row.identifier_index) & set(index))
        reasons = [f"identifier:{entry.split(':', 1)[0]}" for entry in shared]
        if row.sim >= NAME_SIMILARITY:
            reasons.append("similar_name")
        candidates.append(
            DuplicateCandidate(
                id=row.id,
                code=row.code,
                legal_name=row.legal_name,
                status=row.status,
                reasons=reasons,
            )
        )
    return candidates


async def check_duplicates(
    ctx: RequestContext,
    legal_name: str,
    country: str | None,
    identifiers: dict[str, str | None],
    exclude_id: uuid.UUID | None,
) -> list[DuplicateCandidate]:
    _require_internal_read(ctx)
    fields = await identifier_fields(ctx)
    clean, _ = ids.validate(fields, country, identifiers, complete=False)
    return await find_duplicates(ctx, legal_name, ids.index(fields, clean), exclude_id)


def _duplicate_error(candidates: list[DuplicateCandidate]) -> ApiError:
    errors = []
    for c in candidates:
        for reason in c.reasons:
            field = (
                "legal_name"
                if reason == "similar_name"
                else f"identifiers.{reason.split(':', 1)[1]}"
            )
            what = "a similar legal name" if reason == "similar_name" else "the same value"
            errors.append(
                FieldError(
                    field=field,
                    code=ErrorCode.POSSIBLE_DUPLICATE,
                    message=f"{c.code} ({c.legal_name}, {c.status}) has {what}",
                )
            )
    return ApiError(
        409,
        ErrorCode.POSSIBLE_DUPLICATE,
        "Possible duplicate",
        "similar suppliers exist; to create anyway send acknowledge_duplicates with a "
        "duplicate_reason",
        errors=errors,
    )


# ---------------------------------------------------------------- helpers


async def _checked_identifiers(
    ctx: RequestContext, country: str | None, values: dict[str, Any], *, complete: bool
) -> tuple[dict[str, str], list[str]]:
    fields = await identifier_fields(ctx)
    clean, errors = ids.validate(fields, country, values, complete=complete)
    if errors:
        raise field_errors({f"identifiers.{k}": v for k, v in errors.items()})
    return clean, ids.index(fields, clean)


async def _emit(ctx: RequestContext, event: outbox.EventType, row: DbRow, **extra: Any) -> None:
    await outbox.emit(
        ctx,
        event,
        aggregate_type="supplier",
        aggregate_id=row.id,
        aggregate_version=row.version,
        payload={"supplier_id": str(row.id), "code": row.code, "status": row.status, **extra},
    )


async def _bump(ctx: RequestContext, current: DbRow, values: dict[str, Any]) -> DbRow:
    row = (
        await ctx.db.execute(
            update(supplier)
            .where(_tenant(ctx), sc.id == current.id, sc.version == current.version)
            .values(
                version=sc.version + 1,
                updated_at=func.now(),
                updated_by=ctx.principal.user_id,
                **values,
            )
            .returning(supplier)
        )
    ).one_or_none()
    if row is None:  # pragma: no cover - the row is locked
        raise version_conflict(current.version)
    return row


async def _locked(ctx: RequestContext, supplier_id: uuid.UUID, version: int) -> DbRow:
    current = await find(ctx, supplier_id, lock=True)
    if current is None:
        raise not_found("supplier", supplier_id)
    if current.version != version:
        raise version_conflict(current.version)
    return current


def _require_editable(current: DbRow) -> None:
    if current.status == "pending_approval":
        raise conflict("the supplier is waiting for approval and cannot change now")
    if current.status not in EDITABLE:
        raise conflict(f"the supplier is {current.status} and can no longer change")


# ---------------------------------------------------------------- commands


async def create_supplier(ctx: RequestContext, body: SupplierCreate) -> SupplierView:
    _require_internal(ctx, Permission.SUPPLIER_CREATE)
    if body.acknowledge_duplicates and not body.duplicate_reason:
        raise field_error("duplicate_reason", "required when acknowledge_duplicates is true")
    clean, index = await _checked_identifiers(ctx, body.country, body.identifiers, complete=False)
    same_code = (
        await ctx.db.execute(
            select(sc.id).where(_tenant(ctx), func.lower(sc.code) == body.code.lower())
        )
    ).first()
    if same_code is not None:
        raise ApiError(
            409,
            ErrorCode.DUPLICATE_CODE,
            "Duplicate",
            errors=[
                FieldError(
                    field="code",
                    code=ErrorCode.DUPLICATE_CODE,
                    message="this value is already used",
                )
            ],
        )
    candidates = await find_duplicates(ctx, body.legal_name, index)
    if candidates and not body.acknowledge_duplicates:
        raise _duplicate_error(candidates)

    supplier_id, user = uuid7(), ctx.principal.user_id
    values = body.model_dump(exclude={"acknowledge_duplicates", "duplicate_reason", "identifiers"})
    try:
        row = (
            await ctx.db.execute(
                supplier.insert()
                .values(
                    id=supplier_id,
                    tenant_id=ctx.principal.tenant_id,
                    created_by=user,
                    updated_by=user,
                    identifiers=clean,
                    identifier_index=index,
                    duplicate_override_reason=body.duplicate_reason if candidates else None,
                    **values,
                )
                .returning(supplier)
            )
        ).one()
    except IntegrityError as exc:
        raise duplicate(exc, "supplier_code_uq", "code", ErrorCode.DUPLICATE_CODE) or exc from None
    summary: dict[str, Any] = {"code": body.code, "legal_name": body.legal_name}
    if candidates:
        summary["possible_duplicates"] = [c.code for c in candidates]
        summary["duplicate_reason"] = body.duplicate_reason
    await recorder.record(ctx, "supplier.created", "supplier", supplier_id, change_summary=summary)
    await _emit(ctx, SUPPLIER_CREATED, row)
    return await view(ctx, row)


async def update_supplier(
    ctx: RequestContext, supplier_id: uuid.UUID, body: SupplierUpdate, version: int
) -> SupplierView:
    _require_internal(ctx, Permission.SUPPLIER_UPDATE)
    current = await _locked(ctx, supplier_id, version)
    _require_editable(current)
    fields = body.model_fields_set
    values: dict[str, Any] = {}
    for name in (
        "legal_name",
        "trading_name",
        "country",
        "default_currency",
        "payment_terms_text",
        "payment_terms_net_days",
        "incoterms",
        "notes",
    ):
        if name in fields:
            value = getattr(body, name)
            if name in ("legal_name", "default_currency") and value is None:
                raise field_error(name, f"{name} cannot be cleared")
            values[name] = value
    if "identifiers" in fields or "country" in fields:
        raw = body.identifiers if body.identifiers is not None else current.identifiers
        clean, index = await _checked_identifiers(
            ctx, values.get("country", current.country), raw, complete=False
        )
        values["identifiers"], values["identifier_index"] = clean, index
    changed = {k: v for k, v in values.items() if getattr(current, k) != v}
    if not changed:
        return await view(ctx, current)
    row = await _bump(ctx, current, changed)
    public = sorted(k for k in changed if k != "identifier_index")
    await recorder.record(
        ctx, "supplier.updated", "supplier", supplier_id, change_summary={"fields": public}
    )
    await _emit(ctx, SUPPLIER_UPDATED, row, changed_fields=public)
    return await view(ctx, row)


async def change_status(
    ctx: RequestContext,
    supplier_id: uuid.UUID,
    action: Action,
    version: int,
    reason: str | None,
) -> SupplierView:
    rule = TRANSITIONS[action]
    _require_internal(ctx, rule.permission)
    current = await _locked(ctx, supplier_id, version)
    if current.status not in rule.allowed_from:
        raise conflict(f"cannot {action} a supplier that is {current.status}")
    if rule.reason_required and not reason:
        raise field_error("reason", f"a reason is required to {action}")
    user = ctx.principal.user_id
    values: dict[str, Any] = {"status": rule.to}
    if action == "submit":
        clean, index = await _checked_identifiers(
            ctx, current.country, current.identifiers, complete=True
        )
        values |= {
            "identifiers": clean,
            "identifier_index": index,
            "submitted_by": user,
            "submitted_at": func.now(),
            "decided_by": None,
            "decided_at": None,
            "status_reason": None,
        }
    elif action in ("approve", "reject"):
        if current.submitted_by == user:
            raise ForbiddenError(
                Permission.SUPPLIER_APPROVE,
                "you submitted this supplier, so someone else must decide",
                code=ErrorCode.SELF_APPROVAL_FORBIDDEN,
                resource_type="supplier",
                resource_id=supplier_id,
            )
        values |= {
            "decided_by": user,
            "decided_at": func.now(),
            "status_reason": reason if action == "reject" else None,
        }
    elif action == "suspend":
        values["status_reason"] = reason
    elif action == "reinstate":
        values |= {"decided_by": user, "decided_at": func.now(), "status_reason": None}
    elif action == "archive":
        await _require_no_open_commitments(ctx, current)
    row = await _bump(ctx, current, values)
    await recorder.record(
        ctx,
        "supplier.status_changed",
        "supplier",
        supplier_id,
        change_summary={"action": action, "from": current.status, "to": rule.to, "reason": reason},
    )
    await _emit(
        ctx,
        SUPPLIER_STATUS_CHANGED,
        row,
        previous_status=current.status,
        action=action,
        reason=reason,
    )
    return await view(ctx, row)


async def _require_no_open_commitments(ctx: RequestContext, current: DbRow) -> None:
    """SM-SUPPLIER: archive only without open RFQs or POs. Those tables arrive in Prompts 17
    and 19, which add their checks here; until then nothing can be open."""
    del ctx, current


# ---------------------------------------------------------------- contacts


async def _profile_locked(ctx: RequestContext, supplier_id: uuid.UUID, version: int) -> DbRow:
    _authorize_profile_write(ctx, supplier_id)
    current = await _locked(ctx, supplier_id, version)
    _require_editable(current)
    return current


async def _touch(ctx: RequestContext, current: DbRow, part: str) -> DbRow:
    row = await _bump(ctx, current, {})
    await _emit(ctx, SUPPLIER_UPDATED, row, changed_fields=[part])
    return row


async def _child(
    ctx: RequestContext, table: Any, supplier_id: uuid.UUID, child_id: uuid.UUID, kind: str
) -> DbRow:
    row = (
        await ctx.db.execute(
            select(table).where(
                table.c.tenant_id == ctx.principal.tenant_id,
                table.c.supplier_id == supplier_id,
                table.c.id == child_id,
            )
        )
    ).one_or_none()
    if row is None:
        raise not_found(kind, child_id)
    return row


async def _clear_flag(
    ctx: RequestContext, table: Any, supplier_id: uuid.UUID, flag: str, **match: Any
) -> None:
    conditions = [
        table.c.tenant_id == ctx.principal.tenant_id,
        table.c.supplier_id == supplier_id,
        table.c[flag],
        *(table.c[k] == v for k, v in match.items()),
    ]
    await ctx.db.execute(
        update(table)
        .where(and_(*conditions))
        .values(**{flag: False}, version=table.c.version + 1, updated_at=func.now())
    )


async def add_contact(
    ctx: RequestContext, supplier_id: uuid.UUID, body: ContactCreate, version: int
) -> SupplierView:
    current = await _profile_locked(ctx, supplier_id, version)
    if body.is_primary:
        await _clear_flag(ctx, supplier_contact, supplier_id, "is_primary")
    contact_id, user = uuid7(), ctx.principal.user_id
    await ctx.db.execute(
        supplier_contact.insert().values(
            id=contact_id,
            tenant_id=ctx.principal.tenant_id,
            supplier_id=supplier_id,
            created_by=user,
            updated_by=user,
            **body.model_dump(),
        )
    )
    # Contacts are personal data: the audit entry names the contact, not its details.
    await recorder.record(
        ctx,
        "supplier.contact_added",
        "supplier",
        supplier_id,
        change_summary={"contact_id": contact_id},
    )
    return await view(ctx, await _touch(ctx, current, "contacts"))


async def update_contact(
    ctx: RequestContext,
    supplier_id: uuid.UUID,
    contact_id: uuid.UUID,
    body: ContactUpdate,
    version: int,
) -> SupplierView:
    current = await _profile_locked(ctx, supplier_id, version)
    contact = await _child(ctx, supplier_contact, supplier_id, contact_id, "supplier_contact")
    values = {k: getattr(body, k) for k in body.model_fields_set}
    if values.get("name", "") is None:
        raise field_error("name", "name cannot be cleared")
    if values.get("is_primary") is None:
        values.pop("is_primary", None)
    if values.get("status") is None:
        values.pop("status", None)
    changed = {k: v for k, v in values.items() if getattr(contact, k) != v}
    if not changed:
        return await view(ctx, current)
    if changed.get("is_primary"):
        await _clear_flag(ctx, supplier_contact, supplier_id, "is_primary")
    await ctx.db.execute(
        update(supplier_contact)
        .where(
            supplier_contact.c.tenant_id == ctx.principal.tenant_id,
            supplier_contact.c.id == contact_id,
        )
        .values(
            version=supplier_contact.c.version + 1,
            updated_at=func.now(),
            updated_by=ctx.principal.user_id,
            **changed,
        )
    )
    await recorder.record(
        ctx,
        "supplier.contact_changed",
        "supplier",
        supplier_id,
        change_summary={"contact_id": contact_id, "fields": sorted(changed)},
    )
    return await view(ctx, await _touch(ctx, current, "contacts"))


async def remove_contact(
    ctx: RequestContext, supplier_id: uuid.UUID, contact_id: uuid.UUID, version: int
) -> SupplierView:
    current = await _profile_locked(ctx, supplier_id, version)
    await _child(ctx, supplier_contact, supplier_id, contact_id, "supplier_contact")
    await ctx.db.execute(
        delete(supplier_contact).where(
            supplier_contact.c.tenant_id == ctx.principal.tenant_id,
            supplier_contact.c.id == contact_id,
        )
    )
    await recorder.record(
        ctx,
        "supplier.contact_removed",
        "supplier",
        supplier_id,
        change_summary={"contact_id": contact_id},
    )
    return await view(ctx, await _touch(ctx, current, "contacts"))


# ---------------------------------------------------------------- addresses


async def add_address(
    ctx: RequestContext, supplier_id: uuid.UUID, body: AddressCreate, version: int
) -> SupplierView:
    current = await _profile_locked(ctx, supplier_id, version)
    if body.is_default:
        await _clear_flag(ctx, supplier_address, supplier_id, "is_default", type=body.type)
    address_id, user = uuid7(), ctx.principal.user_id
    await ctx.db.execute(
        supplier_address.insert().values(
            id=address_id,
            tenant_id=ctx.principal.tenant_id,
            supplier_id=supplier_id,
            created_by=user,
            updated_by=user,
            **body.model_dump(),
        )
    )
    await recorder.record(
        ctx,
        "supplier.address_added",
        "supplier",
        supplier_id,
        change_summary={"address_id": address_id, "type": body.type},
    )
    return await view(ctx, await _touch(ctx, current, "addresses"))


async def update_address(
    ctx: RequestContext,
    supplier_id: uuid.UUID,
    address_id: uuid.UUID,
    body: AddressUpdate,
    version: int,
) -> SupplierView:
    current = await _profile_locked(ctx, supplier_id, version)
    address = await _child(ctx, supplier_address, supplier_id, address_id, "supplier_address")
    values = {k: getattr(body, k) for k in body.model_fields_set}
    for required in ("line1", "city", "country", "is_default"):
        if required in values and values[required] is None:
            raise field_error(required, f"{required} cannot be cleared")
    changed = {k: v for k, v in values.items() if getattr(address, k) != v}
    if not changed:
        return await view(ctx, current)
    if changed.get("is_default"):
        await _clear_flag(ctx, supplier_address, supplier_id, "is_default", type=address.type)
    await ctx.db.execute(
        update(supplier_address)
        .where(
            supplier_address.c.tenant_id == ctx.principal.tenant_id,
            supplier_address.c.id == address_id,
        )
        .values(
            version=supplier_address.c.version + 1,
            updated_at=func.now(),
            updated_by=ctx.principal.user_id,
            **changed,
        )
    )
    await recorder.record(
        ctx,
        "supplier.address_changed",
        "supplier",
        supplier_id,
        change_summary={"address_id": address_id, "fields": sorted(changed)},
    )
    return await view(ctx, await _touch(ctx, current, "addresses"))


async def remove_address(
    ctx: RequestContext, supplier_id: uuid.UUID, address_id: uuid.UUID, version: int
) -> SupplierView:
    current = await _profile_locked(ctx, supplier_id, version)
    await _child(ctx, supplier_address, supplier_id, address_id, "supplier_address")
    await ctx.db.execute(
        delete(supplier_address).where(
            supplier_address.c.tenant_id == ctx.principal.tenant_id,
            supplier_address.c.id == address_id,
        )
    )
    await recorder.record(
        ctx,
        "supplier.address_removed",
        "supplier",
        supplier_id,
        change_summary={"address_id": address_id},
    )
    return await view(ctx, await _touch(ctx, current, "addresses"))


# ---------------------------------------------------------------- approved categories


async def add_category(
    ctx: RequestContext, supplier_id: uuid.UUID, category_id: uuid.UUID, version: int
) -> SupplierView:
    _require_internal(ctx, Permission.SUPPLIER_UPDATE)
    current = await _locked(ctx, supplier_id, version)
    _require_editable(current)
    cat = await catalog.find_category(ctx, category_id)
    if cat is None or cat.status != "active":
        raise field_error("category_id", "no active category with this id", ErrorCode.NOT_FOUND)
    try:
        await ctx.db.execute(
            supplier_category.insert().values(
                id=uuid7(),
                tenant_id=ctx.principal.tenant_id,
                supplier_id=supplier_id,
                category_id=category_id,
                created_by=ctx.principal.user_id,
            )
        )
    except IntegrityError:
        raise conflict(f"{cat.code} is already approved for this supplier") from None
    await recorder.record(
        ctx,
        "supplier.category_added",
        "supplier",
        supplier_id,
        change_summary={"category_id": category_id, "category_code": cat.code},
    )
    return await view(ctx, await _touch(ctx, current, "categories"))


async def remove_category(
    ctx: RequestContext, supplier_id: uuid.UUID, category_id: uuid.UUID, version: int
) -> SupplierView:
    _require_internal(ctx, Permission.SUPPLIER_UPDATE)
    current = await _locked(ctx, supplier_id, version)
    _require_editable(current)
    result = await ctx.db.execute(
        delete(supplier_category).where(
            supplier_category.c.tenant_id == ctx.principal.tenant_id,
            supplier_category.c.supplier_id == supplier_id,
            supplier_category.c.category_id == category_id,
        )
    )
    if result.rowcount == 0:
        raise not_found("supplier_category", category_id)
    await recorder.record(
        ctx,
        "supplier.category_removed",
        "supplier",
        supplier_id,
        change_summary={"category_id": category_id},
    )
    return await view(ctx, await _touch(ctx, current, "categories"))
