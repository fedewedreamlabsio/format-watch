import hashlib
import json
import time
from contextlib import asynccontextmanager
from threading import Event, Thread
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from .collector import run_schedule
from .config import DEFAULT_NICHE, REFRESH_INTERVAL, ROOT, WINDOW_DAYS, Settings
from .ranking import iso
from .sample import sample_formats
from .store import Store

WEB = ROOT / "web"


def create_app(settings: Settings, store: Store) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        stopping = Event()
        worker = None
        if settings.monid_key:
            worker = Thread(target=run_schedule, args=(settings, store, stopping), daemon=True, name="tiktok-collector")
            worker.start()
        try:
            yield
        finally:
            stopping.set()
            if worker:
                worker.join(timeout=1)

    app = FastAPI(title="Format Watch", version="1.0", lifespan=lifespan)
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(WEB / "index.html", headers={
            "Content-Security-Policy": "default-src 'self'; style-src 'self'; img-src 'self' data:",
            "Referrer-Policy": "strict-origin-when-cross-origin",
            "X-Content-Type-Options": "nosniff",
        })

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/api/feed")
    def feed(request: Request, mode: Literal["auto", "live", "sample"] = "auto"):
        state = store.state(settings.scope)
        live = json.loads(state["payload"]) if state.get("payload") else {}
        show_sample = mode == "sample" or (mode == "auto" and not live.get("formats"))
        last_success = state.get("last_success")
        last_attempt = state.get("last_attempt")
        status = "warming_up"
        if live.get("formats"):
            status = "ready" if time.time() - last_success <= 2 * REFRESH_INTERVAL else "stale"
        elif not settings.monid_key:
            status = "needs_key"

        result = {
            "mode": "sample" if show_sample else "live",
            "niche": DEFAULT_NICHE if show_sample else settings.niche,
            "windowDays": WINDOW_DAYS,
            "asOf": None if show_sample else iso(last_success),
            "formats": sample_formats() if show_sample else live.get("formats", []),
            "collection": {
                "configured": bool(settings.monid_key),
                "status": status,
                "niche": settings.niche,
                "trackedVideos": live.get("trackedVideos", 0),
                "trackedCreators": live.get("trackedCreators", 0),
                "measuredVideos": live.get("measuredVideos", 0),
                "lastSuccessAt": iso(last_success),
                "nextRefreshAt": iso(last_attempt + REFRESH_INTERVAL) if last_attempt and settings.monid_key else None,
                "issue": state.get("last_error"),
            },
        }
        body = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
        etag = '"' + hashlib.sha256(body).hexdigest() + '"'
        headers = {"Cache-Control": "public, max-age=60, stale-while-revalidate=300", "ETag": etag}
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers)
        return Response(body, media_type="application/json", headers=headers)

    return app
