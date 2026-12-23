"""FastAPI dependencies that authenticate a request and open its tenant-scoped transaction.

Order for every protected request: verify the bearer token → resolve the principal from the
database → set ``app.tenant_id`` for row-level security → run the endpoint → commit. Any error
rolls back. Security events are then recorded in a separate transaction (Prompt 10):

- a genuine token that grants no access → ``auth.login_rejected`` in the tenant's audit log when
  the tenant is known, otherwise in the platform audit log (throttled per subject and reason);
- a 403 → ``authz.denied``; a 404 for a record the caller cannot see → ``authz.not_visible``.

Tokens that fail signature or claim checks are logged (never stored): anyone can send garbage, and
storing it would let them fill the database.
"""

import hmac
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncEngine

from scai.audit import recorder
from scai.identity.principals import AuthenticationError, resolve_principal
from scai.platform.database import tenant_transaction
from scai.platform.security.authz import ForbiddenError, NotVisibleError
from scai.platform.security.context import RequestContext, Source
from scai.platform.security.principal import MembershipKind
from scai.platform.security.tokens import TokenError, TokenVerifier, VerifiedToken
from scai.shared import correlation
from scai.shared.errors import ApiError, ErrorCode

logger = logging.getLogger("scai.security")
_bearer = HTTPBearer(auto_error=False, description="OIDC access token (sent by the web BFF)")
_TRUSTED_SOURCES: frozenset[Source] = frozenset(("web", "portal"))
_REJECTION_THROTTLE_SECONDS = 60.0
_recent_rejections: dict[tuple[str, str, str], float] = {}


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
        logger.info("token rejected: %s", exc, extra={"security_event": "token_rejected"})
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
    source = _source(request, default_source)
    ip_hash = _ip_hash(request)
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
                raise AuthenticationError(
                    "supplier user is not linked to a supplier account",
                    reason_code="SUPPLIER_NOT_LINKED",
                    tenant_id=principal.tenant_id,
                    user_id=principal.user_id,
                    membership_id=principal.membership_id,
                )
        except AuthenticationError as rejected:
            await transaction.rollback()
            await _record_rejection(engine, token, rejected, source, ip_hash)
            raise
        except BaseException:
            await transaction.rollback()
            raise
        ctx = RequestContext(
            principal=principal,
            db=connection,
            correlation_id=correlation.get_current(),
            source=source,
            ip_hash=ip_hash,
        )
        try:
            yield ctx
        except (ForbiddenError, NotVisibleError) as denied:
            await transaction.rollback()
            await _record_denial(engine, ctx, denied)
            raise
        except BaseException:
            await transaction.rollback()
            raise
        else:
            await transaction.commit()


def _throttled(key: tuple[str, str, str]) -> bool:
    """One rejection record per subject and reason per minute and process: a deactivated user's
    open browser tab must not write a row on every request."""
    now = time.monotonic()
    if len(_recent_rejections) > 10_000:
        _recent_rejections.clear()
    last = _recent_rejections.get(key)
    if last is not None and now - last < _REJECTION_THROTTLE_SECONDS:
        return True
    _recent_rejections[key] = now
    return False


async def _record_rejection(
    engine: AsyncEngine,
    token: VerifiedToken,
    rejected: AuthenticationError,
    source: Source,
    ip_hash: str | None,
) -> None:
    if _throttled((rejected.reason_code, token.issuer, token.subject)):
        return
    summary = {"issuer": token.issuer, "subject": token.subject, "org": token.org_id}
    try:
        if rejected.tenant_id is not None:
            async with tenant_transaction(engine, rejected.tenant_id) as connection:
                await recorder.record_event(
                    connection,
                    tenant_id=rejected.tenant_id,
                    actor=recorder.Actor("user", rejected.user_id),
                    action="auth.login_rejected",
                    resource_type="membership",
                    resource_id=rejected.membership_id,
                    outcome="denied",
                    reason_code=rejected.reason_code,
                    correlation_id=correlation.get_current(),
                    source=source,
                    ip_hash=ip_hash,
                    change_summary=summary,
                )
        else:
            async with engine.begin() as connection:
                await recorder.record_platform(
                    connection,
                    "auth.login_rejected",
                    "membership",
                    None,
                    actor=recorder.Actor("user"),
                    outcome="denied",
                    reason_code=rejected.reason_code,
                    correlation_id=correlation.get_current(),
                    source=source,
                    ip_hash=ip_hash,
                    change_summary=summary,
                )
    except Exception:  # recording a rejection must not turn a 401 into a 500
        logger.exception("could not record rejected sign-in")


async def _record_denial(
    engine: AsyncEngine, ctx: RequestContext, denied: ForbiddenError | NotVisibleError
) -> None:
    if isinstance(denied, ForbiddenError):
        action, summary = (
            "authz.denied",
            {"permission": denied.permission.value} if denied.permission else None,
        )
    else:
        action, summary = "authz.not_visible", None
    try:
        async with tenant_transaction(engine, ctx.principal.tenant_id) as connection:
            await recorder.record(
                ctx,
                action,
                denied.resource_type,
                denied.resource_id,
                outcome="denied",
                reason_code=denied.code.value,
                change_summary=summary,
                connection=connection,
            )
    except Exception:  # auditing a denial must not turn a 403/404 into a 500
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
    supplier module as ``membership.supplier_id`` (M08, Prompt 12); a portal member without one,
    or whose supplier is archived, is refused.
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
