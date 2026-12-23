"""Authorization and error helpers shared by the catalog services.

The catalog is shared across the whole tenant (endpoint catalogue scope ``T``):

- reading needs ``catalog:read`` in any scope, so a buyer scoped to one legal entity can still
  pick products;
- changing it needs the write permission **tenant-wide**, because a change affects every legal
  entity and site.
"""

from sqlalchemy.exc import IntegrityError

from scai.platform.security.authz import ForbiddenError, require_permission
from scai.platform.security.context import RequestContext
from scai.platform.security.permissions import Permission
from scai.platform.security.principal import ResourceScope
from scai.shared.errors import ApiError, ErrorCode, FieldError

P = Permission


def require_read(ctx: RequestContext) -> None:
    require_permission(ctx.principal, P.CATALOG_READ)


def require_write(ctx: RequestContext, permission: Permission) -> None:
    require_permission(ctx.principal, permission)
    if not ctx.principal.allows(permission, ResourceScope()):
        raise ForbiddenError(permission, f"{permission.value} must be granted tenant-wide")


def field_error(field: str, message: str, code: ErrorCode = ErrorCode.VALIDATION_ERROR) -> ApiError:
    return field_errors({field: message}, code)


def field_errors(errors: dict[str, str], code: ErrorCode = ErrorCode.VALIDATION_ERROR) -> ApiError:
    """400 VALIDATION_ERROR; ``code`` is the per-field code (for example PRODUCT_INACTIVE)."""
    return ApiError(
        400,
        ErrorCode.VALIDATION_ERROR,
        "Validation error",
        errors=[FieldError(field=f, code=code, message=m) for f, m in errors.items()],
    )


def conflict(detail: str, code: ErrorCode = ErrorCode.INVALID_STATE_TRANSITION) -> ApiError:
    titles = {
        ErrorCode.UOM_FACTOR_LOCKED: "Unit factor locked",
        ErrorCode.INVALID_STATE_TRANSITION: "Invalid state transition",
    }
    return ApiError(409, code, titles.get(code, "Conflict"), detail)


def duplicate(error: IntegrityError, index: str, field: str, code: ErrorCode) -> ApiError | None:
    """Translate a unique-index violation into a 409 with a field error, or None."""
    if index not in str(error.orig):
        return None
    return ApiError(
        409,
        code,
        "Duplicate",
        errors=[FieldError(field=field, code=code, message="this value is already used")],
    )
