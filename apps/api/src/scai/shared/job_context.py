"""Signed tenant context for background jobs and workflow payloads (architecture §4, NFR-ISO-04).

Whoever enqueues work (the API, after authorizing the request) seals a ``JobContext`` with an HMAC
key that only server-side processes hold. A worker opens the envelope before touching any data and
builds its tenant-scoped database session from the verified context, never from other payload
fields. A missing, expired, tampered or wrong-purpose envelope is rejected.
"""

import base64
import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

ActorType = Literal["user", "supplier_user", "system", "ai_agent", "integration"]
_ACTOR_TYPES = frozenset(("user", "supplier_user", "system", "ai_agent", "integration"))
_VERSION = "v1"
MIN_KEY_BYTES = 32
DEFAULT_TTL = timedelta(days=7)  # long enough for durable workflows that wait on people


class JobContextError(Exception):
    """The envelope cannot be trusted. Never retry the job with the same envelope."""


@dataclass(frozen=True)
class JobContext:
    tenant_id: uuid.UUID
    actor_type: ActorType
    actor_id: uuid.UUID | None
    correlation_id: str
    purpose: str  # e.g. "rfq.close_due"; a worker accepts only the purposes it handles
    on_behalf_of_user_id: uuid.UUID | None = None


@dataclass(frozen=True)
class JobContextKeys:
    """``current`` signs; ``previous`` is still accepted during key rotation."""

    current: bytes
    previous: bytes | None = None

    def __post_init__(self) -> None:
        for key in (self.current, self.previous):
            if key is not None and len(key) < MIN_KEY_BYTES:
                raise ValueError(f"job context keys must be at least {MIN_KEY_BYTES} bytes")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _mac(key: bytes, body: str) -> str:
    return _b64(hmac.new(key, f"{_VERSION}.{body}".encode(), hashlib.sha256).digest())


def seal(
    context: JobContext,
    keys: JobContextKeys,
    *,
    now: datetime | None = None,
    ttl: timedelta = DEFAULT_TTL,
) -> str:
    issued = now or datetime.now(UTC)
    claims = {
        "tid": str(context.tenant_id),
        "at": context.actor_type,
        "aid": str(context.actor_id) if context.actor_id else None,
        "obo": str(context.on_behalf_of_user_id) if context.on_behalf_of_user_id else None,
        "cid": context.correlation_id,
        "pur": context.purpose,
        "iat": int(issued.timestamp()),
        "exp": int((issued + ttl).timestamp()),
    }
    body = _b64(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode())
    return f"{_VERSION}.{body}.{_mac(keys.current, body)}"


def open_envelope(
    envelope: str,
    keys: JobContextKeys,
    *,
    expected_purpose: str,
    now: datetime | None = None,
) -> JobContext:
    try:
        version, body, signature = envelope.split(".")
    except (AttributeError, ValueError):
        raise JobContextError("malformed job context") from None
    if version != _VERSION:
        raise JobContextError("unsupported job context version")
    candidates = [k for k in (keys.current, keys.previous) if k is not None]
    if not any(hmac.compare_digest(_mac(k, body), signature) for k in candidates):
        raise JobContextError("job context signature is invalid")
    try:
        claims = json.loads(_unb64(body))
        if claims["at"] not in _ACTOR_TYPES:
            raise ValueError("unknown actor type")
        context = JobContext(
            tenant_id=uuid.UUID(claims["tid"]),
            actor_type=claims["at"],
            actor_id=uuid.UUID(claims["aid"]) if claims["aid"] else None,
            on_behalf_of_user_id=uuid.UUID(claims["obo"]) if claims["obo"] else None,
            correlation_id=str(claims["cid"]),
            purpose=str(claims["pur"]),
        )
        expires = datetime.fromtimestamp(int(claims["exp"]), UTC)
    except (KeyError, TypeError, ValueError):
        raise JobContextError("job context claims are invalid") from None
    if (now or datetime.now(UTC)) >= expires:
        raise JobContextError("job context has expired")
    if context.purpose != expected_purpose:
        raise JobContextError("job context was issued for a different purpose")
    return context
