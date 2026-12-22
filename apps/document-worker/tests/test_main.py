import json
import socket
import urllib.request

import pytest
from scai.shared.health_server import start_health_server
from scai_document_worker.main import SERVICE, Settings


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_default_settings_are_valid() -> None:
    settings = Settings()
    assert settings.health_port == 8092


def test_health_probe_responds() -> None:
    port = _free_port()
    server = start_health_server("127.0.0.1", port, SERVICE)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as resp:
            assert resp.status == 200
            assert json.loads(resp.read()) == {"status": "ok", "service": SERVICE}
    finally:
        server.shutdown()


def test_deployed_settings_require_release(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCAI_ENVIRONMENT", "production")
    with pytest.raises(ValueError, match="SCAI_RELEASE"):
        Settings()
