import json
import re
import time
from collections.abc import Callable
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from .store import Store

BASE = "https://api.monid.ai"
ACTIVE = {"READY", "RUNNING", "STOPPING"}
VIDEO_ID = re.compile(r"[0-9]{8,25}\Z")
HANDLE = re.compile(r"[A-Za-z0-9_.]{1,48}\Z")
VIDEO_PATH = re.compile(r"/@([A-Za-z0-9_.]{1,48})/video/([0-9]{8,25})/?\Z")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class MonidError(Exception):
    def __init__(self, status: int | None):
        self.status = status
        super().__init__(f"Monid returned HTTP {status}" if status else "Monid request failed")


class QuotaUnavailable(Exception):
    pass


class MonidClient:
    def __init__(
        self, key: str | Callable[[], str], store: Store, base: str = BASE,
        identity_header: str = "Authorization",
    ):
        self.key = key
        self.store = store
        self.base = base
        self.identity_header = identity_header

    def request(self, path: str, data: dict | None = None) -> tuple[int, dict]:
        key = self.key() if callable(self.key) else self.key
        headers = {"Accept": "application/json", self.identity_header: f"Bearer {key}"}
        body = None
        if data is not None:
            headers.update({"Content-Type": "application/json", "Idempotency-Key": str(uuid4())})
            body = json.dumps(data).encode()
        request = Request(self.base + path, data=body, headers=headers)
        try:
            response = build_opener(NoRedirect()).open(request, timeout=70 if body else 20)
        except HTTPError as error:
            response = error
        except (URLError, OSError):
            raise MonidError(None) from None

        try:
            with response:
                status = response.code
                if status == 429:
                    header = response.headers.get("Retry-After", "")
                    retry_seconds = int(header) if header.isdecimal() and len(header) < 10 else 3600
                    self.store.pause(max(retry_seconds, 60))
                elif status in (401, 403):
                    self.store.pause(600)
                raw = response.read(4_000_001)
            if len(raw) > 4_000_000 or status not in (200, 202):
                raise MonidError(status)
            decoded = json.loads(raw)
        except (OSError, ValueError):
            raise MonidError(None) from None
        if not isinstance(decoded, dict):
            raise MonidError(None)
        return status, decoded

    def run(self, route: str, body: dict):
        if not self.store.reserve_call(route, int(time.time())):
            raise QuotaUnavailable
        _, run = self.request("/v1/run", {
            "provider": "sft",
            "endpoint": f"/free/tiktok/{route}",
            "input": {"body": body},
            "maxCost": 0,
            "tag": "format-watch",
        })
        deadline = time.monotonic() + 100
        delay = 1.5
        while run.get("status") in ACTIVE:
            run_id = run.get("runId") or run.get("id")
            if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", run_id) or time.monotonic() >= deadline:
                raise MonidError(None)
            time.sleep(delay)
            _, run = self.request("/v1/runs/" + run_id)
            delay = min(delay * 1.5, 6)

        response = run.get("providerResponse") or {}
        upstream = response.get("httpStatus")
        if upstream == 429:
            self.store.pause(3600)
        if run.get("status") != "COMPLETED" or not isinstance(upstream, int) or not 200 <= upstream < 300:
            raise MonidError(upstream if isinstance(upstream, int) else None)
        return run.get("output")

    def search(self, query: str, sort: str = "relevance") -> list:
        output = self.run("search", {
            "query": query, "postedWithin": "this-week", "limit": 20, "sortBy": sort,
        })
        if not isinstance(output, dict) or not isinstance(output.get("videos"), list):
            raise MonidError(None)
        return output["videos"]

    def video(self, video: dict) -> dict:
        output = normalize_video(self.run("video", {"video": video["url"]}), known=video)
        if output is None or output["id"] != video["id"]:
            raise MonidError(None)
        return output

    def transcript(self, video: dict) -> str | None:
        result = self.run("transcript", {"video": video["url"]})
        if isinstance(result, dict):
            result = result.get("text") or result.get("transcript") or result.get("segments") or result.get("captions")
        if isinstance(result, list):
            result = " ".join(
                entry if isinstance(entry, str) else entry["text"]
                for entry in result
                if isinstance(entry, str) or (isinstance(entry, dict) and isinstance(entry.get("text"), str))
            )
        return result.strip()[:1600] if isinstance(result, str) and result.strip() else None


def count(value) -> int | None:
    if type(value) is int and 0 <= value < 2**63:
        return value
    if isinstance(value, str) and value.isdecimal() and len(value) < 19:
        return int(value)
    return None


def parse_time(value) -> int | None:
    if type(value) is int and 0 < value < 5_000_000_000:
        return value
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return int(stamp.timestamp())
    except (ValueError, OverflowError, OSError):
        return None


def normalize_video(raw, known: dict | None = None) -> dict | None:
    if not isinstance(raw, dict):
        return None
    known = known or {}
    video_id = str(raw.get("id") or known.get("id") or "")
    author = raw.get("author")
    handle = author.get("handle") if isinstance(author, dict) else None
    try:
        url = urlparse(str(raw.get("url") or ""))
    except ValueError:
        return None
    if url.scheme == "https" and url.netloc in ("www.tiktok.com", "tiktok.com", "m.tiktok.com"):
        match = VIDEO_PATH.fullmatch(url.path)
        if match and (not video_id or match[2] == video_id):
            handle, video_id = match.groups()
    handle = str(handle or known.get("creator") or "").lstrip("@")
    posted_at = parse_time(raw.get("postedAt")) or known.get("posted_at")
    if not VIDEO_ID.fullmatch(video_id) or not HANDLE.fullmatch(handle) or posted_at is None:
        return None
    caption = raw.get("text")
    return {
        "id": video_id,
        "url": f"https://www.tiktok.com/@{handle}/video/{video_id}",
        "creator": handle.casefold(),
        "caption": caption.strip()[:2400] if isinstance(caption, str) and caption.strip() else known.get("caption", ""),
        "posted_at": posted_at,
        "duration": count(raw.get("durationSeconds")),
        **{key: count(raw.get(key)) for key in ("views", "likes", "comments", "shares")},
    }
