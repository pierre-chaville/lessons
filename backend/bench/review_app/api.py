"""FastAPI app of the review UI: JSON API under /api, the Vue single page app under /."""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from bench.review_app import data, synthesis_view

STATIC_DIR = Path(__file__).parent / "static"
NODE_MODULES = Path(__file__).resolve().parents[3] / "frontend" / "node_modules"
# Served from the frontend dependencies when installed, else from a CDN.
VENDOR = {
    "vue.js": (NODE_MODULES / "vue" / "dist" / "vue.esm-browser.prod.js",
               "https://unpkg.com/vue@3/dist/vue.esm-browser.prod.js"),
    "marked.js": (NODE_MODULES / "marked" / "lib" / "marked.esm.js",
                  "https://unpkg.com/marked@11/lib/marked.esm.js"),
}

app = FastAPI(title="Bench review", docs_url="/api/docs", openapi_url="/api/openapi.json")


def _call(func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except data.NotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except data.Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/campaigns")
def campaigns():
    return data.campaigns_list()


@app.get("/api/campaigns/{stem}")
def campaign(stem: str):
    return _call(data.dashboard, stem)


@app.get("/api/campaigns/{stem}/steps/{step}")
def step(stem: str, step: str):
    return _call(data.step_detail, stem, step)


@app.get("/api/campaigns/{stem}/steps/{step}/lessons/{lesson}")
def lesson(stem: str, step: str, lesson: str, candidates: Optional[str] = Query(None),
           repeat: Optional[int] = Query(None)):
    keys = [c for c in candidates.split(",") if c] if candidates else None
    return _call(data.lesson_detail, stem, step, lesson, keys, repeat)


@app.get("/api/syntheses")
def syntheses():
    return synthesis_view.syntheses_list()


@app.get("/api/syntheses/{name}")
def synthesis(name: str):
    return _call(synthesis_view.synthesis_detail, name)


_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)$")
AUDIO_TYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".ogg": "audio/ogg",
               ".flac": "audio/flac"}


def byte_range(header: Optional[str], size: int) -> Optional[tuple[int, int]]:
    """(first, last) byte of a single `Range: bytes=a-b` header (suffix `bytes=-n` included); None
    without a header. ValueError when it cannot be satisfied (416)."""
    if not header:
        return None
    match = _RANGE_RE.match(header.strip())
    if not match or match.groups() == ("", ""):
        raise ValueError(header)
    first, last = match.groups()
    if first == "":  # the last n bytes
        start, end = max(0, size - int(last)), size - 1
    else:
        start, end = int(first), min(int(last), size - 1) if last else size - 1
    if start > end or start >= size:
        raise ValueError(header)
    return start, end


@app.get("/api/campaigns/{stem}/steps/{step}/lessons/{lesson}/audio")
def audio(stem: str, step: str, lesson: str, request: Request):
    """The audio of the lesson as the step uses it (read-only), with HTTP Range: the player seeks
    to the start of a chunk or segment without downloading the whole file."""
    path: Path = _call(data.lesson_audio, stem, step, lesson)
    size = path.stat().st_size
    media_type = AUDIO_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-cache"}
    try:
        requested = byte_range(request.headers.get("range"), size)
    except ValueError:
        return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
    if requested is None:
        return FileResponse(path, media_type=media_type, headers=headers)
    start, end = requested
    with path.open("rb") as file:
        file.seek(start)
        body = file.read(end - start + 1)
    return Response(body, status_code=206, media_type=media_type,
                    headers={**headers, "Content-Range": f"bytes {start}-{end}/{size}"})


class GoldSegment(BaseModel):
    start: int
    end: int
    previous: str  # text shown by the page, to detect concurrent changes
    text: str


@app.put("/api/campaigns/{stem}/steps/{step}/lessons/{lesson}/gold-segment")
def update_gold_segment(stem: str, step: str, lesson: str, body: GoldSegment):
    return _call(data.update_gold_segment, stem, step, lesson, body.start, body.end, body.previous, body.text)


@app.get("/vendor/{name}")
def vendor(name: str):
    if name not in VENDOR:
        raise HTTPException(status_code=404)
    local, cdn = VENDOR[name]
    if local.is_file():
        return FileResponse(local, media_type="text/javascript")
    return RedirectResponse(cdn)


@app.get("/")
def index():
    """index.html with versioned asset URLs: a browser never keeps an outdated app.js / style.css."""
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    for name in ("app.js", "style.css"):
        version = int((STATIC_DIR / name).stat().st_mtime)
        html = html.replace(f"/static/{name}", f"/static/{name}?v={version}")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


class _RevalidatedStaticFiles(StaticFiles):
    """app.js / style.css change often: the browser must revalidate them instead of reusing its cache."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", _RevalidatedStaticFiles(directory=STATIC_DIR), name="static")
