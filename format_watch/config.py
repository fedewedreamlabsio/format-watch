import os
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_NICHE = "Creator tips"
DEFAULT_QUERIES = (
    "capcut editing before and after",
    "three ways to film with a phone",
    "phone filming mistakes and fixes",
    "capcut editing tutorial",
    "my content creator filming setup",
    "short form video editing tips",
)
REFRESH_INTERVAL = 6 * 60 * 60
DETAIL_INTERVAL = 12 * 60 * 60
WINDOW_DAYS = 7
DAY = 24 * 60 * 60
CALL_LIMITS = {"search": 24, "video": 40, "transcript": 10}
HOURLY_LIMIT = 50


@dataclass(frozen=True)
class Settings:
    database: Path
    niche: str
    queries: tuple[str, ...]
    monid_key: str

    @property
    def scope(self) -> str:
        value = "\n".join((self.niche, *self.queries))
        return sha256(value.encode()).hexdigest()[:20]

    @classmethod
    def from_env(cls, key: str | None = None) -> "Settings":
        seeds = os.environ.get("FORMAT_QUERIES")
        queries = tuple(dict.fromkeys(q.strip() for q in seeds.split("|") if q.strip())) if seeds else DEFAULT_QUERIES
        if not 1 <= len(queries) <= 6 or any(len(q) > 160 for q in queries):
            raise ValueError("FORMAT_QUERIES must contain one to six searches, each up to 160 characters.")
        niche = os.environ.get("FORMAT_NICHE", DEFAULT_NICHE).strip()
        if not niche or len(niche) > 80:
            raise ValueError("FORMAT_NICHE must contain between 1 and 80 characters.")
        return cls(
            database=Path(os.environ.get("FORMAT_DB", ROOT / "data" / "format-watch.sqlite3")),
            niche=niche,
            queries=queries,
            monid_key=(os.environ.get("MONID_API_KEY", "") if key is None else key).strip(),
        )
