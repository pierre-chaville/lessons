---
paths:
  - "bench/**/*"
---

# Bench Rules — Local Evaluation Tool

`bench/` compares prompts and models on the steps of the app (transcription, correction, edition, summary, ideas, synthesis). It runs only on a developer machine and is never deployed. `bench/README.md` is the reference for the datasets, metrics, campaign files and commands: update it when behaviour changes.

## Relation to the app

- The bench runs the real app code from `backend/` (`bench/__init__.py` puts it on `sys.path`). Import the services and schemas; never copy their logic, or the bench stops measuring what the app does.
- Nothing under `backend/` or `frontend/` may import from `bench/`.
- If a file under `backend/` must change for the bench, `.claude/rules/backend.md` applies to that change.
- `review_app/` is a separate small FastAPI + Vue app without a build step (`static/`). It is local and has no authentication: the access-control rules of `AGENTS.md` do not apply to it, and it must stay bound to `127.0.0.1` by default.

## Data

- Results are stored in SQLite (`results/bench.sqlite`). The database of the app is only read (the speakers): never write to it.
- `data/`, `configs/`, `prompts/`, `results/` and `reports/` are git-ignored: git cannot restore them. Never delete or overwrite them without asking, and never commit their content (private lessons).
- Generations are cached by a key built from their inputs. A change to how the key is computed makes every campaign pay for its calls again: point it out before making it.

## Running

- Run from the repository root with the virtual environment of the backend: `python -m bench.run <config> --dry-run`.
- `--check` and `--dry-run` are free. Any other generation or judge run calls paid APIs: show the estimated cost and get the user's agreement first, and do not pass `--yes` on your own.
- Tests: `python -m pytest bench/tests`. They run in CI, make no LLM call, and are not part of the SonarQube analysis. Run them too after changing a backend service that the bench imports.
