import pytest
from fastapi.testclient import TestClient
from scai.config import ApiSettings
from scai.main import create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(ApiSettings(log_format="text")), raise_server_exceptions=False)
