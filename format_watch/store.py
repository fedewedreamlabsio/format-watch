import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .config import CALL_LIMITS, DAY, HOURLY_LIMIT

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    scope TEXT NOT NULL,
    id TEXT NOT NULL,
    url TEXT NOT NULL,
    creator TEXT NOT NULL,
    caption TEXT NOT NULL,
    posted_at INTEGER NOT NULL,
    duration INTEGER,
    transcript TEXT,
    transcript_checked_at INTEGER,
    detail_checked_at INTEGER,
    PRIMARY KEY (scope, id)
);
CREATE INDEX IF NOT EXISTS videos_age ON videos (scope, posted_at);
CREATE TABLE IF NOT EXISTS observations (
    scope TEXT NOT NULL,
    video_id TEXT NOT NULL,
    recorded_at INTEGER NOT NULL,
    source TEXT NOT NULL,
    views INTEGER,
    likes INTEGER,
    comments INTEGER,
    shares INTEGER,
    PRIMARY KEY (scope, video_id, recorded_at, source),
    FOREIGN KEY (scope, video_id) REFERENCES videos (scope, id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS feeds (
    scope TEXT PRIMARY KEY,
    payload TEXT,
    last_attempt INTEGER,
    last_success INTEGER,
    last_error TEXT
);
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY,
    route TEXT NOT NULL,
    recorded_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS calls_time ON calls (recorded_at);
CREATE TABLE IF NOT EXISTS collector (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    owner TEXT,
    lease_until INTEGER NOT NULL DEFAULT 0,
    pause_until INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO collector (id) VALUES (1);
"""


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def acquire(self, now: int) -> str | None:
        token = uuid4().hex
        with self.connect() as db:
            result = db.execute(
                "UPDATE collector SET owner = ?, lease_until = ? WHERE id = 1 AND lease_until <= ?",
                (token, now + 3600, now),
            )
            return token if result.rowcount else None

    def release(self, token: str):
        with self.connect() as db:
            db.execute("UPDATE collector SET owner = NULL, lease_until = 0 WHERE owner = ?", (token,))

    def pause(self, seconds: int):
        with self.connect() as db:
            db.execute(
                "UPDATE collector SET pause_until = max(pause_until, ?) WHERE id = 1",
                (int(time.time()) + seconds,),
            )

    def reserve_call(self, route: str, now: int) -> bool:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            pause = db.execute("SELECT pause_until FROM collector WHERE id = 1").fetchone()[0]
            if pause > now:
                return False
            hourly = db.execute("SELECT count(*) FROM calls WHERE recorded_at > ?", (now - 3600,)).fetchone()[0]
            today = db.execute(
                "SELECT count(*) FROM calls WHERE route = ? AND recorded_at >= ?",
                (route, now // DAY * DAY),
            ).fetchone()[0]
            if hourly >= HOURLY_LIMIT or today >= CALL_LIMITS[route]:
                return False
            db.execute("INSERT INTO calls (route, recorded_at) VALUES (?, ?)", (route, now))
            return True

    def state(self, scope: str) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT * FROM feeds WHERE scope = ?", (scope,)).fetchone()
        return dict(row) if row else {}

    def begin_refresh(self, scope: str, now: int):
        with self.connect() as db:
            db.execute(
                """INSERT INTO feeds (scope, last_attempt) VALUES (?, ?)
                   ON CONFLICT (scope) DO UPDATE SET last_attempt = excluded.last_attempt""",
                (scope, now),
            )

    def finish_refresh(self, scope: str, payload: dict | None, now: int, error: str | None):
        with self.connect() as db:
            if payload is None:
                db.execute("UPDATE feeds SET last_error = ? WHERE scope = ?", (error, scope))
            else:
                db.execute(
                    "UPDATE feeds SET payload = ?, last_success = ?, last_error = ? WHERE scope = ?",
                    (json.dumps(payload, ensure_ascii=False), now, error, scope),
                )
            db.execute("DELETE FROM calls WHERE recorded_at < ?", (now - 2 * DAY,))
            db.execute("DELETE FROM videos WHERE posted_at < ?", (now - 21 * DAY,))

    def save_videos(self, scope: str, videos: list[dict], source: str, recorded_at: int):
        with self.connect() as db:
            for video in videos:
                db.execute(
                    """INSERT INTO videos (scope, id, url, creator, caption, posted_at, duration)
                       VALUES (?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT (scope, id) DO UPDATE SET
                         caption = CASE WHEN excluded.caption = '' THEN videos.caption ELSE excluded.caption END,
                         duration = coalesce(excluded.duration, videos.duration)""",
                    (scope, video["id"], video["url"], video["creator"], video["caption"],
                     video["posted_at"], video["duration"]),
                )
                db.execute(
                    """INSERT OR REPLACE INTO observations
                       (scope, video_id, recorded_at, source, views, likes, comments, shares)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (scope, video["id"], recorded_at, source, *[video[k] for k in ("views", "likes", "comments", "shares")]),
                )

    def mark_detail(self, scope: str, video_id: str, now: int):
        with self.connect() as db:
            db.execute(
                "UPDATE videos SET detail_checked_at = ? WHERE scope = ? AND id = ?",
                (now, scope, video_id),
            )

    def save_transcript(self, scope: str, video_id: str, now: int, text: str | None):
        with self.connect() as db:
            db.execute(
                """UPDATE videos SET transcript = coalesce(?, transcript), transcript_checked_at = ?
                   WHERE scope = ? AND id = ?""",
                (text, now, scope, video_id),
            )

    def read_window(self, scope: str, posted_since: int, observed_since: int) -> tuple[list[dict], dict[str, list[dict]]]:
        with self.connect() as db:
            videos = [dict(row) for row in db.execute(
                "SELECT * FROM videos WHERE scope = ? AND posted_at >= ?", (scope, posted_since)
            )]
            observations: dict[str, list[dict]] = {}
            rows = db.execute(
                """SELECT video_id, recorded_at, views, likes, comments, shares
                   FROM observations WHERE scope = ? AND recorded_at >= ?
                   ORDER BY recorded_at DESC, source DESC""",
                (scope, observed_since),
            )
            for row in rows:
                observations.setdefault(row["video_id"], []).append(dict(row))
        return videos, observations
