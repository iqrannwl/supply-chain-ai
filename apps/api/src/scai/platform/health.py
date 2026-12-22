"""Liveness and readiness endpoints (not versioned, not authenticated, no business data)."""

from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

ReadinessCheck = Callable[[], Awaitable[bool]]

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
            results[name] = "ok" if await check() else "failing"
        except Exception:  # a failing dependency must not crash the probe
            results[name] = "failing"
    ready = all(v == "ok" for v in results.values())
    body = Readiness(status="ready" if ready else "not_ready", checks=results)
    return JSONResponse(status_code=200 if ready else 503, content=body.model_dump())
