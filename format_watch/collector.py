import logging
import time
from concurrent.futures import ThreadPoolExecutor

from .config import DAY, DETAIL_INTERVAL, REFRESH_INTERVAL, WINDOW_DAYS, Settings
from .monid import MonidClient, MonidError, QuotaUnavailable, normalize_video
from .ranking import MIN_GAP, build_feed, format_match, velocity
from .store import Store

logger = logging.getLogger("format_watch")


def video_priority(video: dict, snapshots: dict[str, list[dict]], now: int) -> tuple:
    rows = snapshots.get(video["id"], [])
    views = (rows[0].get("views") or 0) if rows else 0
    age_hours = max((now - video["posted_at"]) / 3600, 1)
    return bool(format_match(video)[0]), views / age_hours, video["id"]


def refresh(settings: Settings, store: Store) -> dict:
    if not settings.monid_key:
        return {"status": "needs_key"}
    now = int(time.time())
    token = store.acquire(now)
    if token is None:
        return {"status": "busy"}

    scope = settings.scope
    client = MonidClient(settings.monid_key, store)
    statuses = []

    def search(query: str):
        try:
            return client.search(query), None, int(time.time())
        except MonidError as error:
            return None, error.status or 502, int(time.time())
        except QuotaUnavailable:
            return None, 429, int(time.time())

    def recheck(video: dict):
        try:
            result = client.video(video)
        except QuotaUnavailable:
            return None, 429, int(time.time())
        except MonidError as error:
            captured = int(time.time())
            store.mark_detail(scope, video["id"], captured)
            return None, error.status or 502, captured
        captured = int(time.time())
        store.mark_detail(scope, video["id"], captured)
        return result, None, captured

    try:
        store.begin_refresh(scope, now)
        valid_since = now - WINDOW_DAYS * DAY
        discovered = set()
        successes = 0

        with ThreadPoolExecutor(max_workers=4) as executor:
            for rows, error, captured in executor.map(search, settings.queries):
                if error is not None:
                    statuses.append(error)
                    continue
                successes += 1
                normalized = {}
                for row in rows:
                    video = normalize_video(row)
                    if video and valid_since <= video["posted_at"] <= captured:
                        normalized[video["id"]] = video
                store.save_videos(scope, list(normalized.values()), "search", captured)
                discovered.update(video_id for video_id, video in normalized.items() if video["views"] is not None)

            videos, snapshots = store.read_window(scope, valid_since, now - 2 * DAY)
            eligible = [
                video for video in videos
                if video["id"] not in discovered
                and now - (video["detail_checked_at"] or 0) >= DETAIL_INTERVAL
                and any(
                    row["views"] is not None and row["recorded_at"] <= now - MIN_GAP
                    for row in snapshots.get(video["id"], [])
                )
            ]
            eligible.sort(key=lambda video: video_priority(video, snapshots, now), reverse=True)
            selected = []
            creators = set()
            for video in eligible:
                if video["creator"] not in creators:
                    selected.append(video)
                    creators.add(video["creator"])
                if len(selected) == 20:
                    break
            for video, error, captured in executor.map(recheck, selected):
                if error is not None:
                    statuses.append(error)
                    continue
                successes += 1
                store.save_videos(scope, [video], "video", captured)

        updated_at = int(time.time())
        videos, snapshots = store.read_window(scope, updated_at - WINDOW_DAYS * DAY, updated_at - 2 * DAY)
        candidates = [
            video for video in videos
            if video["transcript_checked_at"] is None
            and velocity(snapshots.get(video["id"], []), updated_at) is not None
        ]
        candidates.sort(key=lambda video: video_priority(video, snapshots, updated_at), reverse=True)
        for video in candidates[:3]:
            try:
                transcript = client.transcript(video)
            except QuotaUnavailable:
                break
            except MonidError as error:
                if error.status == 404:
                    transcript = None
                else:
                    logger.info("Transcript lookup paused for this refresh (HTTP %s)", error.status)
                    break
            else:
                successes += 1
            video["transcript"] = transcript
            store.save_transcript(scope, video["id"], int(time.time()), transcript)

        updated_at = int(time.time())
        payload = build_feed(videos, snapshots, updated_at) if successes else None
        error = None
        if statuses:
            if all(status == 429 for status in statuses):
                error = "quota"
            elif all(status in (401, 403, 429) for status in statuses):
                error = "credential"
            else:
                error = "source"
        store.finish_refresh(scope, payload, updated_at, error)
        result = {
            "status": "updated" if payload is not None else "unavailable",
            "tracked": payload["trackedVideos"] if payload else None,
            "ranked": len(payload["formats"]) if payload else None,
            "issue": error,
        }
        logger.info("TikTok refresh %s", result)
        return result
    finally:
        store.release(token)


def run_schedule(settings: Settings, store: Store, stopping):
    while not stopping.is_set():
        last_attempt = store.state(settings.scope).get("last_attempt") or 0
        wait = last_attempt + REFRESH_INTERVAL - int(time.time())
        if wait > 0:
            stopping.wait(min(wait, 60))
            continue
        try:
            result = refresh(settings, store)
            if result["status"] in {"busy", "needs_key"}:
                stopping.wait(60)
        except Exception:
            logger.exception("TikTok collection stopped before publishing")
            stopping.wait(60)
