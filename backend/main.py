"""Temporary shim: keeps `uvicorn main:app` working until every deployment uses `uvicorn app.main:app`."""

from app.main import app

__all__ = ["app"]
