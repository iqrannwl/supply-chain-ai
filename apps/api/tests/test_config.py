import re
from pathlib import Path

import pytest
from scai.config import ApiSettings
from scai.shared.errors import ErrorCode

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_defaults_are_local_and_valid() -> None:
    settings = ApiSettings()
    assert settings.environment == "local"
    assert settings.expose_api_docs is True


def test_production_rejects_public_docs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCAI_ENVIRONMENT", "production")
    monkeypatch.setenv("SCAI_RELEASE", "1.0.0")
    with pytest.raises(ValueError, match="SCAI_EXPOSE_API_DOCS"):
        ApiSettings()


def test_production_rejects_debug_logging(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCAI_ENVIRONMENT", "production")
    monkeypatch.setenv("SCAI_RELEASE", "1.0.0")
    monkeypatch.setenv("SCAI_EXPOSE_API_DOCS", "false")
    monkeypatch.setenv("SCAI_LOG_LEVEL", "DEBUG")
    with pytest.raises(ValueError, match="DEBUG"):
        ApiSettings()


def test_valid_production_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCAI_ENVIRONMENT", "production")
    monkeypatch.setenv("SCAI_RELEASE", "1.0.0")
    monkeypatch.setenv("SCAI_EXPOSE_API_DOCS", "false")
    monkeypatch.setenv("SCAI_DATABASE_URL", "postgresql+psycopg://scai_app:x@db:5432/scai")
    assert ApiSettings().is_deployed


def test_deployed_requires_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCAI_ENVIRONMENT", "staging")
    monkeypatch.setenv("SCAI_RELEASE", "1.0.0")
    monkeypatch.delenv("SCAI_DATABASE_URL", raising=False)
    with pytest.raises(ValueError, match="SCAI_DATABASE_URL is required"):
        ApiSettings()


def test_database_url_must_use_psycopg_driver() -> None:
    with pytest.raises(ValueError, match="postgresql\\+psycopg://"):
        ApiSettings(database_url="postgresql://scai_app:x@db:5432/scai")  # type: ignore[arg-type]


def test_database_url_is_not_printed() -> None:
    settings = ApiSettings(
        database_url="postgresql+psycopg://scai_app:hunter2@db/scai"  # type: ignore[arg-type]
    )
    assert "hunter2" not in repr(settings)


def test_error_codes_match_documented_registry() -> None:
    """ErrorCode must equal the enum in docs/05-api/openapi/common.yaml."""
    text = (REPO_ROOT / "docs/05-api/openapi/common.yaml").read_text()
    block = text.split("    ErrorCode:", 1)[1].split("\n    Operation:", 1)[0]
    documented = set(re.findall(r"^\s+- ([A-Z_]+)$", block, flags=re.MULTILINE))
    assert documented == {c.value for c in ErrorCode}
