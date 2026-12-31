# Background Task Worker

## Overview

The worker is a background process that polls the database for pending tasks and processes them.

The worker now runs as a **separate process** from FastAPI:
- `app/main.py` serves API requests only
- `run_worker.py` starts the background worker process

This isolation prevents worker memory leaks or crashes from taking down the API process.

## Architecture

```
┌─────────────┐     ┌──────────────┐     ┌──────────────┐
│   Frontend  │────▶│  FastAPI     │────▶│   Database   │
│   (Vue.js)  │     │  (main.py)   │     │ (PostgreSQL) │
└─────────────┘     └──────────────┘     └──────┬───────┘
                                                 │
                                                 ▼
                                         ┌──────────────┐
                                         │    Worker    │
                                         │  (worker.py) │
                                         └──────────────┘
```

## How It Works

1. **Polling**: The worker looks for pending tasks every 5 seconds, oldest first. Two queues run in parallel, one task at a time each: the tasks launched from a lesson, and those launched from a booklet, so that a large booklet does not block the lessons (`origin` in the task parameters).
2. **Processing**: When a task is found, it:
   - Updates status to "running"
   - Records start time
   - Processes the task based on its type
   - Updates status to "completed" or "failed"
   - Records end time and duration
   - Updates the step status of the lesson
3. **Embeddings**: Every 15 minutes, it also refreshes the outdated search embeddings.

The task types are listed in `process_task` (`app/tasks/handlers.py`): transcription, correction, edition, summary, brief, extraction and verification of the sources, ideas, glossary completion, and the synthesis steps of a booklet.

### Several workers

During a deploy, Render runs the former and the new worker together for a minute or more. A worker therefore:
- **claims** a task before it processes it (`worker_id`): only one worker gets it;
- **confirms** its running tasks every 15 seconds (`heartbeat_at`);
- **marks as failed** the running tasks that have not been confirmed for 2 minutes, because their worker crashed. They are not launched again automatically: the task may be the cause of the crash.

A worker on your computer that uses the production database also takes production tasks.

## Running the Worker

Start the worker as its own process:
```bash
cd backend
.\venv\Scripts\Activate.ps1  # Activate virtual environment
python run_worker.py
```

Run the API separately (different terminal/process):
```bash
cd backend
python -m uvicorn app.main:app --host 0.0.0.0 --port 10000
```

### Render deployment

Use two services from the same codebase:
- Web service (API): `uvicorn app.main:app --host 0.0.0.0 --port 10000`
- Worker service: `python run_worker.py`

Pre-deploy command of both services: `alembic upgrade head`.

## Creating Test Tasks

### Via API

Admins only. The type is one of those accepted by `POST /tasks`:

```bash
curl -X POST http://localhost:10000/tasks/test/transcription -H "Authorization: Bearer <token>"
```

### Via Frontend
Navigate to the Processing page to view all tasks and their statuses.

## Task Lifecycle

```
pending ──▶ running ──▶ completed
                  │
                  └────▶ failed
```

A running task goes back to **pending** when its worker is shut down before the end.

1. **pending**: Task created, waiting to be processed
2. **running**: Worker is currently processing the task
3. **completed**: Task finished successfully
4. **failed**: Task encountered an error

## Worker Logs

The worker outputs logs to stdout/stderr:
- Info messages: Task status changes, processing events
- Error messages: Exceptions, failures

## Graceful Shutdown

The worker handles shutdown signals (SIGINT, SIGTERM) gracefully:
- Stops taking new tasks
- Waits up to 20 seconds for the current tasks to finish (`WORKER_SHUTDOWN_GRACE_SECONDS`)
- Puts the unfinished ones back in the queue: the next worker starts them again from the beginning

Render kills the worker 30 seconds after the signal by default. To let long tasks finish, increase the shutdown delay of the service (300 seconds at most), and set `WORKER_SHUTDOWN_GRACE_SECONDS` about 10 seconds below it.

## File Structure

```
backend/
├── run_worker.py            # Worker process entrypoint
└── app/
    ├── tasks/worker.py      # Polling loops, start and stop
    ├── tasks/handlers.py    # Processing of each task type
    ├── tasks/costs.py       # Estimated cost of the LLM calls
    ├── models/task.py       # Task model definition
    ├── crud/                # Database operations
    └── main.py              # FastAPI app (API only, no embedded worker)
```

## Monitoring

Tasks can be monitored in real-time through:
1. **Frontend**: Navigate to Processing page (auto-refreshes every 5s)
2. **API**: GET `/tasks` endpoint
3. **Logs**: Worker console output

## Troubleshooting

### Worker not starting
- Check that Python virtual environment is activated
- Verify `app/tasks/worker.py` exists in the backend directory
- Run `python run_worker.py` directly and inspect traceback/logs

### Tasks stuck in "running"
- Worker might have crashed mid-processing
- An active worker marks these tasks as failed after 2 minutes, and they can be launched again. If they stay "running", check that a worker is running

### No tasks being processed
- Check worker is running (look for logs)
- Verify database connection
- Check task status (should be "pending")
