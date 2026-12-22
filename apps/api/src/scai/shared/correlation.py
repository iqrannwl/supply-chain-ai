"""Correlation IDs (API standards §7): accepted from X-Correlation-Id or generated per request."""

import re
import uuid
from contextvars import ContextVar

HEADER = "X-Correlation-Id"
_VALID = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_current: ContextVar[str | None] = ContextVar("correlation_id", default=None)


def new_correlation_id() -> str:
    return uuid.uuid4().hex


def normalize(candidate: str | None) -> str:
    """Return ``candidate`` if it is a safe correlation id, otherwise a fresh one."""
    if candidate and _VALID.fullmatch(candidate):
        return candidate
    return new_correlation_id()


def set_current(correlation_id: str) -> None:
    _current.set(correlation_id)


def get_current() -> str:
    value = _current.get()
    return value if value is not None else new_correlation_id()
