"""
Domain exceptions.

Services raise these; they never build HTTP responses. The single exception
handler in ``exception_handler.py`` turns them into the standard error envelope
(API_DESIGN §3.3). Each subclass picks an HTTP status and a stable ``code`` that
the frontend can switch on.
"""

from __future__ import annotations

from typing import Any


class ApplicationError(Exception):
    status_code = 400
    code = "application_error"
    default_message = "The request could not be completed."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
        field_errors: dict[str, list[str]] | None = None,
    ) -> None:
        self.message = message or self.default_message
        if code:
            self.code = code
        self.details = details or {}
        self.field_errors = field_errors or {}
        super().__init__(self.message)


class ValidationFailed(ApplicationError):
    status_code = 400
    code = "validation_error"
    default_message = "Some fields are invalid."


class NotFound(ApplicationError):
    """Also used when an object exists but belongs to another organization."""

    status_code = 404
    code = "not_found"
    default_message = "Not found."


class PermissionDenied(ApplicationError):
    status_code = 403
    code = "permission_denied"
    default_message = "You do not have permission to perform this action."


class BusinessRuleViolation(ApplicationError):
    """409: the request is valid but conflicts with the current state."""

    status_code = 409
    code = "business_rule_violation"
    default_message = "This action conflicts with the current state."


class InvalidStateTransition(BusinessRuleViolation):
    code = "invalid_state_transition"
    default_message = "This action is not allowed in the document's current status."


class DuplicateRequest(BusinessRuleViolation):
    code = "duplicate_request"
    default_message = "This request was already processed."
