"""Cross-cutting HTTP behaviour: correlation IDs and RFC 9457 problem responses (API standards)."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from scai.shared import correlation
from scai.shared.errors import ApiError, ErrorCode, FieldError, Problem, problem_type

logger = logging.getLogger(__name__)
PROBLEM_JSON = "application/problem+json"


class CorrelationIdMiddleware:
    """Accept or create a correlation id and echo it on every response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        raw = dict(scope.get("headers", [])).get(correlation.HEADER.lower().encode())
        cid = correlation.normalize(raw.decode("latin-1") if raw else None)
        correlation.set_current(cid)

        async def send_with_header(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (k, v)
                    for k, v in message.get("headers", [])
                    if k.lower() != correlation.HEADER.lower().encode()
                ]
                headers.append((correlation.HEADER.encode(), cid.encode()))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_header)


def _problem_response(problem: Problem) -> JSONResponse:
    return JSONResponse(
        status_code=problem.status,
        content=problem.model_dump(exclude_none=True, mode="json"),
        media_type=PROBLEM_JSON,
        headers={correlation.HEADER: problem.correlation_id},
    )


def _problem(
    status: int, code: ErrorCode, title: str, detail: str | None = None, **extra: object
) -> Problem:
    return Problem(
        type=problem_type(code),
        title=title,
        status=status,
        code=code,
        detail=detail,
        correlation_id=correlation.get_current(),
        **extra,
    )


_HTTP_STATUS_CODES: dict[int, tuple[ErrorCode, str]] = {
    401: (ErrorCode.UNAUTHENTICATED, "Unauthenticated"),
    403: (ErrorCode.FORBIDDEN, "Forbidden"),
    404: (ErrorCode.NOT_FOUND, "Not found"),
    405: (ErrorCode.NOT_FOUND, "Not found"),
    413: (ErrorCode.PAYLOAD_TOO_LARGE, "Payload too large"),
    415: (ErrorCode.UNSUPPORTED_MEDIA_TYPE, "Unsupported media type"),
    429: (ErrorCode.RATE_LIMITED, "Too many requests"),
}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _problem_response(
            _problem(
                exc.status,
                exc.code,
                exc.title,
                exc.detail,
                errors=exc.errors,
                retryable=exc.retryable,
            )
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = []
        for err in exc.errors():
            loc = [
                str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path", "header")
            ]
            code = (
                ErrorCode.UNKNOWN_FIELD
                if err.get("type") == "extra_forbidden"
                else ErrorCode.VALIDATION_ERROR
            )
            errors.append(
                FieldError(field=".".join(loc) or "request", code=code, message=err["msg"])
            )
        return _problem_response(
            _problem(400, ErrorCode.VALIDATION_ERROR, "Validation error", errors=errors)
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code, title = _HTTP_STATUS_CODES.get(exc.status_code, (ErrorCode.INTERNAL_ERROR, "Error"))
        # 405 is reported as 404 so unsupported methods do not reveal route existence.
        status = 404 if exc.status_code == 405 else exc.status_code
        return _problem_response(_problem(status, code, title))

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error", exc_info=exc)
        return _problem_response(
            _problem(500, ErrorCode.INTERNAL_ERROR, "Internal error", retryable=False)
        )
