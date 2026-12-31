# Lessons Manager

A web application for managing lessons with audio transcription and summaries.

## Tech Stack

- **Frontend**: Vue 3 (script setup), Vite, Tailwind CSS, Headless UI, Heroicons, vue-i18n
- **Backend**: FastAPI with SQLModel and PostgreSQL (with the pgvector extension)

## Setup

### Prerequisites

- Node.js (v18 or higher)
- Python 3.14 (the version in `.python-version`, also used by CI and Render)

### Installation

1. Install Node dependencies:
```bash
cd frontend
npm install
```

2. Set up Python virtual environment and install backend dependencies:
```bash
cd backend
python -m venv venv
# On Windows:
venv\Scripts\activate
# On Unix/MacOS:
source venv/bin/activate

pip install -r requirements.txt
cd ..
```

### Development

Run services individually:

- Frontend:
```bash
cd frontend
npm run dev
```

- Backend API (FastAPI only):
```bash
cd backend
python -m uvicorn app.main:app --host 0.0.0.0 --port 10000 --reload
```

- Background worker (separate process):
```bash
cd backend
python run_worker.py
```

The worker is intentionally decoupled from FastAPI so worker memory leaks/crashes do not impact API availability.

### Backend dependencies

Direct dependencies are listed in `backend/requirements.in`. `backend/requirements.txt` pins every package, indirect ones included: it is generated, do not edit it. To add or upgrade a library, edit `requirements.in` if needed, then run ([uv](https://docs.astral.sh/uv/) required):

```bash
cd backend
uv pip compile requirements.in -o requirements.txt --universal --python-version 3.14 --exclude-newer "14 days" --upgrade
```

`--exclude-newer` ignores the versions published in the last 14 days, to avoid broken or compromised releases. Use `--upgrade-package <name>` instead of `--upgrade` to change only one library.

### Database migrations

The schema is managed by Alembic. The API and the worker never change it: they log an error at startup when migrations are missing. After each `git pull`, run:

```bash
cd backend
alembic upgrade head
```

This uses the `DATABASE_URL` of your `.env` file, which wins over a variable set in the terminal. The first log line shows which database is used.

To change the schema, edit the model, then create a migration, review it and apply it:

```bash
alembic revision --autogenerate --rev-id 20270105_01 -m "add lesson language"
alembic upgrade head
```

CI fails when a model changes without a migration (`alembic check`).

### Deployment (Render)

Create two services from the same repository:

- Web service (API): `uvicorn app.main:app --host 0.0.0.0 --port 10000`
- Worker service: `python run_worker.py`

Set the **pre-deploy command** of both services to `alembic upgrade head`, so that neither starts before the schema is up to date. If both run it at the same time, the second waits for the first and then has nothing to do.

Render reads the Python version from `.python-version`. Do not set the `PYTHON_VERSION` variable on the services: it would take priority over the file.

Both services should use the same environment variables and connect to the same database.

Multimodal transcription (Preferences › Transcription › Multimodal model) needs `ffmpeg` on the worker, to detect silences and cut the audio into chunks. The worker uses `$FFMPEG_BINARY`, else `ffmpeg` on the `PATH`, else the static binary bundled by the `imageio-ffmpeg` package (in `requirements.txt`, so nothing extra is needed on Render's native Python runtime).

### Build

```bash
npm run build
```

## Project Structure

```
lessons/
├── frontend/         # Vue 3 frontend source
├── backend/          # FastAPI API + standalone worker (code in backend/app/, see docs/BACKEND.md)
├── docs/             # Backend and worker documentation, user guides
└── bench/            # Local tool that evaluates prompts and models (not deployed), see bench/README.md
```

