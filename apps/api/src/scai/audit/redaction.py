"""Keep the audit log free of secrets and oversized payloads (PRD §11.1, §11.3).

``change_summary`` is meant for field names, ids and non-sensitive old/new values. This guard is a
safety net, not a licence: callers still choose what to pass. It

- replaces the value of any key that names a secret (password, token, secret, api key, cookie,
  credential, private key, authorization, ...) with ``"[redacted]"``;
- replaces string values that look like a JWT or a PEM private key;
- limits nesting depth, the number of keys and list items, and string length;
- falls back to a list of top-level field names when the result is still too large.
"""

import json
import re
from typing import Any

REDACTED = "[redacted]"
MAX_DEPTH = 4
MAX_KEYS = 50
MAX_ITEMS = 50
MAX_STRING = 256
MAX_BYTES = 4096

_SECRET_KEY = re.compile(
    r"pass(word|wd|phrase)|(^|[_-])pass($|[_-])|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|"
    r"authori[sz]ation|cookie|credential|session[_-]?id|signature|(^|[_-])(otp|pin)($|[_-])",
    re.IGNORECASE,
)
_JWT = re.compile(r"^eyJ[\w-]+\.[\w-]+\.[\w-]*$")
_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")


def _clean(value: Any, depth: int) -> Any:
    if isinstance(value, dict):
        if depth >= MAX_DEPTH:
            return "[nested]"
        out: dict[str, Any] = {}
        for i, (key, item) in enumerate(value.items()):
            if i >= MAX_KEYS:
                out["_truncated"] = True
                break
            name = str(key)[:64]
            out[name] = REDACTED if _SECRET_KEY.search(name) else _clean(item, depth + 1)
        return out
    if isinstance(value, list | tuple | set | frozenset):
        items = list(value)
        cleaned = [_clean(item, depth + 1) for item in items[:MAX_ITEMS]]
        if len(items) > MAX_ITEMS:
            cleaned.append("[truncated]")
        return cleaned
    if isinstance(value, str):
        if _JWT.match(value) or _PEM.search(value):
            return REDACTED
        return value if len(value) <= MAX_STRING else value[:MAX_STRING] + "…"
    if value is None or isinstance(value, bool | int | float):
        return value
    return str(value)[:MAX_STRING]  # uuids, decimals, dates


def safe_summary(summary: dict[str, Any] | None) -> dict[str, Any] | None:
    if not summary:
        return None
    cleaned: dict[str, Any] = _clean(summary, 0)
    if len(json.dumps(cleaned, default=str).encode()) <= MAX_BYTES:
        return cleaned
    return {"_truncated": True, "fields": sorted(cleaned)[:MAX_KEYS]}
