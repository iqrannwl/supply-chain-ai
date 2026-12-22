"""FastAPI application factory. Run locally with ``make dev-api``."""

from fastapi import FastAPI

from scai import __version__
from scai.config import ApiSettings
from scai.platform import health
from scai.platform.http import CorrelationIdMiddleware, install_error_handlers
from scai.shared.logging import configure_logging


def create_app(settings: ApiSettings | None = None) -> FastAPI:
    settings = settings or ApiSettings()
    configure_logging("api", settings.log_level, settings.log_format)
    docs = settings.expose_api_docs
    app = FastAPI(
        title="SupplyChain AI API",
        version=__version__,
        openapi_url="/api/v1/openapi.json" if docs else None,
        docs_url="/api/v1/docs" if docs else None,
        redoc_url=None,
    )
    app.state.settings = settings
    # Dependency readiness checks are registered by later prompts (DB, broker, …).
    app.state.readiness_checks = {}
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.include_router(health.router)
    return app
