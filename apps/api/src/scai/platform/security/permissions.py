"""Permission codes checked by the API. The database seeds the same codes (migration M03); a test
keeps them in sync. Add new codes here and in the migration of the module that introduces them."""

from enum import StrEnum


class Permission(StrEnum):
    TENANT_READ = "tenant:read"
    TENANT_CONFIGURE = "tenant:configure"
    ORG_READ = "org:read"
    ORG_MANAGE = "org:manage"
    USER_READ = "user:read"
    USER_INVITE = "user:invite"
    USER_MANAGE = "user:manage"
    ROLE_READ = "role:read"
    ROLE_ASSIGN = "role:assign"
    TEAM_READ = "team:read"
    TEAM_MANAGE = "team:manage"
    AUDIT_READ = "audit:read"
    # Catalog (M07, Prompt 11)
    CATALOG_READ = "catalog:read"
    CATALOG_MANAGE = "catalog:manage"
    PRODUCT_CREATE = "product:create"
    PRODUCT_UPDATE = "product:update"
    # Suppliers (M08, Prompt 12)
    SUPPLIER_READ = "supplier:read"
    SUPPLIER_CREATE = "supplier:create"
    SUPPLIER_UPDATE = "supplier:update"
    SUPPLIER_MANAGE_STATUS = "supplier:manage_status"
    SUPPLIER_APPROVE = "supplier:approve"
    SUPPLIER_PROFILE_READ = "supplier_profile:read"
    SUPPLIER_PROFILE_UPDATE = "supplier_profile:update"
    # Warehouses (M09, Prompt 13)
    WAREHOUSE_READ = "warehouse:read"
    WAREHOUSE_MANAGE = "warehouse:manage"
    LOCATION_MANAGE = "location:manage"
