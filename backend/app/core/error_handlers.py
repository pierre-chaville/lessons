"""Translation of the domain errors (app/exceptions.py) into HTTP responses."""

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.exceptions import (
    AppError,
    ConflictError,
    ExternalServiceError,
    InvalidRequestError,
    NotConfiguredError,
    NotFoundError,
    NotSupportedError,
    PermissionDeniedError,
)

STATUS_CODES: dict[type[AppError], int] = {
    InvalidRequestError: status.HTTP_400_BAD_REQUEST,
    PermissionDeniedError: status.HTTP_403_FORBIDDEN,
    NotFoundError: status.HTTP_404_NOT_FOUND,
    ConflictError: status.HTTP_409_CONFLICT,
    NotConfiguredError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    NotSupportedError: status.HTTP_501_NOT_IMPLEMENTED,
    ExternalServiceError: status.HTTP_502_BAD_GATEWAY,
}


def status_code_for(error: AppError) -> int:
    """HTTP status of a domain error (500 for a type without a status of its own)."""
    if isinstance(error, ExternalServiceError) and error.upstream_status:
        return error.upstream_status
    for error_type in type(error).__mro__:
        if error_type in STATUS_CODES:
            return STATUS_CODES[error_type]
    return status.HTTP_500_INTERNAL_SERVER_ERROR


async def _handle_app_error(_request: Request, error: AppError) -> JSONResponse:
    return JSONResponse(status_code=status_code_for(error), content={"detail": jsonable_encoder(error.detail)})


def register_error_handlers(app: FastAPI) -> None:
    """Every FastAPI app that includes the routers needs this, tests included."""
    app.add_exception_handler(AppError, _handle_app_error)
