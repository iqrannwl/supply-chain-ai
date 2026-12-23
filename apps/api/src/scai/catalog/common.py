"""Authorization and error helpers shared by the catalog services.

The catalog is shared across the whole tenant (endpoint catalogue scope ``T``):

- reading needs ``catalog:read`` in any scope, so a buyer scoped to one legal entity can still
  pick products;
- changing it needs the write permission **tenant-wide**, because a change affects every legal
  entity and site.
"""

from scai.platform.problems import conflict, duplicate, field_error, field_errors
from scai.platform.security.authz import require_permission, require_tenant_wide
from scai.platform.security.context import RequestContext
from scai.platform.security.permissions import Permission

__all__ = [
    "P",
    "conflict",
    "duplicate",
    "field_error",
    "field_errors",
    "require_read",
    "require_write",
]

P = Permission


def require_read(ctx: RequestContext) -> None:
    require_permission(ctx.principal, P.CATALOG_READ)


def require_write(ctx: RequestContext, permission: Permission) -> None:
    require_tenant_wide(ctx.principal, permission)
