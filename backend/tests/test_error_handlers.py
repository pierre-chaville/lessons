"""Domain errors raised by the services become HTTP responses."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import exceptions
from app.core.error_handlers import register_error_handlers
from app.main import app as main_app
from app.services import clerk_users


def _get(error: Exception):
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/fail")
    def fail():
        raise error

    return TestClient(app).get("/fail")


@pytest.mark.parametrize(
    ("error_type", "status_code"),
    [
        (exceptions.InvalidRequestError, 400),
        (exceptions.PermissionDeniedError, 403),
        (exceptions.NotFoundError, 404),
        (exceptions.ConflictError, 409),
        (exceptions.NotConfiguredError, 500),
        (exceptions.NotSupportedError, 501),
        (exceptions.ExternalServiceError, 502),
        (exceptions.AppError, 500),
    ],
)
def test_each_error_has_its_status(error_type, status_code):
    response = _get(error_type("Some message"))

    assert response.status_code == status_code
    assert response.json() == {"detail": "Some message"}


def test_detail_can_be_a_dict():
    detail = {"message": "Invalid CSV", "errors": [{"line": 2}]}

    assert _get(exceptions.InvalidRequestError(detail)).json() == {"detail": detail}


def test_external_error_can_pass_on_the_upstream_status():
    response = _get(exceptions.ExternalServiceError("Too many requests", upstream_status=429))

    assert response.status_code == 429


def test_message_is_readable_in_logs_and_task_errors():
    assert str(exceptions.NotFoundError("Lesson not found")) == "Lesson not found"


def test_the_application_registers_the_handlers():
    assert exceptions.AppError in main_app.exception_handlers


def test_clerk_error_keeps_its_status(monkeypatch):
    class Response:
        status_code = 429
        text = "Too many requests"

    class Client:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def get(self, *_args, **_kwargs):
            return Response()

    monkeypatch.setenv("CLERK_SECRET_KEY", "test")
    monkeypatch.setattr(clerk_users.httpx, "Client", Client)
    clerk_users.invalidate_users_cache()

    with pytest.raises(exceptions.ExternalServiceError) as exc_info:
        clerk_users.get_cached_users()

    assert (exc_info.value.upstream_status, exc_info.value.detail) == (429, "Too many requests")
