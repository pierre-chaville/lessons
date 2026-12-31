---
paths:
  - "backend/**/*"
---

# Backend Rules

What to follow when changing `backend/`. How the backend works (structure, tasks, storage, environment variables) is described in `docs/BACKEND.md`; the worker in `docs/WORKER_README.md`; the reasons for the structure in `docs/STRUCTURE.md`. Update these documents when what they describe changes.

## Where code goes

- `routers/`: HTTP only (permissions, parsing, responses). `services/`: business logic. `crud/`: database access. `tasks/`: the worker. `core/`: infrastructure. `utils/`: helpers without dependencies on the rest of the app.
- `services` never imports `routers` or `tasks`. `utils` imports nothing from `app` except `app.exceptions`.
- Imports are absolute, from the package: `from app.models import Lesson`. Never change `sys.path` inside `app/`.
- Put a new service in its group (`shared/`, `transcription/`, `editing/`, `sources/`, `glossary/`, `synthesis/`), or directly in `services/` if none fits.
- Call `crud` as `crud.get_lesson(...)`, and export each new function in `crud/__init__.py`.
- `bench/` imports the services: after changing one, search `bench/` for its callers and run `bench/tests` too.

## Permissions

`AGENTS.md` › Access Control is the reference. Read it before adding or changing an endpoint.

- Every endpoint declares its roles: `Depends(require_roles(LESSON_UPDATE_ROLES))`. Without it, the app only checks that the user is signed in: leave it out only for a read that every role may do.
- Role names and role lists are defined only in `app/core/permissions.py`. Never write `"admin"` or a literal list in an endpoint, a service or a schema.
- Editors act only on the lessons they are assigned to. The role is not enough: load the lesson and check the assignment, as `_require_lesson_access` (`routers/lessons.py`) and `_ensure_assigned_editor` (`routers/tasks.py`) do. Filter lists in the query, not in Python.

## Endpoints

- Write endpoints with `def`, not `async def`: the database session, `boto3` and most HTTP calls are synchronous, and FastAPI runs `def` endpoints in a thread pool. In an `async def` function, a blocking call stops every other request.
- Declare a `response_model`, and use Pydantic models from `schemas/` for the request and the response.
- Lessons, courses and themes appear in URLs as hashids: use `encode_id` / `decode_id` (`app/utils/hashid.py`), never the numeric id. Changing `HASHIDS_SALT` breaks every existing link.
- Declare fixed paths before variable ones (`/tasks/prompts` before `/tasks/{task_id}`).

## Errors and logs

- Services raise the errors of `app/exceptions.py` (`NotFoundError`, `ConflictError`…), never `HTTPException`. `core/error_handlers.py` turns them into responses: routers do not catch them. A new error type needs its status in `STATUS_CODES`.
- Never swallow an exception silently: log it or raise it again.
- Use `logging.getLogger(__name__)`. Never log secrets, tokens or lesson content.

## Database

- Sessions are synchronous (`Session`). Endpoints get theirs from `Depends(get_session)` and pass it to the services.
- Never assign the title, corrected transcript, edited transcript, brief or summary of an existing lesson directly: `update_content()` (`services/shared/versioning.py`) also writes the version history. The processing configuration has its own history, in `services/preference_versioning.py`.
- Record important changes with `log_event()` (`services/shared/audit.py`). It does not commit: the caller does.
- Deleted lessons stay in the table. Read lessons through `crud`, which excludes them, or filter them out in your query.
- Dates are stored without a timezone (timestamps in UTC). Get the current time with `utc_now()` (`app/utils/dates.py`). Declare them as `NaiveDatetime` (Pydantic) in `models/`: with `datetime`, SQLModel expects timezone-aware values and columns.
- Do not add `from __future__ import annotations` to a module of `models/`: it can break SQLModel relationships.

### Migrations

- Every schema change needs an Alembic migration, reviewed by hand: `alembic revision --autogenerate --rev-id YYYYMMDD_NN -m "..."`, from `backend/`. CI runs `alembic check`. The API and the worker never change the schema.
- Declare every index and constraint in the models, otherwise autogenerate proposes to delete them. Exception: `lesson_chunk` has no model (see `alembic/env.py`).
- Do not import models in a migration: it must not change when they do.
- Migrations run while the former version still serves requests: add columns as nullable or with a `server_default`, and delete a column only once no deployed code uses it.
- **The `.env` files win over the variables of the terminal**, `DATABASE_URL` included. Before running anything that writes to the database (Alembic, scripts, worker), check which database it uses. Never run it on production without the user's agreement.

## Tasks

- Long work (transcription, LLM calls on a lesson) runs in the worker: the endpoint creates a `pending` task and returns.
- A new task type needs its `process_*_task` and its entries in the mappings of `tasks/handlers.py`, and must be added to the endpoints that accept it.
- Failures go into the `error` field of the task. Task results hold metadata (tokens, cost, model), not lesson texts.

## LLM calls and configuration

- Call LLMs only through LangChain and `services/shared/llm_utils.py`: `get_prompt_llm` picks the model of a prompt, `invoke_structured_with_retry` returns a Pydantic object and retries. This is also what records tokens and cost.
- Prompts, models and limits are configuration stored in the database, edited in Preferences. Read them with `load_config()`; the defaults are in `app/config/defaults.py`. Never hardcode a model in a service.
- Changing the default configuration does not change what is already saved: handle former formats in `app/config/normalize.py`.
- Dependencies are declared in `requirements.in`; `requirements.txt` is generated (command in `README.md`). Keep the three LangChain packages in step.
- Environment variables: `os.getenv`, never `load_config()`. Importing `app` loads the `.env` files; do not load them elsewhere. Use `BACKEND_DIR` instead of paths relative to `__file__`.

## Style

- Python 3.14: `X | None`, `list[str]`. Type every parameter and return value.
- Code, comments and docstrings in English. Prompts and lesson content may be in French or Hebrew.

## Tests

- From the repository root, as in CI: `python -m pytest backend/tests bench/tests --ignore=backend/tests/integration`. `tests/integration/` calls paid APIs: never run it without the user's agreement.
- Tests use in-memory SQLite and make no real external call. What is specific to PostgreSQL (migrations, vectors) is not covered by them.
- A test that builds its own `FastAPI()` app must call `register_error_handlers(app)`.
- For a new endpoint, also test the roles that must be refused, and an editor who is not assigned to the lesson.
