from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict
from scai.config import ApiSettings
from scai.main import create_app
from scai.shared.errors import ApiError, ErrorCode


def _app_with_test_routes() -> FastAPI:
    app = create_app(ApiSettings(log_format="text"))

    class Body(BaseModel):
        model_config = ConfigDict(extra="forbid")
        quantity: str

    @app.post("/_test/echo")
    async def echo(body: Body) -> Body:
        return body

    @app.get("/_test/conflict")
    async def conflict() -> None:
        raise ApiError(409, ErrorCode.INSUFFICIENT_STOCK, "Insufficient stock", "Only 5 EA left.")

    @app.get("/_test/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    return app


def test_correlation_id_is_echoed() -> None:
    client = TestClient(_app_with_test_routes())
    resp = client.get("/healthz", headers={"X-Correlation-Id": "abc-123"})
    assert resp.headers["X-Correlation-Id"] == "abc-123"


def test_invalid_correlation_id_is_replaced() -> None:
    client = TestClient(_app_with_test_routes())
    resp = client.get("/healthz", headers={"X-Correlation-Id": "bad id with spaces"})
    cid = resp.headers["X-Correlation-Id"]
    assert cid != "bad id with spaces"
    assert len(cid) == 32


def test_unknown_route_is_problem_404() -> None:
    client = TestClient(_app_with_test_routes())
    resp = client.get("/api/v1/does-not-exist")
    assert resp.status_code == 404
    assert resp.headers["content-type"] == "application/problem+json"
    body = resp.json()
    assert body["code"] == "NOT_FOUND"
    assert body["correlation_id"] == resp.headers["X-Correlation-Id"]


def test_wrong_method_reported_as_404() -> None:
    client = TestClient(_app_with_test_routes())
    assert client.delete("/healthz").status_code == 404


def test_unknown_body_field_is_rejected() -> None:
    client = TestClient(_app_with_test_routes())
    resp = client.post("/_test/echo", json={"quantity": "1.5", "tenant_id": "x"})
    assert resp.status_code == 400
    body = resp.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert {"field": "tenant_id", "code": "UNKNOWN_FIELD"}.items() <= body["errors"][0].items()


def test_api_error_maps_to_problem() -> None:
    client = TestClient(_app_with_test_routes())
    resp = client.get("/_test/conflict")
    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == "INSUFFICIENT_STOCK"
    assert body["type"] == "https://docs.supplychain.ai/errors/insufficient-stock"
    assert body["detail"] == "Only 5 EA left."
    assert body["retryable"] is False


def test_unhandled_error_does_not_leak_details() -> None:
    client = TestClient(_app_with_test_routes(), raise_server_exceptions=False)
    resp = client.get("/_test/boom", headers={"X-Correlation-Id": "trace-1"})
    assert resp.status_code == 500
    assert "secret" not in resp.text
    assert resp.json()["code"] == "INTERNAL_ERROR"
    assert resp.headers["X-Correlation-Id"] == "trace-1"
