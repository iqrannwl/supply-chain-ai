import asyncio

import pytest
from fastapi.testclient import TestClient
from scai.config import ApiSettings
from scai.main import create_app
from scai.platform import health


def test_liveness(client: TestClient) -> None:
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "service": "api", "release": "dev"}


def test_readiness_with_no_checks_is_ready(client: TestClient) -> None:
    resp = client.get("/readyz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ready", "checks": {}}


def test_readiness_reports_failing_check() -> None:
    app = create_app(ApiSettings(log_format="text"))

    async def failing() -> bool:
        raise RuntimeError("database down")

    async def passing() -> bool:
        return True

    app.state.readiness_checks = {"database": failing, "cache": passing}
    resp = TestClient(app).get("/readyz")
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "not_ready",
        "checks": {"database": "failing", "cache": "ok"},
    }


def test_readiness_reports_unreachable_database() -> None:
    settings = ApiSettings(
        log_format="text",
        database_url="postgresql+psycopg://scai_app:x@127.0.0.1:1/scai",  # type: ignore[arg-type]
    )
    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": {"database": "failing"}}


def test_slow_readiness_check_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health, "CHECK_TIMEOUT_SECONDS", 0.05)
    app = create_app(ApiSettings(log_format="text"))

    async def hangs() -> bool:
        await asyncio.sleep(5)
        return True

    app.state.readiness_checks = {"slow": hangs}
    response = TestClient(app).get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"] == {"slow": "failing"}
