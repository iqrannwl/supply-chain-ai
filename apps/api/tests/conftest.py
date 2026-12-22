import time
import uuid
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from scai.config import ApiSettings
from scai.main import create_app
from scai.platform.security.tokens import StaticKeySource

TEST_ISSUER = "https://id.test.example/realms/scai"


class TokenFactory:
    """Mints RS256 access tokens with a key pair created for the test session."""

    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "test-key"
        self.issuer = TEST_ISSUER
        public = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        self.jwks: dict[str, Any] = {
            "keys": [{**public, "kid": self.kid, "use": "sig", "alg": "RS256"}]
        }

    def keys(self) -> StaticKeySource:
        return StaticKeySource(self.jwks)

    def mint(
        self,
        subject: str,
        org_id: str | None,
        *,
        audience: str = "scai-api",
        issuer: str = TEST_ISSUER,
        issued_at: float | None = None,
        lifetime: int = 300,
        key: Any = None,
        kid: str | None = None,
        **extra: Any,
    ) -> str:
        now = int(issued_at if issued_at is not None else time.time())
        claims: dict[str, Any] = {
            "iss": issuer,
            "sub": subject,
            "aud": audience,
            "iat": now,
            "exp": now + lifetime,
            "jti": uuid.uuid4().hex,
            **extra,
        }
        if org_id is not None:
            claims["org_id"] = org_id
        return jwt.encode(
            claims, key or self.key, algorithm="RS256", headers={"kid": kid or self.kid}
        )


@pytest.fixture(scope="session")
def tokens() -> TokenFactory:
    return TokenFactory()


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(ApiSettings(log_format="text")), raise_server_exceptions=False)
