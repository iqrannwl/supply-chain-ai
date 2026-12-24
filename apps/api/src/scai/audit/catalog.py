"""Every audit action the platform may record (Prompt 10, PRD BR-GLB-10).

The recorder refuses an action that is not listed here, so the catalogue is the reference for what
the audit log can contain. Each module adds its actions when it is built; ``since`` names the
prompt that first records the action (later prompts are listed now so reviewers can see the
planned coverage: suppliers, inventory, requisitions, approvals, POs, documents, AI and
integrations).
"""

from dataclasses import dataclass
from enum import StrEnum


class Category(StrEnum):
    AUTH = "auth"
    AUTHZ = "authz"
    ORG = "org"
    IDENTITY = "identity"
    AUDIT = "audit"
    TENANT = "tenant"
    CATALOG = "catalog"
    SUPPLIER = "supplier"
    WAREHOUSE = "warehouse"
    INVENTORY = "inventory"
    PROCUREMENT = "procurement"
    APPROVAL = "approval"
    DOCUMENT = "document"
    AI = "ai"
    INTEGRATION = "integration"


@dataclass(frozen=True)
class AuditAction:
    code: str
    category: Category
    resource_type: str
    description: str
    since: int  # playbook prompt that first records it


def _a(
    code: str, category: Category, resource_type: str, description: str, since: int
) -> AuditAction:
    return AuditAction(code, category, resource_type, description, since)


C = Category
ACTIONS: dict[str, AuditAction] = {
    a.code: a
    for a in (
        # ---- authentication and authorization (security events) ----
        _a("auth.login_rejected", C.AUTH, "membership", "Genuine token refused: no access", 10),
        _a("auth.sessions_revoked", C.AUTH, "membership", "All sessions of a member ended", 9),
        _a("authz.denied", C.AUTHZ, "endpoint", "Action refused (403)", 9),
        _a("authz.not_visible", C.AUTHZ, "endpoint", "Record outside the caller's scope (404)", 10),
        # ---- tenant, org structure, members and roles ----
        _a("tenant.provisioned", C.TENANT, "tenant", "Tenant created by an operator", 9),
        _a("tenant.settings_updated", C.TENANT, "tenant_settings", "Tenant settings changed", 10),
        _a("org.legal_entity_created", C.ORG, "legal_entity", "Legal entity created", 9),
        _a("org.legal_entity_updated", C.ORG, "legal_entity", "Legal entity changed", 9),
        _a("org.legal_entity_archived", C.ORG, "legal_entity", "Legal entity archived", 9),
        _a("org.site_created", C.ORG, "site", "Site created", 9),
        _a("org.site_updated", C.ORG, "site", "Site changed", 9),
        _a("org.site_archived", C.ORG, "site", "Site archived", 9),
        _a("membership.created", C.IDENTITY, "membership", "Member added", 9),
        _a("membership.deactivated", C.IDENTITY, "membership", "Member deactivated", 9),
        _a("membership.reactivated", C.IDENTITY, "membership", "Member reactivated", 9),
        _a("role.assigned", C.IDENTITY, "membership", "Role granted in a scope", 9),
        _a("role.removed", C.IDENTITY, "membership", "Role removed", 9),
        # ---- the audit log itself ----
        _a("audit.exported", C.AUDIT, "audit_event", "Audit log exported", 10),
        _a("audit.purged", C.AUDIT, "audit_event", "Expired audit events deleted by retention", 10),
        # ---- catalog ----
        _a("catalog.uom_created", C.CATALOG, "uom", "Unit of measure created", 11),
        _a("catalog.uom_updated", C.CATALOG, "uom", "Unit of measure changed", 11),
        _a("catalog.uom_archived", C.CATALOG, "uom", "Unit of measure archived", 11),
        _a("catalog.category_created", C.CATALOG, "category", "Category created", 11),
        _a("catalog.category_updated", C.CATALOG, "category", "Category changed or moved", 11),
        _a("catalog.category_archived", C.CATALOG, "category", "Category archived", 11),
        _a("catalog.product_created", C.CATALOG, "product", "Product created", 11),
        _a("catalog.product_updated", C.CATALOG, "product", "Product changed", 11),
        _a("catalog.product_status_changed", C.CATALOG, "product", "Product status changed", 11),
        _a("catalog.product_uom_added", C.CATALOG, "product", "Unit added to a product", 11),
        _a("catalog.product_uom_changed", C.CATALOG, "product", "Product unit changed", 11),
        _a("catalog.product_uom_removed", C.CATALOG, "product", "Unit removed from a product", 11),
        _a("catalog.barcode_added", C.CATALOG, "product", "Barcode added to a product", 11),
        _a("catalog.barcode_removed", C.CATALOG, "product", "Barcode removed from a product", 11),
        # ---- suppliers ----
        _a("supplier.created", C.SUPPLIER, "supplier", "Supplier created", 12),
        _a("supplier.updated", C.SUPPLIER, "supplier", "Supplier changed", 12),
        _a("supplier.status_changed", C.SUPPLIER, "supplier", "Supplier onboarding status", 12),
        _a("supplier.contact_added", C.SUPPLIER, "supplier", "Supplier contact added", 12),
        _a("supplier.contact_changed", C.SUPPLIER, "supplier", "Supplier contact changed", 12),
        _a("supplier.contact_removed", C.SUPPLIER, "supplier", "Supplier contact removed", 12),
        _a("supplier.address_added", C.SUPPLIER, "supplier", "Supplier address added", 12),
        _a("supplier.address_changed", C.SUPPLIER, "supplier", "Supplier address changed", 12),
        _a("supplier.address_removed", C.SUPPLIER, "supplier", "Supplier address removed", 12),
        _a("supplier.category_added", C.SUPPLIER, "supplier", "Category approved for supplier", 12),
        _a("supplier.category_removed", C.SUPPLIER, "supplier", "Category approval removed", 12),
        _a("supplier.product_added", C.SUPPLIER, "supplier", "Supplier cross-reference added", 12),
        _a("supplier.product_changed", C.SUPPLIER, "supplier", "Cross-reference changed", 12),
        _a(
            "supplier.identifier_fields_updated",
            C.SUPPLIER,
            "tenant_settings",
            "Supplier identifier fields changed",
            12,
        ),
        _a("supplier.portal_user_invited", C.SUPPLIER, "supplier", "Portal access granted", 32),
        # ---- warehouses (13) ----
        _a("warehouse.created", C.WAREHOUSE, "warehouse", "Warehouse created", 13),
        _a("warehouse.updated", C.WAREHOUSE, "warehouse", "Warehouse changed", 13),
        _a("warehouse.status_changed", C.WAREHOUSE, "warehouse", "Warehouse status", 13),
        _a("location.created", C.WAREHOUSE, "location", "Location created", 13),
        _a("location.bulk_created", C.WAREHOUSE, "location", "Locations created in bulk", 13),
        _a("location.updated", C.WAREHOUSE, "location", "Location changed or moved", 13),
        _a("location.deactivated", C.WAREHOUSE, "location", "Location deactivated", 13),
        _a("location.reactivated", C.WAREHOUSE, "location", "Location reactivated", 13),
        _a("location.deleted", C.WAREHOUSE, "location", "Unused location deleted", 13),
        # ---- planned: inventory (14) ----
        _a("inventory.movement_posted", C.INVENTORY, "stock_ledger", "Stock movement posted", 14),
        _a("inventory.movement_reversed", C.INVENTORY, "stock_ledger", "Movement reversed", 14),
        _a("inventory.adjusted", C.INVENTORY, "stock_ledger", "Stock adjustment", 14),
        # ---- planned: procurement (16-19), approvals (20) ----
        _a("requisition.created", C.PROCUREMENT, "requisition", "Requisition created", 16),
        _a("requisition.updated", C.PROCUREMENT, "requisition", "Requisition changed", 16),
        _a("requisition.submitted", C.PROCUREMENT, "requisition", "Requisition submitted", 16),
        _a("requisition.cancelled", C.PROCUREMENT, "requisition", "Requisition cancelled", 16),
        _a("rfq.issued", C.PROCUREMENT, "rfq", "RFQ sent to suppliers", 17),
        _a("rfq.awarded", C.PROCUREMENT, "rfq", "RFQ awarded", 18),
        _a("po.created", C.PROCUREMENT, "purchase_order", "Purchase order created", 19),
        _a("po.submitted", C.PROCUREMENT, "purchase_order", "PO submitted for approval", 19),
        _a("po.sent", C.PROCUREMENT, "purchase_order", "PO sent to supplier", 19),
        _a("po.cancelled", C.PROCUREMENT, "purchase_order", "PO cancelled", 19),
        _a("approval.requested", C.APPROVAL, "approval_request", "Approval requested", 20),
        _a("approval.decided", C.APPROVAL, "approval_request", "Approve/reject decision", 20),
        _a("approval.delegated", C.APPROVAL, "approval_request", "Approval delegated", 20),
        # ---- planned: AI (22-27), documents (29-30), integrations (34-35) ----
        _a("ai.tool_executed", C.AI, "ai_tool_call", "AI tool call executed", 22),
        _a("ai.tool_denied", C.AI, "ai_tool_call", "AI tool call refused by policy", 27),
        _a("document.uploaded", C.DOCUMENT, "document", "Document uploaded", 29),
        _a("document.reviewed", C.DOCUMENT, "document", "Extraction reviewed", 30),
        _a("integration.connector_created", C.INTEGRATION, "connector", "Connector added", 34),
        _a("integration.connector_updated", C.INTEGRATION, "connector", "Connector changed", 34),
        _a("integration.credentials_rotated", C.INTEGRATION, "connector", "Secret rotated", 34),
        _a("integration.sync_started", C.INTEGRATION, "connector", "Manual sync started", 34),
    )
}


class UnknownAuditActionError(ValueError):
    """Programming error: add the action to the catalogue first."""


def lookup(code: str) -> AuditAction:
    try:
        return ACTIONS[code]
    except KeyError:
        raise UnknownAuditActionError(f"audit action {code!r} is not in the catalogue") from None
