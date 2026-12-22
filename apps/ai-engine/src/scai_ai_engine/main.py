"""AI engine HTTP app factory. Run locally with ``make dev-ai``."""

import logging

from fastapi import FastAPI
from pydantic import BaseModel

from scai_ai_engine import __version__
from scai_ai_engine.config import AiEngineSettings


class Liveness(BaseModel):
    status: str
    service: str
    release: str
    model_provider: str


def create_app(settings: AiEngineSettings | None = None) -> FastAPI:
    settings = settings or AiEngineSettings()
    logging.basicConfig(level=settings.log_level)
    app = FastAPI(title="SupplyChain AI engine", version=__version__, docs_url=None, redoc_url=None)

    @app.get("/healthz", response_model=Liveness)
    async def liveness() -> Liveness:
        return Liveness(
            status="ok",
            service="ai-engine",
            release=settings.release,
            model_provider=settings.model_provider,
        )

    @app.get("/readyz")
    async def readiness() -> dict[str, str]:
        return {"status": "ready"}

    return app
