"""FastAPI dependencies that authenticate a request and open its tenant-scoped transaction.

Order for every protected request: verify the bearer token → resolve the principal from the
database → set ``app.tenant_id`` for row-level security → run the endpoint → commit. Any error
rolls back; a 403 is then recorded as a denied attempt in a separate transaction.
"""

import hmac
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncEngine

from scai.audit import recorder
from scai.identity.principals import AuthenticationError, resolve_principal
from scai.platform.database import tenant_transaction
from scai.platform.security.authz import ForbiddenError
from scai.platform.security.context import RequestContext, Source
from scai.platform.security.principal import MembershipKind
from scai.platform.security.tokens import TokenError, TokenVerifier, VerifiedToken
from scai.shared import correlation
from scai.shared.errors import ApiError, ErrorCode

logger = logging.getLogger("scai.security")
_bearer = HTTPBearer(auto_error=False, description="OIDC access token (sent by the web BFF)")
_TRUSTED_SOURCES: frozenset[Source] = frozenset(("web", "portal"))


async def _verified_token(
    request: Request, credentials: HTTPAuthorizationCredentials | None, audience: str
) -> VerifiedToken:
    verifier: TokenVerifier | None = request.app.state.token_verifier
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("no bearer token")
    if verifier is None:
        raise AuthenticationError("authentication is not configured")
    try:
        return await verifier.verify(credentials.credentials, audience=audience)
    except TokenError as exc:
        logger.info("token rejected: %s", exc)
        raise AuthenticationError(str(exc)) from None


def _engine(request: Request) -> AsyncEngine:
    engine: AsyncEngine | None = request.app.state.db_engine
    if engine is None:
        raise ApiError(503, ErrorCode.DEPENDENCY_UNAVAILABLE, "Service unavailable", retryable=True)
    return engine


def _ip_hash(request: Request) -> str | None:
    salt = request.app.state.settings.audit_ip_salt
    if salt is None or request.client is None:
        return None
    digest = hmac.new(salt.get_secret_value().encode(), request.client.host.encode(), "sha256")
    return digest.hexdigest()[:32]


def _source(request: Request, default: Source) -> Source:
    # Only the BFF sends X-Request-Source; anything unexpected falls back to the surface default.
    value = request.headers.get("X-Request-Source", "")
    return value if value in _TRUSTED_SOURCES else default


@asynccontextmanager
async def _context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
    *,
    audience: str,
    kind: MembershipKind,
    default_source: Source,
) -> AsyncIterator[RequestContext]:
    token = await _verified_token(request, credentials, audience)
    engine = _engine(request)
    settings = request.app.state.settings
    async with engine.connect() as connection:
        transaction = await connection.begin()
        try:
            principal = await resolve_principal(
                connection,
                token,
                expected_kind=kind,
                mfa_amr_values=frozenset(settings.auth_mfa_amr_values),
            )
            if kind == "supplier" and principal.supplier_id is None:
                raise AuthenticationError("supplier user is not linked to a supplier account")
        except BaseException:
            await transaction.rollback()
            raise
        ctx = RequestContext(
            principal=principal,
            db=connection,
            correlation_id=correlation.get_current(),
            source=_source(request, default_source),
            ip_hash=_ip_hash(request),
        )
        try:
            yield ctx
        except ForbiddenError as denied:
            await transaction.rollback()
            await _record_denial(engine, ctx, denied)
            raise
        except BaseException:
            await transaction.rollback()
            raise
        else:
            await transaction.commit()


async def _record_denial(engine: AsyncEngine, ctx: RequestContext, denied: ForbiddenError) -> None:
    try:
        async with tenant_transaction(engine, ctx.principal.tenant_id) as connection:
            await recorder.record(
                ctx,
                "authz.denied",
                denied.resource_type,
                denied.resource_id,
                outcome="denied",
                reason_code=denied.code.value,
                change_summary={"permission": denied.permission.value}
                if denied.permission
                else None,
                connection=connection,
            )
    except Exception:  # auditing a denial must not turn a 403 into a 500
        logger.exception("could not record denied attempt")


async def internal_context(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AsyncIterator[RequestContext]:
    """Internal users on /api/v1 (audience ``scai-api``)."""
    # `async with`, not `async for`: errors raised by the endpoint must reach _context so it can
    # roll back and audit denials.
    async with _context(
        request,
        credentials,
        audience=request.app.state.settings.auth_audience,
        kind="internal",
        default_source="api",
    ) as ctx:
        yield ctx


async def portal_context(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AsyncIterator[RequestContext]:
    """Supplier portal users on /portal/v1 (audience ``scai-portal``, separate OIDC client).

    A supplier principal must be linked to exactly one supplier account; portal queries then filter
    by ``principal.supplier_id`` (``authz.require_own_supplier``). The link table arrives with the
    supplier module (M08, Prompt 12); until then every portal sign-in is refused.
    """
    async with _context(
        request,
        credentials,
        audience=request.app.state.settings.auth_portal_audience,
        kind="supplier",
        default_source="portal",
    ) as ctx:
        yield ctx


# scope="function": commit/rollback happens before the response is sent, so a failed commit can
# never follow a success response.
Ctx = Annotated[RequestContext, Depends(internal_context, scope="function")]
PortalCtx = Annotated[RequestContext, Depends(portal_context, scope="function")]
