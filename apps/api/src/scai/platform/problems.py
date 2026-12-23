"""Problem responses shared by business services: field errors, conflicts and duplicates."""

from sqlalchemy.exc import IntegrityError

from scai.shared.errors import ApiError, ErrorCode, FieldError

_TITLES = {
    ErrorCode.UOM_FACTOR_LOCKED: "Unit factor locked",
    ErrorCode.INVALID_STATE_TRANSITION: "Invalid state transition",
    ErrorCode.POSSIBLE_DUPLICATE: "Possible duplicate",
}


def field_error(field: str, message: str, code: ErrorCode = ErrorCode.VALIDATION_ERROR) -> ApiError:
    return field_errors({field: message}, code)


def field_errors(errors: dict[str, str], code: ErrorCode = ErrorCode.VALIDATION_ERROR) -> ApiError:
    """400 VALIDATION_ERROR; ``code`` is the per-field code (for example PRODUCT_INACTIVE)."""
    return ApiError(
        400,
        ErrorCode.VALIDATION_ERROR,
        "Validation error",
        errors=[FieldError(field=f, code=code, message=m) for f, m in errors.items()],
    )


def conflict(detail: str, code: ErrorCode = ErrorCode.INVALID_STATE_TRANSITION) -> ApiError:
    return ApiError(409, code, _TITLES.get(code, "Conflict"), detail)


def duplicate(error: IntegrityError, index: str, field: str, code: ErrorCode) -> ApiError | None:
    """Translate a unique-index violation into a 409 with a field error, or None."""
    if index not in str(error.orig):
        return None
    return ApiError(
        409,
        code,
        "Duplicate",
        errors=[FieldError(field=field, code=code, message="this value is already used")],
    )
