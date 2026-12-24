"""Stable error code registry and RFC 9457 problem model (API standards §5).

Keep ``ErrorCode`` in sync with ``docs/05-api/openapi/common.yaml`` (checked by a test).
Adding a code is non-breaking; changing a code's meaning is breaking.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class ErrorCode(StrEnum):
    VALIDATION_ERROR = "VALIDATION_ERROR"
    UNKNOWN_FIELD = "UNKNOWN_FIELD"
    UNKNOWN_PARAMETER = "UNKNOWN_PARAMETER"
    INVALID_CURSOR = "INVALID_CURSOR"
    UNAUTHENTICATED = "UNAUTHENTICATED"
    FORBIDDEN = "FORBIDDEN"
    SELF_APPROVAL_FORBIDDEN = "SELF_APPROVAL_FORBIDDEN"
    SELF_GRANT_FORBIDDEN = "SELF_GRANT_FORBIDDEN"
    NOT_ELIGIBLE_APPROVER = "NOT_ELIGIBLE_APPROVER"
    NOT_FOUND = "NOT_FOUND"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    VERSION_CONFLICT = "VERSION_CONFLICT"
    DUPLICATE_CODE = "DUPLICATE_CODE"
    DUPLICATE_SKU = "DUPLICATE_SKU"
    POSSIBLE_DUPLICATE = "POSSIBLE_DUPLICATE"
    INSUFFICIENT_STOCK = "INSUFFICIENT_STOCK"
    NEGATIVE_STOCK_NOT_ALLOWED = "NEGATIVE_STOCK_NOT_ALLOWED"
    IDEMPOTENCY_IN_PROGRESS = "IDEMPOTENCY_IN_PROGRESS"
    IDEMPOTENCY_KEY_REUSED = "IDEMPOTENCY_KEY_REUSED"
    IDEMPOTENCY_KEY_REQUIRED = "IDEMPOTENCY_KEY_REQUIRED"
    IF_MATCH_REQUIRED = "IF_MATCH_REQUIRED"
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
    UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE"
    PRODUCT_INACTIVE = "PRODUCT_INACTIVE"
    UOM_NOT_ALLOWED = "UOM_NOT_ALLOWED"
    UOM_FACTOR_LOCKED = "UOM_FACTOR_LOCKED"
    NEED_BY_IN_PAST = "NEED_BY_IN_PAST"
    SUPPLIER_NOT_APPROVED = "SUPPLIER_NOT_APPROVED"
    SUPPLIER_CATEGORY_NOT_APPROVED = "SUPPLIER_CATEGORY_NOT_APPROVED"
    OVER_RECEIPT = "OVER_RECEIPT"
    SELECTION_REASON_REQUIRED = "SELECTION_REASON_REQUIRED"
    NO_FX_RATE = "NO_FX_RATE"
    NO_ELIGIBLE_APPROVER = "NO_ELIGIBLE_APPROVER"
    APPROVAL_INVALIDATED = "APPROVAL_INVALIDATED"
    RFQ_CLOSED = "RFQ_CLOSED"
    RESEND_LIMIT_REACHED = "RESEND_LIMIT_REACHED"
    LOCATION_HAS_STOCK = "LOCATION_HAS_STOCK"
    LOCATION_REFERENCED = "LOCATION_REFERENCED"
    WAREHOUSE_HAS_STOCK = "WAREHOUSE_HAS_STOCK"
    TOOL_NOT_REGISTERED = "TOOL_NOT_REGISTERED"
    TOOL_BUDGET_EXCEEDED = "TOOL_BUDGET_EXCEEDED"
    AI_NOT_ENABLED = "AI_NOT_ENABLED"
    AI_BUDGET_EXCEEDED = "AI_BUDGET_EXCEEDED"
    WEBHOOK_SIGNATURE_INVALID = "WEBHOOK_SIGNATURE_INVALID"
    WEBHOOK_TIMESTAMP_OUT_OF_RANGE = "WEBHOOK_TIMESTAMP_OUT_OF_RANGE"
    RATE_LIMITED = "RATE_LIMITED"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    DEPENDENCY_UNAVAILABLE = "DEPENDENCY_UNAVAILABLE"
    TIMEOUT = "TIMEOUT"


class FieldError(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    field: str
    code: ErrorCode
    message: str


class Problem(BaseModel):
    """RFC 9457 problem details with SupplyChain AI extensions."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: str
    title: str
    status: int
    code: ErrorCode
    detail: str | None = None
    errors: list[FieldError] | None = None
    correlation_id: str
    retryable: bool = False


class ApiError(Exception):
    """Raise from routers/services to return a problem response with a stable code."""

    def __init__(
        self,
        status: int,
        code: ErrorCode,
        title: str,
        detail: str | None = None,
        errors: list[FieldError] | None = None,
        *,
        retryable: bool = False,
    ) -> None:
        super().__init__(title)
        self.status = status
        self.code = code
        self.title = title
        self.detail = detail
        self.errors = errors
        self.retryable = retryable


def problem_type(code: ErrorCode) -> str:
    return "https://docs.supplychain.ai/errors/" + code.value.lower().replace("_", "-")
