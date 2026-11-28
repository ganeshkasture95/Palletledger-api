"""
One error shape for the whole API:

    {"code": "SOME_CODE", "detail": "Human readable message.", "fields": {"field": ["message"]}}

`fields` is only filled for validation errors. The UI shows `detail` and maps `fields`
onto form inputs, so it needs exactly one way to read errors.
"""

from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.views import exception_handler

STATUS_CODES = {
    status.HTTP_400_BAD_REQUEST: "BAD_REQUEST",
    status.HTTP_401_UNAUTHORIZED: "NOT_AUTHENTICATED",
    status.HTTP_403_FORBIDDEN: "PERMISSION_DENIED",
    status.HTTP_404_NOT_FOUND: "NOT_FOUND",
    status.HTTP_405_METHOD_NOT_ALLOWED: "METHOD_NOT_ALLOWED",
    status.HTTP_406_NOT_ACCEPTABLE: "NOT_ACCEPTABLE",
    status.HTTP_409_CONFLICT: "CONFLICT",
    status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: "UNSUPPORTED_MEDIA_TYPE",
    status.HTTP_429_TOO_MANY_REQUESTS: "THROTTLED",
}


class DomainError(APIException):
    """A business-rule failure with a stable machine-readable code (raised by services)."""

    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, code: str, detail: str, status_code: int = 400, fields: dict | None = None):
        self.status_code = status_code
        self.error_code = code
        self.fields = fields or {}
        super().__init__(detail=detail, code=code)


def _messages(value) -> list[str]:
    """Flatten DRF's nested error structures into a list of plain strings."""
    if isinstance(value, (list, tuple)):
        return [m for item in value for m in _messages(item)]
    if isinstance(value, dict):
        return [m for item in value.values() for m in _messages(item)]
    return [str(value)]


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:  # not an API error (a real bug) -> Django's 500 handling
        return None

    if isinstance(exc, DomainError):
        body = {"code": exc.error_code, "detail": str(exc.detail), "fields": exc.fields}
    elif isinstance(exc, ValidationError):
        data = exc.detail
        if isinstance(data, dict):
            non_field = _messages(data.get("non_field_errors", []))
            fields = {key: _messages(val) for key, val in data.items() if key != "non_field_errors"}
            detail = non_field[0] if non_field else "Please correct the highlighted fields."
        else:
            fields = {}
            msgs = _messages(data)
            detail = msgs[0] if msgs else "Invalid request."
        body = {"code": "VALIDATION_ERROR", "detail": detail, "fields": fields}
    else:
        raw = response.data.get("detail", "") if isinstance(response.data, dict) else response.data
        body = {
            "code": STATUS_CODES.get(response.status_code, "ERROR"),
            "detail": str(raw) or "Request failed.",
            "fields": {},
        }

    response.data = body
    return response
