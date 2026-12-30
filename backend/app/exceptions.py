"""Domain errors raised by the services, independent of HTTP.

app/core/error_handlers.py turns them into HTTP responses, so routers do not need to catch them.
"""

from typing import Any


class AppError(Exception):
    """Base class. ``detail`` is the message for the client: a text, or a dict with more data."""

    def __init__(self, detail: Any) -> None:
        super().__init__(detail)
        self.detail = detail


class InvalidRequestError(AppError):
    """The data received is invalid."""


class PermissionDeniedError(AppError):
    """The user's role does not allow this action on this resource."""


class NotFoundError(AppError):
    """The resource does not exist."""


class ConflictError(AppError):
    """The action conflicts with the current state of the resource."""


class NotSupportedError(AppError):
    """The feature is not implemented."""


class NotConfiguredError(AppError):
    """A setting required on the server is missing."""


class ExternalServiceError(AppError):
    """An external service failed. ``upstream_status`` is its HTTP status, when it must be passed on."""

    def __init__(self, detail: Any, upstream_status: int | None = None) -> None:
        super().__init__(detail)
        self.upstream_status = upstream_status
