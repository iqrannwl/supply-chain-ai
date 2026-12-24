"""FastAPI application factory. Run locally with ``make dev-api``."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from scai import __version__
from scai.audit.router import router as audit_router
from scai.catalog.router import router as catalog_router
from scai.config import ApiSettings
from scai.identity.router import router as identity_router
from scai.platform import database, health
from scai.platform.http import CorrelationIdMiddleware, install_error_handlers
from scai.platform.security.tokens import JwksKeySource, KeySource, TokenVerifier
from scai.shared.logging import configure_logging
from scai.suppliers.router import portal_router as supplier_portal_router
from scai.suppliers.router import router as suppliers_router
from scai.tenancy.router import router as tenancy_router
from scai.warehouses.router import router as warehouses_router


def build_token_verifier(
    settings: ApiSettings, keys: KeySource | None = None
) -> TokenVerifier | None:
    if settings.auth_issuer is None:
        return None
    if keys is None:
        if settings.auth_jwks_url is None:
            raise ValueError("SCAI_AUTH_JWKS_URL is required when SCAI_AUTH_ISSUER is set")
        keys = JwksKeySource(settings.auth_jwks_url)
    return TokenVerifier(
        issuer=settings.auth_issuer,
        audiences=(settings.auth_audience, settings.auth_portal_audience),
        keys=keys,
        org_claim=settings.auth_org_claim,
        leeway_seconds=settings.auth_leeway_seconds,
    )


def create_app(
    settings: ApiSettings | None = None, *, token_keys: KeySource | None = None
) -> FastAPI:
    """``token_keys`` replaces the JWKS download (tests use a local key pair)."""
    settings = settings or ApiSettings()
    configure_logging("api", settings.log_level, settings.log_format)
    readiness_checks: dict[str, health.ReadinessCheck] = {}
    engine = None
    if settings.database_url is not None:
        engine = database.create_engine(settings.database_url.get_secret_value())
        readiness_checks["database"] = database.readiness_check(engine)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if engine is not None:
            await engine.dispose()

    docs = settings.expose_api_docs
    app = FastAPI(
        title="SupplyChain AI API",
        version=__version__,
        openapi_url="/api/v1/openapi.json" if docs else None,
        docs_url="/api/v1/docs" if docs else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db_engine = engine
    app.state.readiness_checks = readiness_checks
    app.state.token_verifier = build_token_verifier(settings, token_keys)
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(identity_router)
    app.include_router(tenancy_router)
    app.include_router(audit_router)
    app.include_router(catalog_router)
    app.include_router(suppliers_router)
    app.include_router(warehouses_router)
    app.include_router(supplier_portal_router)
    return app
