# Backend structure: target and migration plan

Status: approved. All phases are implemented. Written on 2026-12-28 against commit `70cefa1`, updated on 2026-12-30. This file keeps the decisions and the history of the move; the current state is described in [BACKEND.md](BACKEND.md).

## 1. Decision

Move the application code into a `backend/app/` package, with `core/`, `crud/`, `tasks/` and `utils/`, as in the [initial proposal](#6-initial-proposal). The layout matches the usual FastAPI one (an `app` package with routers, schemas, services and a core), and it removes generic top-level module names such as `config`, `models` and `auth`.

The proposal is adopted with these changes:

| # | Change | Reason |
|---|--------|--------|
| 1 | `config.py` goes to `app/config/`, not `core/config.py` | It is not a settings file. It holds 1,377 lines of prompts, defaults and normalization for configuration stored in the database, and it imports the models. `core/` gets a small `settings.py` for environment variables instead. |
| 2 | `run_*.py` stay in `backend/`, outside `app/` | `python app/run_worker.py` puts `app/` on the import path instead of `backend/`, so `import app` fails. Keeping them also leaves the worker's start command unchanged. |
| 3 | `tasks/` holds the worker, not the processing functions | Today's `tasks/` only re-exports services and nothing imports it: delete it. `worker.py` (1,047 lines) takes its place. Transcription, correction, etc. stay in `services/`, because the bench calls them directly too. |
| 4 | `hashid_utils.py` becomes `utils/hashid.py`, not `hashids.py` | It imports the third-party `hashids` package. The same name for both is confusing. |
| 5 | `storage.py` and `search_utils.py` get a place | They were missing: `core/storage.py` (R2 client, infrastructure like the database) and `utils/fuzzy_search.py`. |
| 6 | Startup migrations stay in `database.py` until Alembic replaces them (phase 7) | They are about 580 of its 637 lines, but splitting out code that will be deleted is wasted work. |
| 7 | `services/` is grouped in a separate step | Subfolders are worthwhile with 34 files, but not in the same change as the move (phase 6). |

## 2. Target structure

```
backend/
├── .env
├── pyproject.toml, requirements.in, requirements*.txt
├── run_dev.py               # API with reload
├── run_worker.py            # worker process
├── alembic/                 # database migrations
├── scripts/                 # one-off maintenance scripts
├── tests/
└── app/
    ├── __init__.py
    ├── main.py              # FastAPI app, middleware, router registration
    ├── exceptions.py        # domain exceptions raised by services (phase 5)
    ├── core/                # infrastructure
    │   ├── settings.py      # .env loading (runs when `app` is imported), BACKEND_DIR
    │   ├── database.py      # engine, get_session, schema version check
    │   ├── auth.py          # Clerk JWT, require_auth, require_roles
    │   └── storage.py       # Cloudflare R2
    ├── config/              # processing configuration stored in the database
    │   ├── defaults.py      # default prompts and limits
    │   ├── normalize.py     # legacy migrations and normalization
    │   └── store.py         # load / save
    ├── models/              # SQLModel tables
    ├── schemas/             # Pydantic request/response models
    ├── crud/                # database access, one module per entity
    ├── routers/             # HTTP endpoints
    ├── services/            # business logic used by routers and tasks
    │   ├── shared/          # LLM calls, content versions, audit log, edited text
    │   ├── transcription/   # Transcription, speakers
    │   ├── editing/         # Correction, edited version, summary and brief
    │   ├── sources/         # Extraction and verification of the Sefaria sources
    │   ├── glossary/        # Glossary, display of the Hebrew terms
    │   ├── synthesis/       # Multi-document synthesis of a booklet
    │   └── *.py             # Lessons, booklets, exports, search, Clerk users…
    ├── tasks/
    │   ├── worker.py        # polling loops, start and stop
    │   ├── handlers.py      # process_*_task and dispatch
    │   └── costs.py         # token pricing
    └── utils/               # pure helpers
        ├── hashid.py
        ├── hebrew_text.py
        ├── fuzzy_search.py
        └── memory_usage.py
```

**Import rules**

- Always absolute, from the package: `from app.models import Lesson`. No `sys.path` changes inside `app/`.
- `routers` and `tasks` may import `services`, `crud` and `core`. `services` never imports `routers` or `tasks`.
- `utils` imports nothing else from `app`, except `app.exceptions`.
- `models` and `schemas` already import each other in a few places. This is tolerated; do not add more.

## 3. Where each file goes

| Today (`backend/`) | Target (`backend/app/`) | Phase |
|---|---|---|
| `main.py` | `main.py` (a temporary shim stayed in `backend/` during phase 1) | 1 |
| `models/`, `schemas/`, `routers/`, `services/` | same names | 1 |
| `auth.py`, `database.py`, `storage.py` | `core/` | 1 |
| `config.py` | `config.py`, then the `config/` package | 1, then 2 |
| `crud.py` | `crud.py`, then the `crud/` package | 1, then 3 |
| `worker.py` | `tasks/worker.py`, then split | 1, then 4 |
| `hashid_utils.py` | `utils/hashid.py` | 1 |
| `search_utils.py` | `utils/fuzzy_search.py` | 1 |
| `hebrew_text.py`, `memory_usage.py` | `utils/` | 1 |
| `tasks/` (re-exports, outdated README) | deleted | 1 |
| `__init__.py` | deleted: `backend/` is a folder, `app` is the package | 1 |

`config` and `crud` become packages that keep the import path from phase 1, so their importers change only once.

## 4. Implementation plan

One pull request per phase. Phase 1 is required; each later phase can be merged, or postponed, on its own.

### Phase 0: prepare

- [x] Commit the pending move of the guides from `backend/docs/` to `docs/`.
- [ ] Merge or pause open branches that touch `backend/` or `bench/`: phase 1 rewrites imports in about 130 files.
- [ ] In Render, note the root directory and start command of both services.

### Phase 1: move, with no behaviour change

Everything below goes in one commit, because the code does not run in between.

1. [x] Move the files with `git mv`, following section 3.
2. [x] Rewrite the imports in `backend/` (app, scripts, tests, integration tests) and in `bench/`, with a script. `import crud` becomes `from app import crud`.
3. [x] Remove the `sys.path.insert` lines from the seven services that have one (`correction`, `edition`, `extract_sources`, `llm_utils`, `sources`, `summary`, `transcribe`). After the move they would put `app/` on the path, so a forgotten `from models import …` would load the tables a second time instead of failing.
4. [x] Create `core/settings.py` with `BACKEND_DIR` and one function that loads the `.env` files, in today's order. Use it wherever a path is computed from `__file__`:
   - `utils/hashid.py`: **the most sensitive one**. If `.env` is not found, `HASHIDS_SALT` silently falls back to its default, and every public ID changes.
   - `services/llm_utils.py`: API keys.
   - `config.py`: `.env` files and `data/config.yaml`.
5. [x] Update the tests that refer to modules by name:
   - names in strings: `sys.modules[...]`, `import_module(...)`, `monkeypatch.setattr("services...")`;
   - the file path in `test_glossary_apply.py`;
   - the reference to `services` in `test_llm_utils_token_usage.py`.
6. [x] Update the entry points: `run_dev.py` uses `app.main:app`; `run_worker.py` imports `app.tasks.worker`. `run_no_reload.py` becomes `run_dev.py --no-reload` (port 10000 instead of 8000).
7. [x] Keep a shim in `backend/main.py`, so that the current Render command works during the deployment: `from app.main import app`.
8. [x] Update the tooling: `source` in `pyproject.toml` and `sonar.sources` become `backend/app`. `bench/__init__.py` does not change.
9. [x] Update the documentation: `README.md`, `docs/WORKER_README.md`, `docs/CORRECTION_SETUP.md`, `docs/SUMMARY_GUIDE.md`, `MULTIDOCS_SYNTHESIS.md`, and the structure section of `.claude/rules/backend.md`. `AGENTS.md` and the rules mention `dependencies/auth.py`, which does not exist: use `core/auth.py`.

**Done when**

- [x] The CI test command passes with the same number of tests as before (634 on 2026-12-28: 288 backend, 346 bench).
- [x] The OpenAPI schema is identical before and after.
- [x] The hashid of a known lesson is unchanged, from `backend/` **and** from the repository root.
- [x] No old import is left in `backend/` or `bench/`, including inside functions and in `scripts/` and `tests/integration/`, which CI does not run.
- [x] The API and the worker start locally (checked on a temporary SQLite database; the worker picks up and closes a task).
- [x] One real task runs to the end with PostgreSQL, storage and the LLM keys.

**Deployment**: deploy with the shim, change the API start command to `uvicorn app.main:app --host 0.0.0.0 --port 10000`, check, then delete the shim. The worker command does not change. To roll back, revert the commit and restore the start command; the database is not affected.

### Phase 2: `core/` and `config/`

- [x] Delete the `backend/main.py` shim: Render uses `app.main:app`.
- [x] Split `config.py` into `defaults`, `normalize` and `store`. `config/__init__.py` re-exports the public names.
- [x] `load_config` calls `normalize_config` once instead of repeating its steps. Old and new versions gave the same result on generated configurations.
- [x] Remove `save_config`, `update_config` and `set_config_value`, which nothing used.
- [x] Load `.env` once, when the `app` package is imported, and remove the `load_config()` calls in `auth.py`, `routers/users.py` and `routers/webhooks.py`. Variables are still read with `os.getenv` where they are used.
- [x] Run the startup migrations explicitly when the API and the worker start. Before, they ran as a side effect of the first `load_config()`, usually during authentication.
- [x] Remove `*/config.py` from the coverage exclusions, so this code is measured.

### Phase 3: `crud/`

- [x] Split by entity: `courses`, `themes`, `model_presets`, `glossary`, `user_preferences`, `lessons` (with editors and content versions), `lesson_sources`, `tasks`, `sefaria_cache`.
- [x] Re-export everything in `crud/__init__.py`, so `crud.get_lesson(...)` keeps working for all callers.

### Phase 4: `tasks/`

- [x] Split `worker.py` into `worker`, `handlers` and `costs`.
- [x] Update `test_worker_task_dispatch.py`: it replaces many names on the `worker` module, and must replace them where they are used after the split.

### Phase 5: layer cleanup

- [x] Move the Clerk client and its cached list of users from `routers/users.py` to `services/clerk_users.py`, and the user schemas to `schemas/user.py`. Services no longer import a router.
- [x] Move the named role lists of the routers to `core/permissions.py`. All the endpoints use them since the cleanup that followed phase 7.
- [x] Replace `HTTPException` in the services and in `utils/hashid.py` with the exceptions of `app/exceptions.py`. `core/error_handlers.py` turns them into responses with the same status codes and messages.

### Phase 6: group `services/`

- [x] Move 24 of the 35 services into six groups. File names no longer repeat the name of their group:

| Group | Files | Former names, when they changed |
|---|---|---|
| `shared/` | `llm_utils`, `versioning`, `audit`, `edited_transcript`, `dp_align_core` | |
| `transcription/` | `transcribe`, `multimodal_transcribe`, `speakers`, `lesson_speakers` | |
| `editing/` | `correction`, `edition`, `summary`, `summary_alignment` | |
| `sources/` | `extraction`, `verification` | `extract_sources`, `sources` |
| `glossary/` | `apply`, `completion`, `hebrew_display`, `hebrew_terms` | `glossary_apply`, `glossary_completion` |
| `synthesis/` | `planning`, `writing`, `citations`, `export`, `publication` | `synthesis`, `synthesis_writing`, `synthesis_citations`, `synthesis_export`, `synthesis_publication` |

- [x] Keep the other services directly in `services/`: `lessons`, `lesson_ideas`, `booklet`, `exports`, `markdown_docx`, `search`, `rag_embeddings`, `clerk_users`, `preference_versioning`, `model_preset_transfer`, `theme_transfer`.
- [x] Keep the functions re-exported by `app/services/__init__.py`, so `from app.services import extract_sources` still works.
- [x] Mute the loggers of the app in the bench under their name since phase 1, `app.services`.

### Phase 7: Alembic instead of startup migrations

The 16 migrations of `alembic/` had never been run: there was no `env.py`, and the startup code of `database.py` really updated the schema. The baseline was compared with a dump of the production schema from 2026-12-30.

- [x] Add `alembic`, `alembic.ini` and `env.py`, using the metadata of `app.models`.
- [x] Replace the former migrations with a baseline: the production schema. It creates an empty database, and accepts an existing one after checking its columns, so `alembic stamp` is not needed.
- [x] Declare in the models what only the startup code knew: six indexes and the `ON DELETE CASCADE` of `content_version`. `alembic check` now finds no difference.
- [x] Add the two `parent_id` indexes that production did not have.
- [x] Drop the backfill of content versions, which every write already creates. The Hebrew year is now computed when a lesson is saved, and a last migration fills the blank ones.
- [x] Remove the startup migrations. The API and the worker only check the schema version and log an error.
- [x] Run the migrations and `alembic check` on PostgreSQL in CI.
- [x] Set the pre-deploy command `alembic upgrade head` on both Render services.

## 5. Risks and scope

**Rehearsal.** The file moves and import rewriting of phase 1 were run on a temporary copy with a script. After the two test fixes listed in step 5, all 634 tests passed, the OpenAPI schema was identical, and the worker module could be imported. Not covered: `.env` loading, the scripts, the integration tests, PostgreSQL and Render.

| Risk | Protection |
|---|---|
| Public IDs change because `.env` is not found | Step 4 and the hashid check |
| A forgotten import in code that CI does not run | Search for old imports; run each maintained script with `--help` or as a dry run |
| The API does not start on Render | The shim in `backend/main.py` |
| Conflicts with work in progress | Phase 0, and a short-lived branch for phase 1 |

**Out of scope, to decide separately**

- **Old scripts**: done after phase 7. The finished one-off migrations were deleted; `scripts/` keeps the four scripts that work on lesson content.
- **`test_lessons_import_api.py`** fails when run alone, already today; it passes only as part of the full suite.
- **Async**: the project rules ask for async sessions, but the code uses synchronous ones. This is not a structure question.

## 6. Initial proposal

```

backend/
├── .env
├── .venv/
├── alembic/
├── scripts/
├── tests/
└── app/
	├── __init__.py
	├── main.py
	├── run_....py
	├── core/
	│   ├── config.py
	│   ├── database.py
	│   └── auth.py
	├── models/
	├── schemas/
	├── crud/            
	├── routers/
	├── services/   # functionalities used in api or tasks
	├── tasks/      # async tasks
	└── utils/
		├── hashids.py       # was hashid_utils.py
		├── hebrew_text.py
		└── memory_usage.py
        └── ...


```
