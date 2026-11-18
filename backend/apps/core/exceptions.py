from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.views import exception_handler


class DomainError(APIException):
    """A business rule refused the request (409). Carries a stable code."""

    status_code = status.HTTP_409_CONFLICT
    default_code = "conflict"

    def __init__(self, code: str, message: str, fields: dict | None = None, status_code: int | None = None):
        super().__init__(detail=message, code=code)
        self.code = code
        self.message = message
        self.fields = fields or {}
        if status_code:
            self.status_code = status_code


def api_exception_handler(exc, context):
    """One error shape for every failure: {"error": {"code", "message", "fields"}}."""
    response = exception_handler(exc, context)
    if response is None:
        return None
    if isinstance(exc, DomainError):
        body = {"code": exc.code, "message": exc.message, "fields": exc.fields}
    elif isinstance(exc, ValidationError):
        body = {"code": "validation_error", "message": "Some inputs are not valid", "fields": response.data}
    else:
        detail = response.data.get("detail", "") if isinstance(response.data, dict) else ""
        # Django's Http404 / PermissionDenied are not APIExceptions and carry no code of their own.
        code = (
            getattr(getattr(exc, "detail", None), "code", None)
            or getattr(exc, "default_code", None)
            or {404: "not_found", 403: "permission_denied"}.get(response.status_code, "error")
        )
        body = {"code": str(code), "message": str(detail), "fields": {}}
    response.data = {"error": body}
    return response
