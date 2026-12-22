from fastapi.testclient import TestClient
from scai.config import ApiSettings
from scai.main import create_app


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
