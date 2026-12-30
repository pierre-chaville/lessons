"""FastAPI application — app setup, middleware, and router registration."""

import os
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict

from fastapi import FastAPI, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.security import HTTPBearer

from app.core.auth import require_auth
from app.core.database import check_schema_version
from app.core.error_handlers import register_error_handlers
from app.routers import courses, themes, lessons, upload, tasks, config, search, users, sefaria_cache, webhooks, audit, booklets, syntheses, model_presets, glossary, me, speakers

bearer_scheme = HTTPBearer()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Check the version of the database schema before serving requests."""
    await run_in_threadpool(check_schema_version)
    yield


app = FastAPI(
    title="Lessons Manager API",
    version="1.0.0",
    lifespan=lifespan,
    dependencies=[Depends(require_auth)],
    openapi_tags=[
        {
            "name": "Authentication",
            "description": "Bearer token authentication using Clerk JWTs.",
        }
    ],
)


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    openapi_schema = get_openapi(
        title=app.title,
        version=app.version,
        routes=app.routes,
        description=app.description,
    )
    openapi_schema.setdefault("components", {}).setdefault("securitySchemes", {})
    openapi_schema["components"]["securitySchemes"]["bearerAuth"] = {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
    }
    openapi_schema["components"]["securitySchemes"]["importApiKey"] = {
        "type": "apiKey",
        "in": "header",
        "name": "X-Import-API-Key",
    }
    openapi_schema["security"] = [{"bearerAuth": []}]
    legacy_import = (
        openapi_schema.get("paths", {})
        .get("/lessons/import/legacy", {})
        .get("post")
    )
    if legacy_import:
        legacy_import["security"] = [{"importApiKey": []}]
        legacy_import["parameters"] = [
            parameter
            for parameter in legacy_import.get("parameters", [])
            if not (
                parameter.get("in") == "header"
                and str(parameter.get("name", "")).lower() == "authorization"
            )
        ]
    app.openapi_schema = openapi_schema
    return app.openapi_schema


app.openapi = custom_openapi
register_error_handlers(app)

# ── CORS ──────────────────────────────────────────────────────────────────────

allowed_origins = [
    origin.strip()
    for origin in (os.getenv("ALLOWED_ORIGINS") or "").split(",")
    if origin.strip()
]
if not allowed_origins:
    allowed_origins = ["http://localhost:5173"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ───────────────────────────────────────────────────────────────────

app.include_router(courses.router)
app.include_router(themes.router)
app.include_router(lessons.router)
app.include_router(upload.router)
app.include_router(tasks.router)
app.include_router(config.router)
app.include_router(search.router)
app.include_router(users.router)
app.include_router(sefaria_cache.router)
app.include_router(webhooks.router)
app.include_router(audit.router)
app.include_router(booklets.router)
app.include_router(syntheses.router)
app.include_router(syntheses.published_router)
app.include_router(model_presets.router)
app.include_router(glossary.router)
app.include_router(me.router)
app.include_router(speakers.router)


# ── Health check ──────────────────────────────────────────────────────────────

@app.get("/")
def read_root():
    """Health check endpoint."""
    return {"status": "ok", "message": "Lessons Manager API"}


# ── Auth ──────────────────────────────────────────────────────────────────────

@app.get("/auth/me", tags=["Authentication"])
def auth_me(claims: Dict[str, Any] = Depends(require_auth)):
    """Return the current authenticated user's token claims."""
    return {"claims": claims}
