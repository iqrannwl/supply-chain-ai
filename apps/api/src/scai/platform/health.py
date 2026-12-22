"""Liveness and readiness endpoints (not versioned, not authenticated, no business data)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

ReadinessCheck = Callable[[], Awaitable[bool]]
CHECK_TIMEOUT_SECONDS = 3.0

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


class Liveness(BaseModel):
    status: str
    service: str
    release: str


class Readiness(BaseModel):
    status: str
    checks: dict[str, str]


@router.get("/healthz", response_model=Liveness, operation_id="health_liveness")
async def liveness(request: Request) -> Liveness:
    settings = request.app.state.settings
    return Liveness(status="ok", service="api", release=settings.release)


@router.get(
    "/readyz",
    response_model=Readiness,
    operation_id="health_readiness",
    responses={503: {"model": Readiness}},
)
async def readiness(request: Request) -> JSONResponse:
    checks: dict[str, ReadinessCheck] = request.app.state.readiness_checks
    results: dict[str, str] = {}
    for name, check in checks.items():
        try:
            ok = await asyncio.wait_for(check(), timeout=CHECK_TIMEOUT_SECONDS)
        except Exception:  # a failing or slow dependency must not crash or hang the probe
            logger.warning("readiness check failed: %s", name, exc_info=True)
            ok = False
        results[name] = "ok" if ok else "failing"
    ready = all(v == "ok" for v in results.values())
    body = Readiness(status="ready" if ready else "not_ready", checks=results)
    return JSONResponse(status_code=200 if ready else 503, content=body.model_dump())
