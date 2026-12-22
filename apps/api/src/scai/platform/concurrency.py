"""Optimistic concurrency (API standards §6.2): ETag ``"v{version}"`` out, ``If-Match`` in."""

import re

from fastapi import Response

from scai.shared.errors import ApiError, ErrorCode

_IF_MATCH = re.compile(r'^(?:W/)?"v(\d{1,9})"$')


def etag(version: int) -> str:
    return f'"v{version}"'


def set_etag(response: Response, version: int) -> None:
    response.headers["ETag"] = etag(version)


def required_version(if_match: str | None) -> int:
    if not if_match:
        raise ApiError(
            428,
            ErrorCode.IF_MATCH_REQUIRED,
            "If-Match required",
            'send If-Match: "v<version>" from the last read',
        )
    match = _IF_MATCH.fullmatch(if_match.strip())
    if match is None:
        raise ApiError(
            400, ErrorCode.VALIDATION_ERROR, "Validation error", 'If-Match must look like "v3"'
        )
    return int(match.group(1))


def version_conflict(current: int) -> ApiError:
    return ApiError(
        412,
        ErrorCode.VERSION_CONFLICT,
        "Version conflict",
        f"the resource changed; current version is {current}",
    )
