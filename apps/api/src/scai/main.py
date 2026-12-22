"""FastAPI application factory. Run locally with ``make dev-api``."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from scai import __version__
from scai.config import ApiSettings
from scai.platform import database, health
from scai.platform.http import CorrelationIdMiddleware, install_error_handlers
from scai.shared.logging import configure_logging


def create_app(settings: ApiSettings | None = None) -> FastAPI:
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
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.include_router(health.router)
    return app
