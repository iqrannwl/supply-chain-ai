"""Access-token validation (ADR-0009). The API is an OIDC resource server only: it verifies JWT
signatures against the provider's JWKS and checks issuer, audience, expiry, not-before and
issued-at. It never sees passwords and never trusts unverified claims.
"""

import asyncio
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import jwt

logger = logging.getLogger(__name__)

REQUIRED_CLAIMS = ("iss", "aud", "exp", "iat", "sub")


class TokenError(Exception):
    """The token is not acceptable. The message is safe to log; it never contains the token."""


@dataclass(frozen=True)
class VerifiedToken:
    issuer: str
    subject: str
    audience: str  # the audience this verifier accepted
    issued_at: int
    expires_at: int
    org_id: str | None
    amr: tuple[str, ...]


class KeySource(Protocol):
    async def signing_key(self, token: str) -> Any: ...


class JwksKeySource:
    """Fetches and caches the provider's signing keys; unknown key ids trigger one refresh."""

    def __init__(self, jwks_url: str, *, timeout_seconds: float = 3.0) -> None:
        self._client = jwt.PyJWKClient(
            jwks_url, cache_jwk_set=True, lifespan=300, timeout=int(timeout_seconds)
        )

    async def signing_key(self, token: str) -> Any:
        try:
            jwk = await asyncio.to_thread(self._client.get_signing_key_from_jwt, token)
        except jwt.PyJWKClientConnectionError as exc:
            logger.warning("JWKS fetch failed: %s", type(exc).__name__)
            raise TokenError("signing keys unavailable") from None
        except jwt.PyJWKClientError:
            raise TokenError("unknown signing key") from None
        return jwk.key


class StaticKeySource:
    """A fixed JWK set (tests, or providers that publish keys out of band)."""

    def __init__(self, jwks: dict[str, Any]) -> None:
        self._keys = {k.key_id: k.key for k in jwt.PyJWKSet.from_dict(jwks).keys}

    async def signing_key(self, token: str) -> Any:
        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except jwt.InvalidTokenError:
            raise TokenError("malformed token") from None
        if kid not in self._keys:
            raise TokenError("unknown signing key")
        return self._keys[kid]


class TokenVerifier:
    def __init__(
        self,
        *,
        issuer: str,
        audiences: Sequence[str],
        keys: KeySource,
        algorithms: Sequence[str] = ("RS256",),
        org_claim: str = "org_id",
        leeway_seconds: int = 30,
        max_age_seconds: int = 3600,
    ) -> None:
        if any(a.lower() == "none" or a.startswith("HS") for a in algorithms):
            raise ValueError("only asymmetric signing algorithms are accepted")
        self._issuer = issuer
        self._audiences = list(audiences)
        self._keys = keys
        self._algorithms = list(algorithms)
        self._org_claim = org_claim
        self._leeway = leeway_seconds
        self._max_age = max_age_seconds

    async def verify(self, token: str, *, audience: str) -> VerifiedToken:
        if audience not in self._audiences:
            raise ValueError(f"audience {audience!r} is not configured")
        key = await self._keys.signing_key(token)
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                key,
                algorithms=self._algorithms,
                audience=audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={"require": list(REQUIRED_CLAIMS), "verify_iat": True},
            )
        except jwt.ExpiredSignatureError:
            raise TokenError("token expired") from None
        except jwt.InvalidAudienceError:
            raise TokenError("token audience not accepted") from None
        except jwt.InvalidIssuerError:
            raise TokenError("token issuer not accepted") from None
        except jwt.InvalidTokenError as exc:
            raise TokenError(f"token invalid: {type(exc).__name__}") from None

        issued_at = int(claims["iat"])
        if issued_at < time.time() - self._max_age - self._leeway:
            raise TokenError("token too old")
        org = claims.get(self._org_claim)
        if isinstance(org, list):  # some providers emit a list of organizations
            org = org[0] if len(org) == 1 else None
        amr = claims.get("amr", [])
        return VerifiedToken(
            issuer=str(claims["iss"]),
            subject=str(claims["sub"]),
            audience=audience,
            issued_at=issued_at,
            expires_at=int(claims["exp"]),
            org_id=str(org) if isinstance(org, str) and org else None,
            amr=tuple(str(a) for a in amr) if isinstance(amr, list) else (),
        )
