"""Ошибки предметной области Pulseboard, отображаемые в HTTP-статусы."""
from __future__ import annotations


class PulseError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, message, code=None, status=None, field=None, details=None):
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status is not None:
            self.status = status
        self.field = field
        self.details = details

    def to_dict(self):
        payload = {"code": self.code, "message": self.message}
        if self.field:
            payload["field"] = self.field
        if self.details is not None:
            payload["details"] = self.details
        return {"error": payload}


class ValidationError(PulseError):
    status = 422
    code = "validation_error"


class NotFoundError(PulseError):
    status = 404
    code = "not_found"


class ConflictError(PulseError):
    status = 409
    code = "conflict"


class MethodNotAllowedError(PulseError):
    status = 405
    code = "method_not_allowed"

    def __init__(self, method, allowed=()):
        super().__init__(
            "Метод {method} не поддерживается для этого адреса".format(method=method),
            details={"allowed": sorted(allowed)},
        )
        self.allowed = sorted(allowed)


class BadRequestError(PulseError):
    status = 400
    code = "bad_request"
