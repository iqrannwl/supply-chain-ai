import pytest
from fastapi.testclient import TestClient
from scai_ai_engine.config import AiEngineSettings
from scai_ai_engine.main import create_app


def test_healthz_reports_mock_provider() -> None:
    client = TestClient(create_app(AiEngineSettings()))
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["model_provider"] == "mock"


def test_unknown_provider_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCAI_AI_MODEL_PROVIDER", "some-real-provider")
    with pytest.raises(ValueError, match="model_provider"):
        AiEngineSettings()
