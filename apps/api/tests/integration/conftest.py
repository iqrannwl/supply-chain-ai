"""Integration-test fixtures shared by every module in this folder."""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from scai.config import ApiSettings
from scai.main import create_app

from .support import TEST_ISSUER, TokenFactory


@pytest.fixture(scope="module")
def api(tokens: TokenFactory) -> Iterator[TestClient]:
    settings = ApiSettings(
        log_format="text",
        database_url=os.environ["SCAI_DATABASE_URL"],  # type: ignore[arg-type]
        auth_issuer=TEST_ISSUER,
    )
    with TestClient(
        create_app(settings, token_keys=tokens.keys()), raise_server_exceptions=False
    ) as client:
        yield client
