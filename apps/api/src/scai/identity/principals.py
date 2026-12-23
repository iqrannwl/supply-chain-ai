"""Turn a verified access token into a Principal (architecture §4):
(issuer, subject) → user; organization claim → tenant; active membership required; role
assignments → permissions and scopes. Any failure is a 401 with a generic message; the reason is
logged (without the token) for investigation."""

import logging
import uuid
from datetime import datetime
from typing import Any, NoReturn

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncConnection

from scai.identity.tables import app_user, permission, role, role_assignment, role_permission
from scai.platform.database import set_tenant
from scai.platform.security.permissions import Permission
from scai.platform.security.principal import (
    MembershipKind,
    Principal,
    Scope,
    ScopeType,
    build_grants,
)
from scai.platform.security.tokens import VerifiedToken
from scai.shared.errors import ApiError, ErrorCode

logger = logging.getLogger("scai.security")
_KNOWN_PERMISSIONS = {p.value: p for p in Permission}


class AuthenticationError(ApiError):
    """401. ``reason`` is for logs only; ``reason_code`` and the ids (when the token was genuine and
    matched a tenant) let the request context record the rejection in the audit log."""

    def __init__(
        self,
        reason: str,
        detail: str = "Authentication required",
        *,
        reason_code: str = "TOKEN_INVALID",
        tenant_id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        membership_id: uuid.UUID | None = None,
    ) -> None:
        super().__init__(401, ErrorCode.UNAUTHENTICATED, "Unauthenticated", detail)
        self.reason = reason
        self.reason_code = reason_code
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.membership_id = membership_id


def _reject(
    reason: str,
    token: VerifiedToken,
    code: str,
    row: Any = None,
    detail: str = "Authentication required",
) -> NoReturn:
    logger.warning(
        "authentication rejected: %s (issuer=%s, subject=%s)", reason, token.issuer, token.subject
    )
    raise AuthenticationError(
        reason,
        detail,
        reason_code=code,
        tenant_id=getattr(row, "tenant_id", None),
        user_id=getattr(row, "user_id", None),
        membership_id=getattr(row, "membership_id", None),
    )


async def resolve_principal(
    connection: AsyncConnection,
    token: VerifiedToken,
    *,
    expected_kind: MembershipKind,
    mfa_amr_values: frozenset[str],
) -> Principal:
    """Must run inside a transaction; sets the tenant for row-level security on success."""
    if token.org_id is None:
        _reject("token has no organization claim", token, "NO_ORG_CLAIM")
    row = (
        await connection.execute(
            text("SELECT * FROM app_resolve_login(:iss, :sub, :org)"),
            {"iss": token.issuer, "sub": token.subject, "org": token.org_id},
        )
    ).one_or_none()
    if row is None:
        _reject("no membership for subject in organization", token, "NO_MEMBERSHIP")
    if row.tenant_status != "active":
        _reject(f"tenant is {row.tenant_status}", token, "TENANT_INACTIVE", row)
    if row.user_status != "active":
        _reject("user is disabled", token, "USER_DISABLED", row)
    if row.membership_status != "active":
        _reject(f"membership is {row.membership_status}", token, "MEMBERSHIP_INACTIVE", row)
    if row.membership_kind != expected_kind:
        _reject(
            f"{row.membership_kind} membership used on the {expected_kind} surface",
            token,
            "WRONG_SURFACE",
            row,
        )
    revoked: datetime | None = row.sessions_revoked_at
    if revoked is not None and token.issued_at <= revoked.timestamp():
        _reject(
            "session was revoked after the token was issued",
            token,
            "SESSION_REVOKED",
            row,
            "Session has ended",
        )
    if expected_kind == "supplier" and row.supplier_status == "archived":
        _reject("the supplier account is archived", token, "SUPPLIER_ARCHIVED", row)
    if row.require_mfa and not mfa_amr_values.intersection(token.amr):
        _reject(
            "tenant requires MFA",
            token,
            "MFA_REQUIRED",
            row,
            "Multi-factor authentication is required",
        )

    tenant_id: uuid.UUID = row.tenant_id
    await set_tenant(connection, tenant_id)
    grant_rows = (
        await connection.execute(
            select(
                role.c.code,
                permission.c.code,
                role_assignment.c.scope_type,
                role_assignment.c.scope_id,
            )
            .select_from(
                role_assignment.join(role, role.c.id == role_assignment.c.role_id)
                .outerjoin(role_permission, role_permission.c.role_id == role.c.id)
                .outerjoin(permission, permission.c.id == role_permission.c.permission_id)
            )
            .where(
                role_assignment.c.membership_id == row.membership_id,
                role.c.audience == expected_kind,
            )
        )
    ).all()
    roles_only: set[tuple[str, Scope]] = set()
    rows: list[tuple[str, Permission, Scope]] = []
    for role_code, perm_code, scope_type, scope_id in grant_rows:
        scope = Scope(ScopeType(scope_type), scope_id)
        roles_only.add((role_code, scope))
        if perm_code in _KNOWN_PERMISSIONS:
            rows.append((role_code, _KNOWN_PERMISSIONS[perm_code], scope))
    roles, grants = build_grants(rows)

    await connection.execute(
        app_user.update()
        .where(
            app_user.c.id == row.user_id,
            (app_user.c.last_login_at.is_(None))
            | (app_user.c.last_login_at < text("now() - interval '5 minutes'")),
        )
        .values(last_login_at=text("now()"))
    )
    return Principal(
        tenant_id=tenant_id,
        user_id=row.user_id,
        membership_id=row.membership_id,
        kind=expected_kind,
        roles=frozenset(roles | roles_only),
        grants=grants,
        supplier_id=row.supplier_id if expected_kind == "supplier" else None,
    )
