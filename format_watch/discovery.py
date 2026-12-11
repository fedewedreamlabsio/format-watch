"""Find recurring ordered patterns and extend the published library."""

import hashlib
import re
from datetime import datetime, timezone
from itertools import combinations

from .annotate import action_label, evidence_lines
from .config import DAY
from .monid import VIDEO_PATH, parse_time

CREATOR_MINIMUM = 3
BEAT_SIMILARITY = 0.48
PAIR_SIMILARITY = 0.61
NEIGHBORHOOD_SIZE = 8
MAX_NEIGHBORHOODS = 18


def iso(stamp: int) -> str:
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat()


def pattern_score(a: tuple[str, str], b: tuple[str, str], vectors: dict) -> float:
    scores = [float(vectors[left] @ vectors[right]) for left, right in zip(a, b)]
    average = sum(scores) / len(scores)
    return average if min(scores) >= BEAT_SIMILARITY and average >= PAIR_SIMILARITY else 0


def evidence_neighborhoods(posts: list[dict], models):
    """Retrieve similar sequences for comparison without prespecifying a format."""
    phrases = [[action for action, _ in post["beats"]] for post in posts]
    vectors = models.embed([action for group in phrases for action in group])
    pairs = [list(combinations(group, 2)) for group in phrases]
    distances = [[] for _ in posts]
    for first, second in combinations(range(len(posts)), 2):
        if posts[first]["creator"] == posts[second]["creator"]:
            continue
        scores = {
            (a, b): float(vectors[a] @ vectors[b])
            for a in phrases[first] for b in phrases[second]
        }
        similarity = max(
            (scores[a, c] + scores[b, d]) / 2
            for (a, b) in pairs[first] for (c, d) in pairs[second]
        )
        distances[first].append((similarity, second))
        distances[second].append((similarity, first))

    candidates = []
    for anchor, nearby in enumerate(distances):
        members = [anchor]
        creators = {posts[anchor]["creator"]}
        strengths = []
        for similarity, index in sorted(nearby, reverse=True):
            if posts[index]["creator"] in creators:
                continue
            members.append(index)
            creators.add(posts[index]["creator"])
            strengths.append(similarity)
            if len(members) == NEIGHBORHOOD_SIZE:
                break
        if len(members) >= CREATOR_MINIMUM:
            candidates.append((members, strengths[CREATOR_MINIMUM - 2]))

    covered, tried = set(), []
    while candidates and len(tried) < MAX_NEIGHBORHOODS:
        choice = max(
            range(len(candidates)),
            key=lambda index: (len(set(candidates[index][0]) - covered), candidates[index][1]),
        )
        members, _ = candidates.pop(choice)
        member_set = set(members)
        if any(len(member_set & previous) >= min(len(member_set), len(previous)) - 1 for previous in tried):
            continue
        tried.append(member_set)
        covered.update(member_set)
        yield [posts[index] for index in members]


def sourced_format(posts: list[dict], models) -> dict | None:
    sources = []
    for post in posts:
        text = post.get("transcript") if post["evidence"] == "Spoken transcript" else post.get("caption")
        lines = evidence_lines(text) if text else [quote for _, quote in post["beats"]]
        sources.append(lines[:8])
    proposal = models.shared_sequence(sources)
    beats = [label for value in proposal.get("beats", []) if (label := action_label(value))]
    if len(beats) != 2 or beats[0].casefold() == beats[1].casefold():
        return None

    clips, seen = [], set()
    verified = models.verified_clips(beats, sources)
    for candidate in verified.split(",")[:NEIGHBORHOOD_SIZE]:
        match = re.fullmatch(r"\s*([0-9]{1,2})\s*:\s*([0-9]{1,2})\s*:\s*([0-9]{1,2})\s*", candidate)
        if match is None:
            continue
        index, line_a, line_b = map(int, match.groups())
        if not 1 <= index <= len(posts) or not 1 <= line_a < line_b <= len(sources[index - 1]):
            continue
        post, lines = posts[index - 1], sources[index - 1]
        if post["id"] in seen:
            continue
        seen.add(post["id"])
        clips.append({
            "url": post["url"],
            "creator": post["creator"],
            "postedAt": iso(post["posted_at"]),
            "evidence": post["evidence"],
            "quotes": [lines[line_a - 1][:160], lines[line_b - 1][:160]],
        })
    if len({clip["creator"] for clip in clips}) < CREATOR_MINIMUM:
        return None
    beat_a, beat_b = beats
    return {
        "id": hashlib.sha256(f"{beat_a}\n{beat_b}".encode()).hexdigest()[:16],
        "title": f"{beat_a[0].upper() + beat_a[1:]}, then {beat_b}",
        "beats": beats,
        "clips": clips,
    }


def patterns(posts: list[dict], models) -> list[dict]:
    found = []
    for neighborhood in evidence_neighborhoods(posts, models):
        if group := sourced_format(neighborhood, models):
            found.append(group)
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
