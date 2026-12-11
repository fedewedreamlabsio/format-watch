"""Find recurring ordered patterns and extend the published library."""

import hashlib
import re
from datetime import datetime, timezone
from itertools import combinations

from .config import DAY
from .monid import VIDEO_PATH, parse_time

CREATOR_MINIMUM = 3
BEAT_SIMILARITY = 0.63
PAIR_SIMILARITY = 0.72
WORDS = re.compile(r"[a-z]+")


def iso(stamp: int) -> str:
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat()


def pattern_score(a: tuple[str, str], b: tuple[str, str], vectors: dict) -> float:
    scores = [float(vectors[left] @ vectors[right]) for left, right in zip(a, b)]
    average = sum(scores) / len(scores)
    return average if min(scores) >= BEAT_SIMILARITY and average >= PAIR_SIMILARITY else 0


def patterns(posts: list[dict], models) -> list[dict]:
    """Cluster ordered pairs of sourced beats with an all-pairs similarity threshold."""
    entries = []
    for post in posts:
        beats = post["beats"]
        for (first, quote_a), (second, quote_b) in combinations(beats, 2):
            if set(WORDS.findall(first)) == set(WORDS.findall(second)):
                continue
            entries.append((post, (first, second), (quote_a, quote_b)))
    vectors = models.embed([word for _, pair, _ in entries for word in pair])
    scores = {}
    edges = []
    for left, right in combinations(range(len(entries)), 2):
        if entries[left][0]["id"] == entries[right][0]["id"]:
            continue
        score = pattern_score(entries[left][1], entries[right][1], vectors)
        if score:
            scores[left, right] = score
            edges.append((score, left, right))

    groups = {i: {i} for i in range(len(entries))}
    owner = list(groups)
    for _, left, right in sorted(edges, reverse=True):
        group_a, group_b = owner[left], owner[right]
        if group_a == group_b:
            continue
        members_a, members_b = groups[group_a], groups[group_b]
        if not all(tuple(sorted((a, b))) in scores for a in members_a for b in members_b):
            continue
        members_a.update(members_b)
        for index in members_b:
            owner[index] = group_a
        del groups[group_b]

    found = []
    for members in groups.values():
        members = sorted(members)
        if len({entries[i][0]["creator"] for i in members}) < CREATOR_MINIMUM:
            continue
        representative = max(
            members,
            key=lambda i: sum(scores.get(tuple(sorted((i, j))), 0) for j in members if i != j),
        )
        beat_a, beat_b = entries[representative][1]
        clips = []
        for i in members:
            post, _, quotes = entries[i]
            clips.append({
                "url": post["url"],
                "creator": post["creator"],
                "postedAt": iso(post["posted_at"]),
                "evidence": post["evidence"],
                "quotes": list(quotes),
            })
        found.append({
            "id": hashlib.sha256(f"{beat_a}\n{beat_b}".encode()).hexdigest()[:16],
            "title": f"{beat_a[0].upper() + beat_a[1:]}, then {beat_b}",
            "beats": [beat_a, beat_b],
            "clips": clips,
        })
    return found


def clip_id(clip: dict) -> str:
    return VIDEO_PATH.fullmatch(clip["url"].split("https://www.tiktok.com", 1)[-1])[2]


def merge_library(
    library: dict, discovered: list[dict], models, now: int,
) -> list[dict]:
    saved = [format_ for format_ in library["formats"] if "beats" in format_]
    study = [format_ for format_ in library["formats"] if "beats" not in format_]
    phrases = [beat for group in saved + discovered for beat in group["beats"]]
    vectors = models.embed(phrases)

    for candidate in discovered:
        existing = max(
            saved, default=None,
            key=lambda group: pattern_score(group["beats"], candidate["beats"], vectors),
        )
        if existing is None or not pattern_score(existing["beats"], candidate["beats"], vectors):
            saved.append(candidate)
            continue
        combined = {clip_id(clip): clip for clip in existing["clips"]}
        for clip in candidate["clips"]:
            key = clip_id(clip)
            if key not in combined or clip["evidence"] == "Spoken transcript":
                combined[key] = clip
        existing["clips"] = list(combined.values())

    for entry in saved:
        clips = entry["clips"]
        clips.sort(key=lambda clip: (clip["postedAt"], clip_id(clip)), reverse=True)
        recent = [clip for clip in clips if now - 7 * DAY <= (parse_time(clip["postedAt"]) or 0) <= now]
        entry["creators"] = len({clip["creator"] for clip in clips})
        entry["clipCount"] = len(clips)
        entry["recentCreators"] = len({clip["creator"] for clip in recent})
        entry["recentClips"] = len(recent)
        entry["lastSeen"] = clips[0]["postedAt"]

    saved.sort(key=lambda x: (x["recentCreators"], x["lastSeen"], x["creators"]), reverse=True)
    return saved + study
