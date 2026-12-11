"""Find recurring ordered patterns and extend the published library."""

import hashlib
import re
from datetime import datetime, timezone
from itertools import combinations

from .annotate import clean_source
from .config import DAY
from .monid import VIDEO_PATH, parse_time

CREATOR_MINIMUM = 3
MATCH_BEAT_SIMILARITY = 0.34
MATCH_PAIR_SIMILARITY = 0.44
MERGE_BEAT_SIMILARITY = 0.48
MERGE_PAIR_SIMILARITY = 0.61
MAX_PATTERN_REVIEWS = 18


def iso(stamp: int) -> str:
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat()


def content_fingerprint(text: str) -> str | None:
    words = re.findall(r"[^\W_]+", clean_source(text).casefold())
    if len(words) < 10:
        return None
    return hashlib.sha256(" ".join(words).encode()).hexdigest()


def distinct_content(posts: list[dict]) -> list[dict]:
    originals, seen = [], set()
    for post in sorted(posts, key=lambda item: (item["posted_at"], item["id"])):
        fingerprint = content_fingerprint(post.get("caption", ""))
        if fingerprint and fingerprint in seen:
            continue
        if fingerprint:
            seen.add(fingerprint)
        originals.append(post)
    return originals


def pattern_score(
    a: tuple[str, str], b: tuple[str, str], similarities: dict,
    beat_minimum=MATCH_BEAT_SIMILARITY, pair_minimum=MATCH_PAIR_SIMILARITY,
) -> float:
    first = similarities[a[0], b[0]]
    second = similarities[a[1], b[1]]
    average = (first + second) / 2
    return average if min(first, second) >= beat_minimum and average >= pair_minimum else 0


def beat_similarities(phrases: list[str], models) -> dict:
    vectors = models.embed(phrases)
    scores = {(word, word): 1.0 for word in vectors}
    for a, b in combinations(vectors, 2):
        scores[a, b] = scores[b, a] = float(vectors[a] @ vectors[b])
    return scores


def patterns(posts: list[dict], models) -> list[dict]:
    """Find ordered beat pairs repeated by three or more independent creators."""
    posts = distinct_content(posts)
    pairs_by_post = [list(combinations(post["beats"], 2)) for post in posts]
    similarities = beat_similarities([label for post in posts for label, _ in post["beats"]], models)
    seeds = dict.fromkeys((a, b) for pairs in pairs_by_post for (a, _), (b, _) in pairs)
    candidates = {}
    for pair in seeds:
        hits = {}
        for post, pairs in zip(posts, pairs_by_post):
            best, evidence = 0, None
            for (a, quote_a), (b, quote_b) in pairs:
                score = pattern_score(pair, (a, b), similarities)
                if score > best:
                    best, evidence = score, ((a, quote_a), (b, quote_b))
            if evidence and (post["creator"] not in hits or best > hits[post["creator"]][0]):
                hits[post["creator"]] = (best, post, evidence)
        if len(hits) < CREATOR_MINIMUM:
            continue
        members = frozenset(post["id"] for _, post, _ in hits.values())
        mean = sum(score for score, _, _ in hits.values()) / len(hits)
        if members not in candidates or mean > candidates[members][0]:
            candidates[members] = mean, list(hits.values())

    ranked = sorted(candidates.values(), key=lambda candidate: (len(candidate[1]), candidate[0]), reverse=True)
    found = []
    verified = {}
    for _, hits in ranked[:MAX_PATTERN_REVIEWS]:
        representative = sorted(hits, key=lambda hit: hit[0], reverse=True)
        if len(representative) > 8:
            representative = representative[:4] + representative[-4:]
        beats = models.describe_sequence([evidence for _, _, evidence in representative])
        if len(beats) != 2 or beats[0].casefold() == beats[1].casefold():
            continue
        supported = []
        for _, post, pair in hits:
            key = (tuple(beats), pair[0][1], pair[1][1])
            if key not in verified:
                verified[key] = models.supports_sequence(beats, pair)
            if verified[key]:
                supported.append((post, pair))
        if len(supported) < CREATOR_MINIMUM:
            continue
        clips = [{
            "url": post["url"],
            "creator": post["creator"],
            "postedAt": iso(post["posted_at"]),
            "evidence": post["evidence"],
            "quotes": [quote_a[:160], quote_b[:160]],
            "sourceFingerprint": content_fingerprint(post.get("caption", "")),
        } for post, ((_, quote_a), (_, quote_b)) in supported]
        clips = independent_clips(clips)
        if len({clip["creator"] for clip in clips}) < CREATOR_MINIMUM:
            continue
        beat_a, beat_b = beats
        found.append({
            "id": hashlib.sha256(f"{beat_a}\n{beat_b}".encode()).hexdigest()[:16],
            "title": f"{beat_a[0].upper() + beat_a[1:]}, then {beat_b}",
            "beats": beats,
            "clips": clips,
        })
    return found


def clip_id(clip: dict) -> str:
    return VIDEO_PATH.fullmatch(clip["url"].split("https://www.tiktok.com", 1)[-1])[2]


def independent_clips(clips: list[dict]) -> list[dict]:
    unique_clips, ids, seen = [], set(), set()
    for clip in sorted(clips, key=lambda item: (item["postedAt"], clip_id(item))):
        identity = clip_id(clip)
        fingerprints = {
            clip.get("sourceFingerprint"),
            content_fingerprint(" ".join(clip.get("quotes", []))),
        } - {None}
        if identity in ids or fingerprints & seen:
            continue
        ids.add(identity)
        seen.update(fingerprints)
        unique_clips.append(clip)
    return unique_clips


def merge_library(
    library: dict, discovered: list[dict], models, now: int,
) -> list[dict]:
    saved = [format_ for format_ in library["formats"] if "beats" in format_]
    study = [format_ for format_ in library["formats"] if "beats" not in format_]
    phrases = [beat for group in saved + discovered for beat in group["beats"]]
    similarities = beat_similarities(phrases, models)

    for candidate in discovered:
        existing = max(
            saved, default=None,
            key=lambda group: pattern_score(group["beats"], candidate["beats"], similarities, MERGE_BEAT_SIMILARITY, MERGE_PAIR_SIMILARITY),
        )
        if existing is None or not pattern_score(existing["beats"], candidate["beats"], similarities, MERGE_BEAT_SIMILARITY, MERGE_PAIR_SIMILARITY):
            saved.append(candidate)
            continue
        combined = {clip_id(clip): clip for clip in existing["clips"]}
        for clip in candidate["clips"]:
            key = clip_id(clip)
            if key not in combined or clip["evidence"] == "Spoken transcript":
                combined[key] = clip
        existing["clips"] = list(combined.values())

    qualifying = []
    for entry in saved:
        clips = independent_clips(entry["clips"])
        creators = len({clip["creator"] for clip in clips})
        if creators < CREATOR_MINIMUM:
            continue
        clips.sort(key=lambda clip: (clip["postedAt"], clip_id(clip)), reverse=True)
        recent = [clip for clip in clips if now - 7 * DAY <= (parse_time(clip["postedAt"]) or 0) <= now]
        entry["clips"] = clips
        entry["creators"] = creators
        entry["clipCount"] = len(clips)
        entry["recentCreators"] = len({clip["creator"] for clip in recent})
        entry["recentClips"] = len(recent)
        entry["lastSeen"] = clips[0]["postedAt"]
        qualifying.append(entry)

    qualifying.sort(key=lambda x: (x["recentCreators"], x["lastSeen"], x["creators"]), reverse=True)
    return qualifying + study
