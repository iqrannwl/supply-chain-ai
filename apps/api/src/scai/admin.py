"""``scai-admin``: platform-operator commands that work across tenants.

Runs as the schema owner (``SCAI_MIGRATION_DATABASE_URL``), which is exempt from row-level
security, so it must only ever be run by an operator, never by the API. Every change is recorded in
the tenant's audit log with ``actor_type='system'`` and ``source='cli'``. (A dedicated, audited
``scai_platform`` login role replaces the owner connection before production; see the security
doc.)

Examples::

    scai-admin provision-tenant --slug acme --name "Acme Distribution" --org-id acme \\
        --issuer http://localhost:58080/realms/scai --admin-subject <idp sub> \\
        --admin-email admin@acme.example --admin-name "Acme Admin"
    scai-admin seed-dev          # synthetic demo tenants matching the local Keycloak realm
    scai-admin audit-purge --tenant acme           # dry run: count expired audit events
    scai-admin audit-purge --all-tenants --apply   # delete events past each tenant's retention

Operator actions are also written to ``platform_audit_event``.
"""

import argparse
import json
import os
import re
import sys
import uuid
from dataclasses import dataclass
from typing import Any

import psycopg

from scai.audit.catalog import lookup
from scai.audit.redaction import safe_summary
from scai.config import POSTGRES_SCHEME
from scai.shared.ids import uuid7

DEV_ISSUER_DEFAULT = "http://localhost:58080/realms/scai"


def _connect() -> psycopg.Connection[Any]:
    url = os.environ.get("SCAI_MIGRATION_DATABASE_URL")
    if not url:
        sys.exit(
            "SCAI_MIGRATION_DATABASE_URL is not set (run through `make` or `uv run --env-file`)"
        )
    return psycopg.connect(url.replace(POSTGRES_SCHEME, "postgresql://", 1))


def _audit(
    conn: psycopg.Connection[Any],
    tenant_id: uuid.UUID | None,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None,
    summary: dict[str, Any] | None = None,
    *,
    platform: bool = False,
) -> None:
    """Record an operator action in the tenant's audit log, or in the platform log."""
    lookup(action)
    table = "platform_audit_event" if platform else "audit_event"
    conn.execute(
        f"INSERT INTO {table} (id, tenant_id, occurred_at, actor_type, action, resource_type,"  # noqa: S608
        " resource_id, outcome, correlation_id, source, change_summary)"
        " VALUES (%s, %s, now(), 'system', %s, %s, %s, 'success', %s, 'cli', %s)",
        (
            uuid7(),
            tenant_id,
            action,
            resource_type,
            resource_id,
            uuid.uuid4().hex,
            json.dumps(safe_summary(summary)) if summary else None,
        ),
    )


@dataclass(frozen=True)
class Member:
    subject: str
    email: str
    name: str
    roles: tuple[tuple[str, str, str | None], ...]  # (role code, scope type, scope code)


def _ensure_user(conn: psycopg.Connection[Any], issuer: str, member: Member) -> uuid.UUID:
    row = conn.execute(
        "SELECT id FROM app_user WHERE idp_issuer = %s AND idp_subject = %s",
        (issuer, member.subject),
    ).fetchone()
    if row:
        return uuid.UUID(str(row[0]))
    user_id = uuid7()
    conn.execute(
        "INSERT INTO app_user (id, idp_issuer, idp_subject, email, display_name)"
        " VALUES (%s, %s, %s, %s, %s)",
        (user_id, issuer, member.subject, member.email, member.name),
    )
    return user_id


def _scope_id(
    conn: psycopg.Connection[Any], tenant_id: uuid.UUID, scope_type: str, code: str | None
) -> uuid.UUID | None:
    if scope_type == "tenant":
        return None
    table = {"legal_entity": "legal_entity", "site": "site", "warehouse": "warehouse"}.get(
        scope_type
    )
    if table is None or code is None:
        sys.exit(f"unsupported scope {scope_type}:{code}")
    row = conn.execute(
        f"SELECT id FROM {table} WHERE tenant_id = %s AND lower(code) = lower(%s)",  # noqa: S608
        (tenant_id, code),
    ).fetchone()
    if row is None:
        sys.exit(f"no {scope_type} with code {code!r} in this tenant")
    return uuid.UUID(str(row[0]))


def add_member(
    conn: psycopg.Connection[Any], tenant_id: uuid.UUID, issuer: str, member: Member
) -> uuid.UUID:
    user_id = _ensure_user(conn, issuer, member)
    row = conn.execute(
        "SELECT id FROM membership WHERE tenant_id = %s AND user_id = %s", (tenant_id, user_id)
    ).fetchone()
    if row:
        membership_id = uuid.UUID(str(row[0]))
    else:
        membership_id = uuid7()
        conn.execute(
            "INSERT INTO membership (id, tenant_id, user_id, kind, status)"
            " VALUES (%s, %s, %s, 'internal', 'active')",
            (membership_id, tenant_id, user_id),
        )
        _audit(
            conn,
            tenant_id,
            "membership.created",
            "membership",
            membership_id,
            {"email": member.email},
        )
    for role_code, scope_type, scope_code in member.roles:
        scope_id = _scope_id(conn, tenant_id, scope_type, scope_code)
        inserted = conn.execute(
            "INSERT INTO role_assignment (id, tenant_id, membership_id, role_id, scope_type,"
            " scope_id) SELECT %s, %s, %s, r.id, %s, %s FROM role r"
            " WHERE r.tenant_id IS NULL AND r.code = %s AND r.audience = 'internal'"
            " ON CONFLICT DO NOTHING RETURNING id",
            (uuid7(), tenant_id, membership_id, scope_type, scope_id, role_code),
        ).fetchone()
        if inserted:
            _audit(
                conn,
                tenant_id,
                "role.assigned",
                "membership",
                membership_id,
                {
                    "role": role_code,
                    "scope_type": scope_type,
                    "scope_id": str(scope_id) if scope_id else None,
                },
            )
    return membership_id


def provision_tenant(
    conn: psycopg.Connection[Any],
    *,
    slug: str,
    name: str,
    org_id: str,
    issuer: str,
    currency: str,
    timezone: str,
    region: str,
) -> tuple[uuid.UUID, bool]:
    """Create an active tenant mapped to an IdP organization. Returns (id, created)."""
    row = conn.execute("SELECT id FROM tenant WHERE slug = %s", (slug,)).fetchone()
    if row:
        return uuid.UUID(str(row[0])), False
    tenant_id = uuid7()
    conn.execute(
        "INSERT INTO tenant (id, name, slug, status, default_currency, default_timezone,"
        " data_region) VALUES (%s, %s, %s, 'active', %s, %s, %s)",
        (tenant_id, name, slug, currency, timezone, region),
    )
    conn.execute(
        "INSERT INTO tenant_settings (id, tenant_id) VALUES (%s, %s)", (uuid7(), tenant_id)
    )
    conn.execute(
        "INSERT INTO organization (id, tenant_id, name, idp_issuer, idp_org_id)"
        " VALUES (%s, %s, %s, %s, %s)",
        (uuid7(), tenant_id, name, issuer, org_id),
    )
    summary = {"slug": slug, "idp_org_id": org_id}
    _audit(conn, tenant_id, "tenant.provisioned", "tenant", tenant_id, summary)
    _audit(conn, tenant_id, "tenant.provisioned", "tenant", tenant_id, summary, platform=True)
    return tenant_id, True


def _ensure_org_unit(
    conn: psycopg.Connection[Any], tenant_id: uuid.UUID, table: str, values: dict[str, Any]
) -> uuid.UUID:
    row = conn.execute(
        f"SELECT id FROM {table} WHERE tenant_id = %s AND lower(code) = lower(%s)",  # noqa: S608
        (tenant_id, values["code"]),
    ).fetchone()
    if row:
        return uuid.UUID(str(row[0]))
    unit_id = uuid7()
    columns = ", ".join(["id", "tenant_id", *values])
    marks = ", ".join(["%s"] * (len(values) + 2))
    conn.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({marks})",  # noqa: S608
        (unit_id, tenant_id, *values.values()),
    )
    return unit_id


# Synthetic demo catalog (industrial / MRO wholesale). Codes and SKUs are invented.
DEMO_UOMS = [
    ("EA", "Each", 0),
    ("CS", "Case", 0),
    ("BX", "Box", 0),
    ("KG", "Kilogram", 3),
    ("M", "Metre", 2),
    ("L", "Litre", 3),
]
DEMO_CATEGORIES: list[tuple[str, str | None, str, list[dict[str, Any]]]] = [
    (
        "BEARINGS",
        None,
        "Bearings",
        [
            {
                "key": "material",
                "label": "Material",
                "type": "enum",
                "required": False,
                "options": ["chrome steel", "stainless", "ceramic"],
            }
        ],
    ),
    (
        "BALL-BEARINGS",
        "BEARINGS",
        "Ball bearings",
        [
            {"key": "bore_mm", "label": "Bore (mm)", "type": "number", "required": True},
            {"key": "sealed", "label": "Sealed", "type": "boolean", "required": False},
        ],
    ),
    (
        "FASTENERS",
        None,
        "Fasteners",
        [
            {"key": "thread", "label": "Thread", "type": "text", "required": True},
            {
                "key": "finish",
                "label": "Finish",
                "type": "enum",
                "required": False,
                "options": ["zinc", "plain", "stainless"],
            },
        ],
    ),
    ("SAFETY", None, "Safety equipment", []),
    (
        "GLOVES",
        "SAFETY",
        "Gloves",
        [
            {
                "key": "size",
                "label": "Size",
                "type": "enum",
                "required": True,
                "options": ["S", "M", "L", "XL"],
            }
        ],
    ),
    (
        "LUBRICANTS",
        None,
        "Lubricants",
        [{"key": "viscosity", "label": "Viscosity grade", "type": "text", "required": False}],
    ),
]
# (sku, name, category, base unit, attributes, cost, [(alternate unit, factor)])
DEMO_PRODUCTS: list[tuple[str, str, str, str, dict[str, Any], str, list[tuple[str, str]]]] = [
    *[
        (
            f"BRG-62{n:02d}",
            f"Deep groove ball bearing 62{n:02d}",
            "BALL-BEARINGS",
            "EA",
            {"bore_mm": str(bore), "sealed": n % 2 == 0, "material": "chrome steel"},
            f"{2.1 + n * 0.35:.2f}",
            [("BX", "10"), ("CS", "100")],
        )
        for n, bore in ((0, 10), (1, 12), (2, 15), (3, 17), (4, 20), (5, 25))
    ],
    *[
        (
            f"FST-M{d}-{length}",
            f"Hex bolt M{d} x {length} mm",
            "FASTENERS",
            "EA",
            {"thread": f"M{d}", "finish": "zinc"},
            f"{0.04 * d + length / 1000:.4f}",
            [("BX", "100"), ("CS", "1000")],
        )
        for d, length in ((6, 20), (8, 30), (10, 40), (12, 50))
    ],
    *[
        (
            f"GLV-NIT-{size}",
            f"Nitrile work gloves, size {size}",
            "GLOVES",
            "EA",
            {"size": size},
            "0.85",
            [("BX", "50"), ("CS", "500")],
        )
        for size in ("S", "M", "L", "XL")
    ],
    ("LUB-GR-EP2", "EP2 lithium grease", "LUBRICANTS", "KG", {"viscosity": "NLGI 2"}, "6.40", []),
    (
        "LUB-OIL-68",
        "Hydraulic oil ISO VG 68",
        "LUBRICANTS",
        "L",
        {"viscosity": "ISO VG 68"},
        "3.10",
        [],
    ),
    ("SAF-TAPE-50", "Floor marking tape, 50 mm", "SAFETY", "M", {}, "0.42", [("CS", "33")]),
    ("SAF-EYE-01", "Safety glasses, clear", "SAFETY", "EA", {}, "2.75", [("BX", "12")]),
    ("SAF-EAR-01", "Foam ear plugs (pair)", "SAFETY", "EA", {}, "0.09", [("BX", "200")]),
]


def seed_catalog(conn: psycopg.Connection[Any], tenant_id: uuid.UUID) -> None:
    """Idempotent: existing codes and SKUs are left as they are."""
    unit = {
        code: _ensure_org_unit(
            conn, tenant_id, "uom", {"code": code, "name": name, "decimal_places": places}
        )
        for code, name, places in DEMO_UOMS
    }
    cats: dict[str, tuple[uuid.UUID, str, int]] = {}
    for code, parent, name, schema in DEMO_CATEGORIES:
        row = conn.execute(
            "SELECT id, path, depth FROM category WHERE tenant_id = %s AND lower(code) = lower(%s)",
            (tenant_id, code),
        ).fetchone()
        if row is None:
            cat_id = uuid7()
            parent_id, parent_path, parent_depth = cats[parent] if parent else (None, "/", -1)
            path, depth = f"{parent_path}{cat_id}/", parent_depth + 1
            conn.execute(
                "INSERT INTO category (id, tenant_id, parent_id, code, name, path, depth,"
                " attribute_schema) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (cat_id, tenant_id, parent_id, code, name, path, depth, json.dumps(schema)),
            )
            row = (cat_id, path, depth)
        cats[code] = (uuid.UUID(str(row[0])), str(row[1]), int(row[2]))
    for sku, name, cat, base, attributes, cost, alternates in DEMO_PRODUCTS:
        exists = conn.execute(
            "SELECT 1 FROM product WHERE tenant_id = %s AND lower(sku) = lower(%s)",
            (tenant_id, sku),
        ).fetchone()
        if exists:
            continue
        product_id = uuid7()
        conn.execute(
            "INSERT INTO product (id, tenant_id, sku, name, category_id, base_uom_id, attributes,"
            " standard_cost, standard_cost_currency)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'USD')",
            (
                product_id,
                tenant_id,
                sku,
                name,
                cats[cat][0],
                unit[base],
                json.dumps(attributes),
                cost,
            ),
        )
        for code, factor, is_base in [(base, "1", True), *((c, f, False) for c, f in alternates)]:
            conn.execute(
                "INSERT INTO product_uom (id, tenant_id, product_id, uom_id, factor_to_base,"
                " is_base) VALUES (%s, %s, %s, %s, %s, %s)",
                (uuid7(), tenant_id, product_id, unit[code], factor, is_base),
            )
        conn.execute(
            "INSERT INTO product_barcode (id, tenant_id, product_id, barcode, barcode_type)"
            " VALUES (%s, %s, %s, %s, 'internal')",
            (uuid7(), tenant_id, product_id, f"ACME-{sku}"),
        )


# Identifier fields and suppliers for the demo tenant. Field labels are examples a tenant admin
# might configure; they encode no legal rules (Prompt 12: regional fields are configuration).
DEMO_IDENTIFIER_FIELDS: list[dict[str, Any]] = [
    {
        "key": "vat",
        "label": "VAT number",
        "required": True,
        "pattern": "[A-Z]{2}[0-9A-Z]{8,12}",
        "countries": ["DE", "GB", "NL"],
        "duplicate_check": True,
    },
    {
        "key": "tax_id",
        "label": "Tax ID",
        "required": False,
        "countries": ["US"],
        "duplicate_check": True,
    },
    {"key": "reg_no", "label": "Company registration number"},
]

# (code, legal name, country, currency, identifiers, status, net days, categories,
#  contact (name, email, title), address (line1, city, region, postal, country),
#  cross-references (product sku, supplier sku, purchase unit, pack, moq, lead days, preferred))
DEMO_SUPPLIERS: list[tuple[Any, ...]] = [
    (
        "NWB",
        "Northwind Bearings Inc.",
        "US",
        "USD",
        {"tax_id": "00-0000001"},
        "approved",
        30,
        ["BEARINGS"],
        ("Nora West", "nora.west@northwind.example", "Account manager"),
        ("100 Example Way", "Springfield", "IL", "62701", "US"),
        [
            ("BRG-6200", "NW-6200-2RS", "BX", "1", "5", 7, True),
            ("BRG-6201", "NW-6201-2RS", "BX", "1", "5", 7, True),
            ("BRG-6203", "NW-6203-2RS", "BX", "1", "5", 7, True),
        ],
    ),
    (
        "FFS",
        "Fieldline Fixings LLC",
        "US",
        "USD",
        {"tax_id": "00-0000002"},
        "approved",
        45,
        ["FASTENERS"],
        ("Felix Ford", "felix@fixings.example", "Inside sales"),
        ("2 Sample Street", "Columbus", "OH", "43004", "US"),
        [("FST-M6-20", "FX-M6X20-A2", "BX", "1", "10", 3, True)],
    ),
    (
        "HGS",
        "Hamburg Glove Systems GmbH",
        "DE",
        "EUR",
        {"vat": "DE000000001", "reg_no": "HRB 00001"},
        "approved",
        60,
        ["SAFETY"],
        ("Hanna Gross", "h.gross@hgs.example", "Key account"),
        ("Musterstrasse 1", "Hamburg", None, "20095", "DE"),
        [
            ("GLV-NIT-M", "HG-NIT-M-100", "BX", "1", "20", 21, True),
            ("GLV-NIT-L", "HG-NIT-L-100", "BX", "1", "20", 21, True),
        ],
    ),
    (
        "LUBR",
        "Lubricant Resources Ltd",
        "GB",
        "GBP",
        {"vat": "GB000000003"},
        "approved",
        30,
        ["LUBRICANTS"],
        ("Liam Reid", "liam@lubres.example", "Sales"),
        ("1 Example Road", "Leeds", None, "LS1 1AA", "GB"),
        [],
    ),
    (
        "SBI",
        "Second Bearing Imports Inc.",
        "US",
        "USD",
        {},
        "approved",
        30,
        ["BALL-BEARINGS"],
        ("Sam Bell", "sam@sbi.example", None),
        ("9 Sample Ave", "Dayton", "OH", "45402", "US"),
        [("BRG-6200", "SBI-6200", "BX", "1", None, 14, False)],
    ),
    (
        "NEWCO",
        "Newco Packaging Inc.",
        "US",
        "USD",
        {},
        "draft",
        None,
        [],
        ("Nia Cole", None, None),
        None,
        [],
    ),
    (
        "PEND",
        "Pending Tools B.V.",
        "NL",
        "EUR",
        {"vat": "NL000000004B01"},
        "pending_approval",
        30,
        [],
        ("Piet Jansen", "piet@pendingtools.example", None),
        ("Voorbeeldstraat 1", "Rotterdam", None, "3011", "NL"),
        [],
    ),
    (
        "SUSP",
        "Suspended Safety Co.",
        "US",
        "USD",
        {},
        "suspended",
        30,
        ["SAFETY"],
        ("Sid Park", None, None),
        None,
        [],
    ),
]
DEMO_PORTAL_SUPPLIER = "NWB"  # supplier@acme.example acts for this supplier


def _identifier_index(identifiers: dict[str, str]) -> list[str]:
    checked = {f["key"] for f in DEMO_IDENTIFIER_FIELDS if f.get("duplicate_check")}
    return sorted(
        f"{k}:{re.sub(r'[^0-9A-Za-z]', '', v).upper()}"
        for k, v in identifiers.items()
        if k in checked
    )


def seed_suppliers(conn: psycopg.Connection[Any], tenant_id: uuid.UUID) -> dict[str, uuid.UUID]:
    """Idempotent: existing supplier codes are left as they are. Needs the demo catalog."""
    conn.execute(
        "UPDATE tenant_settings SET supplier_identifier_fields = %s"
        " WHERE tenant_id = %s AND supplier_identifier_fields = '[]'::jsonb",
        (json.dumps(DEMO_IDENTIFIER_FIELDS), tenant_id),
    )
    ids: dict[str, uuid.UUID] = {}
    for (
        code,
        legal_name,
        country,
        currency,
        identifiers,
        status,
        net_days,
        categories,
        contact,
        address,
        crossrefs,
    ) in DEMO_SUPPLIERS:
        row = conn.execute(
            "SELECT id FROM supplier WHERE tenant_id = %s AND lower(code) = lower(%s)",
            (tenant_id, code),
        ).fetchone()
        if row is not None:
            ids[code] = uuid.UUID(str(row[0]))
            continue
        supplier_id = uuid7()
        ids[code] = supplier_id
        reason = "demo: quality hold" if status == "suspended" else None
        submitted = status != "draft"
        conn.execute(
            "INSERT INTO supplier (id, tenant_id, code, legal_name, country, default_currency,"
            " identifiers, identifier_index, payment_terms_net_days, payment_terms_text, status,"
            " status_reason, submitted_at, decided_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
            " CASE WHEN %s THEN now() END, CASE WHEN %s THEN now() END)",
            (
                supplier_id,
                tenant_id,
                code,
                legal_name,
                country,
                currency,
                json.dumps(identifiers),
                _identifier_index(identifiers),
                net_days,
                f"Net {net_days}" if net_days else None,
                status,
                reason,
                submitted,
                status in ("approved", "suspended"),
            ),
        )
        name, email, title = contact
        conn.execute(
            "INSERT INTO supplier_contact (id, tenant_id, supplier_id, name, email, role_title,"
            " is_primary) VALUES (%s, %s, %s, %s, %s, %s, true)",
            (uuid7(), tenant_id, supplier_id, name, email, title),
        )
        if address is not None:
            line1, city, region, postal, addr_country = address
            for kind in ("order", "remit"):
                conn.execute(
                    "INSERT INTO supplier_address (id, tenant_id, supplier_id, type, line1, city,"
                    " region, postal_code, country, is_default)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, true)",
                    (
                        uuid7(),
                        tenant_id,
                        supplier_id,
                        kind,
                        line1,
                        city,
                        region,
                        postal,
                        addr_country,
                    ),
                )
        for cat_code in categories:
            conn.execute(
                "INSERT INTO supplier_category (id, tenant_id, supplier_id, category_id)"
                " SELECT %s, %s, %s, id FROM category WHERE tenant_id = %s AND code = %s",
                (uuid7(), tenant_id, supplier_id, tenant_id, cat_code),
            )
        for sku, supplier_sku, unit, pack, moq, lead, preferred in crossrefs:
            conn.execute(
                "INSERT INTO supplier_product (id, tenant_id, supplier_id, product_id,"
                " supplier_sku, purchase_uom_id, pack_size, moq, lead_time_days, is_preferred)"
                " SELECT %s, %s, %s, p.id, %s, u.id, %s, %s, %s, %s"
                " FROM product p JOIN uom u ON u.tenant_id = p.tenant_id AND u.code = %s"
                " WHERE p.tenant_id = %s AND p.sku = %s",
                (
                    uuid7(),
                    tenant_id,
                    supplier_id,
                    supplier_sku,
                    pack,
                    moq,
                    lead,
                    preferred,
                    unit,
                    tenant_id,
                    sku,
                ),
            )
    return ids


def add_portal_member(
    conn: psycopg.Connection[Any],
    tenant_id: uuid.UUID,
    issuer: str,
    member: Member,
    supplier_id: uuid.UUID,
) -> uuid.UUID:
    """A supplier portal identity for one supplier (invitations arrive with the portal, Prompt
    32). Idempotent."""
    user_id = _ensure_user(conn, issuer, member)
    row = conn.execute(
        "SELECT id FROM membership WHERE tenant_id = %s AND user_id = %s", (tenant_id, user_id)
    ).fetchone()
    if row:
        return uuid.UUID(str(row[0]))
    membership_id = uuid7()
    conn.execute(
        "INSERT INTO membership (id, tenant_id, user_id, kind, status, supplier_id)"
        " VALUES (%s, %s, %s, 'supplier', 'active', %s)",
        (membership_id, tenant_id, user_id, supplier_id),
    )
    conn.execute(
        "INSERT INTO role_assignment (id, tenant_id, membership_id, role_id, scope_type)"
        " SELECT %s, %s, %s, id, 'tenant' FROM role"
        " WHERE tenant_id IS NULL AND code = 'supplier_user'",
        (uuid7(), tenant_id, membership_id),
    )
    _audit(
        conn,
        tenant_id,
        "membership.created",
        "membership",
        membership_id,
        {"email": member.email, "supplier_id": str(supplier_id)},
    )
    return membership_id


# Synthetic demo warehouses: (code, site code, name, layout). A layout is a list of levels, each
# (level, codes); every location gets every code of the next level below it.
DEMO_WAREHOUSES: list[tuple[str, str, str, list[tuple[str, list[str]]]]] = [
    (
        "CHI1",
        "CHI",
        "Chicago main warehouse",
        [
            ("zone", ["A", "B"]),
            ("aisle", ["01", "02"]),
            ("rack", ["R1", "R2"]),
            ("bin", ["B01", "B02", "B03", "B04"]),
        ],
    ),
    ("HAM1", "HAM", "Hamburg warehouse", [("bin", [f"B{n:03d}" for n in range(1, 21)])]),
]
_SYSTEM_LOCATIONS = (
    ("receiving", "RECEIVING", "Receiving", "default_receiving_location_id"),
    ("quarantine", "QUARANTINE", "Quarantine", "default_quarantine_location_id"),
    ("transit", "TRANSIT", "Inbound in transit", "transit_location_id"),
)


def seed_warehouses(conn: psycopg.Connection[Any], tenant_id: uuid.UUID) -> None:
    """Idempotent: a warehouse whose code exists is left alone."""
    for code, site_code, name, layout in DEMO_WAREHOUSES:
        site = conn.execute(
            "SELECT id, timezone FROM site WHERE tenant_id = %s AND code = %s",
            (tenant_id, site_code),
        ).fetchone()
        exists = conn.execute(
            "SELECT 1 FROM warehouse WHERE tenant_id = %s AND lower(code) = lower(%s)",
            (tenant_id, code),
        ).fetchone()
        if site is None or exists:
            continue
        warehouse_id = uuid7()
        system = {t: uuid7() for t, *_ in _SYSTEM_LOCATIONS}
        conn.execute(
            "INSERT INTO warehouse (id, tenant_id, site_id, code, name, timezone,"
            " default_receiving_location_id, default_quarantine_location_id, transit_location_id)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                warehouse_id,
                tenant_id,
                site[0],
                code,
                name,
                site[1],
                system["receiving"],
                system["quarantine"],
                system["transit"],
            ),
        )
        rows: list[tuple[Any, ...]] = [
            (system[t], tenant_id, warehouse_id, None, "bin", c, f"{code}-{c}", n, t, True)
            for t, c, n, _ in _SYSTEM_LOCATIONS
        ]
        parents: list[tuple[uuid.UUID | None, str]] = [(None, code)]
        for level, codes in layout:
            below: list[tuple[uuid.UUID | None, str]] = []
            for parent_id, parent_path in parents:
                for c in codes:
                    location_id = uuid7()
                    path = f"{parent_path}-{c}"
                    rows.append(
                        (
                            location_id,
                            tenant_id,
                            warehouse_id,
                            parent_id,
                            level,
                            c,
                            path,
                            None,
                            None,
                            level == "bin",
                        )
                    )
                    below.append((location_id, path))
            parents = below
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO location (id, tenant_id, warehouse_id, parent_id, level, code,"
                " full_path_code, name, system_type, is_stockable)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                rows,
            )
        _audit(
            conn,
            tenant_id,
            "warehouse.created",
            "warehouse",
            warehouse_id,
            {"code": code, "site_id": str(site[0]), "locations": len(rows)},
        )


# Synthetic demo data (CLAUDE.md rule 12). Subjects match infrastructure/docker/keycloak/realm.
DEV_TENANTS: list[dict[str, Any]] = [
    {
        "slug": "acme",
        "name": "Acme Distribution (demo)",
        "org_id": "acme",
        "currency": "USD",
        "timezone": "America/Chicago",
        "legal_entities": [
            ("ACME-US", "Acme Distribution Inc.", "USD"),
            ("ACME-DE", "Acme Distribution GmbH", "EUR"),
        ],
        "sites": [
            ("CHI", "ACME-US", "Chicago DC", "America/Chicago"),
            ("HAM", "ACME-DE", "Hamburg DC", "Europe/Berlin"),
        ],
        "members": [
            Member(
                "6f1d3c3e-0d6a-4c7b-9d43-1a0000000001",
                "admin@acme.example",
                "Ada Admin",
                (("tenant_admin", "tenant", None),),
            ),
            Member(
                "6f1d3c3e-0d6a-4c7b-9d43-1a0000000002",
                "buyer@acme.example",
                "Ben Buyer",
                (("buyer", "legal_entity", "ACME-US"),),
            ),
            Member(
                "6f1d3c3e-0d6a-4c7b-9d43-1a0000000003",
                "auditor@acme.example",
                "Ava Auditor",
                (("auditor", "tenant", None),),
            ),
            Member(
                "6f1d3c3e-0d6a-4c7b-9d43-1a0000000005",
                "catalog@acme.example",
                "Cal Catalog",
                (("catalog_manager", "tenant", None),),
            ),
            Member(
                "6f1d3c3e-0d6a-4c7b-9d43-1a0000000006",
                "sourcing@acme.example",
                "Sam Sourcing",
                (("buyer", "tenant", None),),
            ),
            Member(
                "6f1d3c3e-0d6a-4c7b-9d43-1a0000000007",
                "approver@acme.example",
                "Abe Approver",
                (("approver", "tenant", None),),
            ),
            Member(
                "6f1d3c3e-0d6a-4c7b-9d43-1a0000000009",
                "operator@acme.example",
                "Olu Operator",
                (("warehouse_operator", "warehouse", "CHI1"),),
            ),
        ],
        "warehouses": True,
        "catalog": "acme",
        "portal_member": Member(
            "6f1d3c3e-0d6a-4c7b-9d43-1a0000000008", "supplier@acme.example", "Sue Supplier", ()
        ),
    },
    {
        "slug": "globex",
        "name": "Globex Supply (demo)",
        "org_id": "globex",
        "currency": "EUR",
        "timezone": "Europe/Berlin",
        "legal_entities": [("GLX-NL", "Globex Supply B.V.", "EUR")],
        "sites": [("RTM", "GLX-NL", "Rotterdam DC", "Europe/Amsterdam")],
        "members": [
            Member(
                "6f1d3c3e-0d6a-4c7b-9d43-1a0000000004",
                "admin@globex.example",
                "Gil Admin",
                (("tenant_admin", "tenant", None),),
            ),
        ],
    },
]


def seed_dev(conn: psycopg.Connection[Any], issuer: str) -> None:
    for spec in DEV_TENANTS:
        tenant_id, created = provision_tenant(
            conn,
            slug=spec["slug"],
            name=spec["name"],
            org_id=spec["org_id"],
            issuer=issuer,
            currency=spec["currency"],
            timezone=spec["timezone"],
            region="local",
        )
        les = {
            code: _ensure_org_unit(
                conn, tenant_id, "legal_entity", {"code": code, "name": name, "base_currency": cur}
            )
            for code, name, cur in spec["legal_entities"]
        }
        for code, le_code, name, tz in spec["sites"]:
            _ensure_org_unit(
                conn,
                tenant_id,
                "site",
                {"code": code, "legal_entity_id": les[le_code], "name": name, "timezone": tz},
            )
        if spec.get("warehouses"):
            seed_warehouses(conn, tenant_id)  # before members: one is scoped to a warehouse
        for member in spec["members"]:
            add_member(conn, tenant_id, issuer, member)
        if spec.get("catalog"):
            seed_catalog(conn, tenant_id)
            suppliers = seed_suppliers(conn, tenant_id)
            add_portal_member(
                conn, tenant_id, issuer, spec["portal_member"], suppliers[DEMO_PORTAL_SUPPLIER]
            )
        print(f"{'created' if created else 'exists '} tenant {spec['slug']} ({tenant_id})")  # noqa: T201


def audit_purge(
    conn: psycopg.Connection[Any], *, slugs: list[str] | None, apply: bool, batch: int = 10_000
) -> dict[str, int]:
    """Count (or, with ``apply``, delete) audit events older than each tenant's retention period.
    Deletion goes through ``app_purge_expired_audit``, which the database allows only for expired
    rows; every applied purge is recorded in both the tenant and the platform audit logs."""
    query = "SELECT id, slug FROM tenant"
    rows = (
        conn.execute(query + " WHERE slug = ANY(%s) ORDER BY slug", (slugs,)).fetchall()
        if slugs
        else conn.execute(query + " ORDER BY slug").fetchall()
    )
    if slugs and len(rows) != len(set(slugs)):
        missing = sorted(set(slugs) - {slug for _, slug in rows})
        sys.exit(f"unknown tenant: {', '.join(missing)}")
    result: dict[str, int] = {}
    for tenant_id, slug in rows:
        total = 0
        while True:
            row = conn.execute(
                "SELECT app_purge_expired_audit(%s, %s, %s)", (tenant_id, apply, batch)
            ).fetchone()
            count = int(row[0]) if row else 0
            total += count
            if not apply or count < batch:
                break
        if apply and total:
            summary = {"deleted": total}
            _audit(conn, tenant_id, "audit.purged", "audit_event", None, summary)
            _audit(conn, tenant_id, "audit.purged", "audit_event", None, summary, platform=True)
        conn.commit()
        result[slug] = total
    return result


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="scai-admin", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("provision-tenant", help="create a tenant and its first tenant_admin")
    p.add_argument("--slug", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--org-id", required=True, help="organization id in the IdP's token claim")
    p.add_argument("--issuer", required=True, help="IdP issuer URL, exactly as in tokens")
    p.add_argument("--currency", default="USD")
    p.add_argument("--timezone", default="UTC")
    p.add_argument("--region", default="local")
    p.add_argument("--admin-subject", required=True, help="the admin's `sub` at the IdP")
    p.add_argument("--admin-email", required=True)
    p.add_argument("--admin-name", required=True)
    s = sub.add_parser("seed-dev", help="synthetic demo tenants for the local Keycloak realm")
    s.add_argument("--issuer", default=os.environ.get("SCAI_AUTH_ISSUER", DEV_ISSUER_DEFAULT))
    r = sub.add_parser("audit-purge", help="count or delete audit events past retention")
    target = r.add_mutually_exclusive_group(required=True)
    target.add_argument("--tenant", action="append", dest="tenants", metavar="SLUG")
    target.add_argument("--all-tenants", action="store_true")
    r.add_argument("--apply", action="store_true", help="delete; without it, only count")
    args = parser.parse_args(argv)

    with _connect() as conn:
        if args.command == "provision-tenant":
            tenant_id, created = provision_tenant(
                conn,
                slug=args.slug,
                name=args.name,
                org_id=args.org_id,
                issuer=args.issuer,
                currency=args.currency,
                timezone=args.timezone,
                region=args.region,
            )
            add_member(
                conn,
                tenant_id,
                args.issuer,
                Member(
                    args.admin_subject,
                    args.admin_email,
                    args.admin_name,
                    (("tenant_admin", "tenant", None),),
                ),
            )
            print(f"{'created' if created else 'exists'} tenant {args.slug} ({tenant_id})")  # noqa: T201
        elif args.command == "audit-purge":
            counts = audit_purge(conn, slugs=args.tenants, apply=args.apply)
            verb = "deleted" if args.apply else "would delete"
            for slug, count in counts.items():
                print(f"{slug}: {verb} {count} expired audit events")  # noqa: T201
        else:
            if os.environ.get("SCAI_ENVIRONMENT", "local") not in ("local", "test"):
                sys.exit("seed-dev only runs in local or test environments")
            seed_dev(conn, args.issuer)
