"""Authorization decisions with the response codes the API standards require (§2.3):

- no permission at all for the endpoint → 403 FORBIDDEN (reveals nothing about any record);
- the record is outside every scope the caller can read, or belongs to another tenant → 404;
- the caller can read the record but not perform the action → 403 FORBIDDEN.
"""

import uuid
from dataclasses import dataclass

from scai.platform.security.permissions import Permission
from scai.platform.security.principal import Principal, ResourceScope
from scai.shared.errors import ApiError, ErrorCode


class ForbiddenError(ApiError):
    """403 that the request context records in the audit log as a denied attempt."""

    def __init__(
        self,
        permission: Permission | None,
        detail: str | None = None,
        *,
        code: ErrorCode = ErrorCode.FORBIDDEN,
        resource_type: str = "endpoint",
        resource_id: uuid.UUID | None = None,
    ) -> None:
        super().__init__(403, code, "Forbidden", detail)
        self.permission = permission
        self.resource_type = resource_type
        self.resource_id = resource_id


def not_found(resource: str = "Resource") -> ApiError:
    return ApiError(404, ErrorCode.NOT_FOUND, "Not found", f"{resource} not found")


def require_permission(principal: Principal, permission: Permission) -> None:
    if not principal.has_permission(permission):
        raise ForbiddenError(permission, f"missing permission {permission.value}")


@dataclass(frozen=True)
class Target:
    resource_type: str
    resource_id: uuid.UUID
    scope: ResourceScope


def authorize_read(principal: Principal, permission: Permission, target: Target) -> None:
    if not principal.allows(permission, target.scope):
        raise not_found(target.resource_type.replace("_", " ").capitalize())


def authorize_action(
    principal: Principal, read: Permission, action: Permission, target: Target
) -> None:
    authorize_read(principal, read, target)
    if not principal.allows(action, target.scope):
        raise ForbiddenError(
            action,
            f"missing permission {action.value} for this {target.resource_type}",
            resource_type=target.resource_type,
            resource_id=target.resource_id,
        )


def require_own_supplier(principal: Principal, record_supplier_id: uuid.UUID | None) -> None:
    """Supplier portal rule (NFR-ISO-07): a supplier user sees only records of its own supplier
    account. Anything else is reported as not found."""
    if (
        principal.kind != "supplier"
        or principal.supplier_id is None
        or record_supplier_id != principal.supplier_id
    ):
        raise not_found()
