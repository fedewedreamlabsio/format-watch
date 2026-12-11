"""Refresh the public, evidence-backed library within Monid's free quota."""

import argparse
import base64
import getpass
import json
import logging
import os
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, build_opener

from .annotate import LocalModels, SENSITIVE, evidence_lines
from .config import DAY, ROOT
from .discovery import distinct_content, iso, merge_library, patterns
from .monid import MonidClient, MonidError, NoRedirect, QuotaUnavailable, normalize_video
from .store import Store

QUERIES = (
    "I built an app",
    "solo developer app launch",
    "side project demo",
    "what I learned launching my app",
    "building my SaaS in public",
    "my micro SaaS demo",
    "I launched my SaaS",
    "I shipped a new feature",
    "what I shipped this week",
    "I launched my side project",
    "how I got my first users",
    "I got my first paying customer",
)
SORTS = ("date-posted", "relevance", "most-liked")
SOFTWARE = re.compile(
    r"\b(?:apps?|software|SaaS|micro.?SaaS|features?|coding|developers?|code|"
    r"GitHub|websites?|browser extension|side project|MVP|no.?code|vibe.?cod(?:e|ing))\b",
    re.IGNORECASE,
)
FIRSTHAND = re.compile(
    r"\b(?:I|I've|I'm|my|we|our|built|building|shipped|shipping|launched|launching)\b",
    re.IGNORECASE,
)
OWNED_BUILD = re.compile(
    r"\b(?:i|we)(?:['’](?:ve|m|re))?\s+(?:(?:just|finally|recently|first|actually|have)\s+)*"
    r"(?:built|build(?:ing)?|made|mak(?:e|ing)|shipped|shipping|launched|launching|created|released|developed|started)|"
    r"\b(?:my|our)\s+(?:(?:own|first|new|latest|side)\s+)*(?:app|product|SaaS|website|project|users|feature)\b|"
    r"\b(?:building|shipping|launching)\s+(?:my|our)\b",
    re.IGNORECASE,
)
MAX_ANALYSIS = 120
DETAIL_LIMIT = 6
TRANSCRIPT_LIMIT = 8
SITE = "https://format-watch.cosmokappa.chatgpt.site"
AUDIENCE = f"{SITE}/api/monid"
logger = logging.getLogger(__name__)


def actions_identity():
    """Renew the workflow assertion during long runs without storing a secret in GitHub."""
    url = urlsplit(os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"])
    if (
        url.scheme != "https" or not (url.hostname or "").endswith(".actions.githubusercontent.com")
        or url.username or url.password or url.port
    ):
        raise RuntimeError("Unexpected GitHub identity endpoint")
    query = dict(parse_qsl(url.query))
    query["audience"] = AUDIENCE
    endpoint = urlunsplit(url._replace(query=urlencode(query)))
    headers = {"Authorization": f"Bearer {os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}"}
    token, refresh_at = "", 0
    renew = Lock()

    def current_token():
        nonlocal token, refresh_at
        with renew:
            if time.monotonic() >= refresh_at:
                try:
                    request = Request(endpoint, headers=headers)
                    with build_opener(NoRedirect()).open(request, timeout=15) as result:
                        token = json.load(result)["value"]
                except (OSError, KeyError, ValueError):
                    raise MonidError(None) from None
                if not isinstance(token, str) or token.count(".") != 2:
                    raise MonidError(None)
                refresh_at = time.monotonic() + 120
            return token

    return current_token


def check_hosted_access() -> bool:
    token = actions_identity()()
    request = Request(
        AUDIENCE + "/v1/run", data=b"{}",
        headers={"X-Format-Watch-Identity": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=15):
            logger.error("The Site accepted an incomplete upstream request")
    except HTTPError as error:
        try:
            detail = json.loads(error.read(1024)).get("error")
        except (ValueError, AttributeError):
            detail = None
        if error.code == 400 and detail == "A zero-cost TikTok route is required":
            logger.info("The signed GitHub job can reach the Site's zero-cost Monid routes")
            return True
        logger.error("The Site rejected workflow access (HTTP %s)", error.code)
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        fields = ("iss", "aud", "sub", "repository_id", "ref", "workflow_ref", "event_name", "nbf", "exp")
        logger.info("Public workflow identity fields: %s", {field: claims.get(field) for field in fields})
    return False


def search_posts(client, now: int) -> tuple[list[dict], int, int]:
    def search(pair):
        sort, query = pair
        try:
            return query, client.search(query, sort), None
        except QuotaUnavailable:
            return query, None, "quota"
        except MonidError as error:
            return query, None, f"HTTP {error.status}" if error.status else "network"

    unique = {}
    covered = set()
    successes = 0
    with ThreadPoolExecutor(max_workers=3) as executor:
        for query, matches, error in executor.map(search, product(SORTS, QUERIES)):
            if error:
                logger.warning("Search unavailable for %s (%s)", query, error)
                continue
            successes += 1
            covered.add(query)
            for raw in matches:
                post = normalize_video(raw)
                if not post or not now - 7 * DAY <= post["posted_at"] <= now:
                    continue
                previous = unique.get(post["id"])
                if previous:
                    previous["queries"].add(query)
                    for key in ("views", "likes", "comments", "shares", "duration"):
                        if post[key] is not None and (previous[key] is None or post[key] > previous[key]):
                            previous[key] = post[key]
                    if len(post["caption"]) > len(previous["caption"]):
                        previous["caption"] = post["caption"]
                else:
                    post["queries"] = {query}
                    unique[post["id"]] = post
    return list(unique.values()), len(covered), successes


def prioritized(posts: list[dict]) -> list[dict]:
    candidates = [
        post for post in distinct_content(posts)
        if SOFTWARE.search(post["caption"])
        or (not post["caption"] and len(post["queries"]) >= 2)
    ]
    candidates.sort(
        key=lambda post: (
            bool(OWNED_BUILD.search(post["caption"])), bool(FIRSTHAND.search(post["caption"])),
            min(len(evidence_lines(post["caption"])), 4),
            len(post["queries"]), post["posted_at"], post["id"],
        ),
        reverse=True,
    )
    first, rest, creators = [], [], set()
    for post in candidates:
        (rest if post["creator"] in creators else first).append(post)
        creators.add(post["creator"])
    return (first + rest)[:MAX_ANALYSIS]


def enrich(client, posts: list[dict]) -> int:
    details = [
        post for post in posts if post["views"] is None or len(post["caption"]) < 30
    ][:DETAIL_LIMIT]
    for post in details:
        try:
            original = client.video(post)
        except QuotaUnavailable:
            break
        except MonidError:
            continue
        post.update({key: value for key, value in original.items() if value is not None and value != ""})

    choices = sorted(
        posts,
        key=lambda post: (
            bool(OWNED_BUILD.search(post["caption"])),
            len(evidence_lines(post["caption"])) < 2,
            len(post["queries"]),
            post["views"] or 0,
        ),
        reverse=True,
    )
    requested = set()
    successes = 0
    for post in choices:
        if post["creator"] in requested:
            continue
        if len(requested) == TRANSCRIPT_LIMIT:
            break
        requested.add(post["creator"])
        try:
            transcript = client.transcript(post)
        except QuotaUnavailable:
            break
        except MonidError:
            continue
        if transcript:
            post["transcript"] = transcript
            successes += 1
    return successes


def write_json(path: Path, payload: dict):
    encoded = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if SENSITIVE.search(encoded):
        raise ValueError("A credential pattern was found in the generated library")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(encoded)
            file.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def refresh(client, library: dict, models, now: int) -> dict | None:
    collected, keywords, searches = search_posts(client, now)
    if not searches:
        logger.error("Every search was unavailable. The published library stays on its last successful refresh.")
        return None
    candidates = prioritized(collected)
    transcripts = enrich(client, candidates)
    reviewed, structured = [], []
    analyzed = 0
    for post in candidates:
        ownership_evidence = post["caption"] + " " + post.get("transcript", "")
        if not OWNED_BUILD.search(ownership_evidence):
            continue
        analyzed += 1
        relevant, evidence = models.analyze(post)
        if relevant:
            reviewed.append(post)
        if evidence:
            structured.append({**post, **evidence})
    discovered = patterns(structured, models)
    formats = merge_library(library, discovered, models, now)
    run = {
        "updatedAt": iso(now),
        "windowStart": iso(now - 7 * DAY),
        "keywords": keywords,
        "searches": searches,
        "uniquePosts": len(collected),
        "analyzedPosts": analyzed,
        "relevantPosts": len(reviewed),
        "relevantCreators": len({post["creator"] for post in reviewed}),
        "transcripts": transcripts,
        "patterns": len(discovered),
    }
    logger.info(
        "%d/%d searches, %d unique posts, %d relevant posts, %d recurring patterns",
        searches, len(SORTS) * len(QUERIES), len(collected), len(reviewed), len(discovered),
    )
    return {**library, "latestRun": run, "formats": formats}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=ROOT / "data/models")
    parser.add_argument("--library", type=Path, default=ROOT / "docs/formats.json")
    parser.add_argument("--db", type=Path, default=ROOT / "data/discovery.sqlite3")
    parser.add_argument("--prompt-key", action="store_true", help="Read the Monid key without echo.")
    parser.add_argument("--check-hosted-access", action="store_true", help="Verify GitHub-to-Site access without a Monid call.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.check_hosted_access:
        return 0 if check_hosted_access() else 1
    key = getpass.getpass("Monid API key: ").strip() if args.prompt_key else os.getenv("MONID_API_KEY", "").strip()
    if not key and "ACTIONS_ID_TOKEN_REQUEST_URL" not in os.environ:
        parser.error("Provide MONID_API_KEY in the process environment or use --prompt-key.")
    store = Store(args.db)
    now = int(time.time())
    lease = store.acquire(now)
    if lease is None:
        logger.error("A library refresh is already running")
        return 1
    try:
        client = MonidClient(key, store) if key else MonidClient(
            actions_identity(), store, AUDIENCE, identity_header="X-Format-Watch-Identity",
        )
        library = json.loads(args.library.read_text(encoding="utf-8"))
        with LocalModels(args.models) as models:
            updated = refresh(client, library, models, now)
        if updated is None:
            return 1
        write_json(args.library, updated)
        return 0
    finally:
        store.release(lease)


if __name__ == "__main__":
    raise SystemExit(main())
