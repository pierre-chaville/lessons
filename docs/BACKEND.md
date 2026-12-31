# Backend

How the backend works. The rules to follow when changing it are in `.claude/rules/backend.md`, the permissions in `AGENTS.md`, and the reasons for this structure in [STRUCTURE.md](STRUCTURE.md). Setup, migrations and deployment are in the [README](../README.md).

## Overview

The backend is made of two processes that share the same code and the same PostgreSQL database:

- the **API** (`uvicorn app.main:app`) serves the frontend;
- the **worker** (`python run_worker.py`) runs the long tasks: transcription, correction, edition, summary, sources, ideas and synthesis.

| Need | Used |
|---|---|
| API | FastAPI, with synchronous endpoints |
| Database | PostgreSQL with pgvector, SQLModel, Alembic migrations |
| Authentication | Clerk (JWT) |
| Files | Cloudflare R2, through `boto3` |
| Transcription | Deepgram, or a multimodal model |
| LLM calls | OpenAI, Anthropic and OpenRouter, through LangChain |
| Sources | Sefaria API, with a cache in the database |
| Hosting | Render |

## Structure

```
backend/
├── run_dev.py               # API with reload (local)
├── run_worker.py            # Worker process entrypoint
├── alembic/                 # Alembic migrations (env.py, versions/)
├── scripts/                 # Maintenance scripts on lesson content, see scripts/README.md
├── tests/                   # tests/integration/ calls the real APIs and is not run by CI
└── app/
    ├── main.py              # FastAPI app, middleware, router registration
    ├── exceptions.py        # Domain errors raised by services
    ├── config/              # Processing configuration stored in the database
    │   ├── defaults.py      # Default prompts, models and limits
    │   ├── normalize.py     # Migration of former formats, normalization
    │   └── store.py         # load_config() and saving
    ├── core/
    │   ├── settings.py      # BACKEND_DIR and .env loading
    │   ├── database.py      # Engine, get_session dependency, schema version check
    │   ├── auth.py          # Clerk JWT verification, role checks
    │   ├── permissions.py   # Role names and role lists
    │   ├── error_handlers.py # Domain errors to HTTP responses
    │   └── storage.py       # Files on R2
    ├── crud/                # Database access, one module per entity
    ├── models/              # SQLModel tables
    ├── schemas/             # Pydantic request and response models
    ├── routers/             # Endpoints, one module per domain
    ├── services/            # Business logic, used by routers and tasks
    │   ├── shared/          # LLM calls, content versions, audit log, edited text
    │   ├── transcription/   # Transcription, speakers
    │   ├── editing/         # Correction, edited version, summary and brief
    │   ├── sources/         # Extraction and verification of the Sefaria sources
    │   ├── glossary/        # Glossary, display of the Hebrew terms
    │   ├── synthesis/       # Multi-document synthesis of a booklet
    │   └── *.py             # Lessons, booklets, exports, search, Clerk users…
    ├── tasks/
    │   ├── worker.py        # Polling loops, start and stop
    │   ├── handlers.py      # Dispatch by task type, one process_*_task per type
    │   └── costs.py         # Estimated cost of the LLM calls
    └── utils/               # Helpers: dates, hashid, hebrew_text, fuzzy_search, memory_usage
```

## Authentication

The whole app depends on `require_auth`, which verifies the Clerk token and refuses users without a known role. Only RS256 tokens signed by a key of `CLERK_JWKS_URL` are accepted, with a clock difference of up to 5 seconds. Each endpoint then adds `require_roles(...)`. Two cases have their own check instead of a Clerk token: the Clerk webhooks (signature) and `POST /lessons/import/legacy` (API key).

## Processing configuration

Prompts, models and limits are edited in Preferences and stored in the database, with a history. `load_config()` returns the saved configuration, completed with the defaults and converted from former formats. It has nothing to do with environment variables.

## Lesson content

The title, corrected transcript, edited transcript, brief and summary are versioned. `update_content()` writes a `content_version` row, or completes the current one when the same person makes several edits in a short time, and copies the text to the lesson, where it is read. Important actions are also recorded in the audit log.

## Files

Audio files, documents and exports are stored on R2. The frontend downloads them with temporary links created by `core/storage.py`.

## Search

The texts of the lessons are split into chunks with embeddings, in the `lesson_chunk` table (pgvector). The worker refreshes the outdated ones every 15 minutes.

## Environment variables

They are read from the environment, then from the `.env` files, which win.

| Variable | Use |
|---|---|
| `DATABASE_URL` | PostgreSQL connection |
| `CLERK_JWKS_URL`, `CLERK_SECRET_KEY`, `CLERK_WEBHOOK_SIGNING_SECRET` | Authentication, users, webhooks |
| `HASHIDS_SALT` | Public identifiers in URLs. Changing it breaks every existing link |
| `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_ENDPOINT_URL`, `S3_BUCKET_NAME`, `S3_REGION` | Files on R2 |
| `DEEPGRAM_API_KEY` | Transcription |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY` | LLM calls and embeddings |
| `CLOUDCONVERT_API_KEY` | Conversion of exports |
| `ALLOWED_ORIGINS` | Frontend addresses accepted by the API, separated by commas |
| `IMPORT_API_KEY` | Import of legacy lessons |
| `FFMPEG_BINARY` | Path of `ffmpeg`, optional |
| `WORKER_SHUTDOWN_GRACE_SECONDS` | Time left to the current tasks when the worker stops, 20 by default |
