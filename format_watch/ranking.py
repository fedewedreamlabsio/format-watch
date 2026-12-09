import re
from collections import defaultdict
from datetime import datetime, timezone
from statistics import median

from .config import DAY, WINDOW_DAYS

MIN_CREATORS = 3
MIN_GAP = 3 * 3600
MAX_GAP = 30 * 3600
ADOPTION_WINDOW = 3 * DAY

FORMATS = {
    "before-after": {
        "title": "Before and after",
        "hook": "Here’s what changed when I tried ___",
        "summary": "Show the starting point, make one change, then reveal the result.",
        "steps": ["Show what it looked like before.", "Show the change in one or two shots.", "Reveal the after in the same framing."],
        "prompt": "Film a before-and-after for [one change you made]. Open with the result, cut to the original setup, then show how you got there. End with the two versions side by side.",
        "art": "desk",
    },
    "three-ways": {
        "title": "Three ways to do it",
        "hook": "I tried three ways to ___",
        "summary": "Compare a few approaches to the same task and pick a winner.",
        "steps": ["Name one task and tease the winner.", "Show the approaches in the same setup.", "Give your pick and one reason."],
        "prompt": "Try three ways to [achieve a result]. Give each method one shot and one sentence. Say what you’d pick and why.",
        "art": "comparison",
    },
    "mistake-fix": {
        "title": "The mistake and the fix",
        "hook": "If ___ keeps happening, try this",
        "summary": "Show a common mistake in action and demonstrate a specific fix.",
        "steps": ["Show the symptom viewers will recognize.", "Explain the mistake in one sentence.", "Make the fix and show the result."],
        "prompt": "Show one mistake beginners make when [doing a task]. Use the same angle for the mistake and the fix so the result is easy to compare.",
        "art": "tripod",
    },
    "walkthrough": {
        "title": "The quick walkthrough",
        "hook": "Here’s how I ___ in three steps",
        "summary": "Start with a finished result and show the steps to get there.",
        "steps": ["Open on the finished result.", "Demonstrate the steps in order.", "Give viewers the setting or action to try."],
        "prompt": "Teach [one skill] in three short steps. Start with the finished result, show each step close up, and finish with the setting or action viewers can try.",
        "art": "editing",
    },
    "tool-demo": {
        "title": "One tool, one result",
        "hook": "This is what I use to ___",
        "summary": "Demonstrate one tool on a specific problem and show the output.",
        "steps": ["Name the job the tool helps with.", "Show the tool doing that job.", "Show the output and mention one tradeoff."],
        "prompt": "Pick one tool you use for [specific task]. Show the problem, demonstrate one feature, and end with what you made and one thing to know.",
        "art": "rig",
    },
}

RULES = {
    "before-after": re.compile(r"\bbefore\s*(?:[&+/→-]|and|vs\.?|to)\s*after\b|\bfrom this to this\b|\b(?:glow[ -]?up|makeover|transformation)\b", re.I),
    "three-ways": re.compile(r"\b(?:[3-5]|three|four|five)\s+(?:\w+\s+){0,2}(?:ways|methods|options|angles|shots|tips)\b|\b(?:i tested|i tried|comparing|comparison|head to head)\b|\bvs\.?\b", re.I),
    "mistake-fix": re.compile(r"\b(?:mistakes?|stop doing|you.re doing .* wrong|how to fix|common errors?|try this instead|avoid these)\b", re.I),
    "walkthrough": re.compile(r"\b(?:how to|tutorial|walk[- ]?through|step[- ]by[- ]step|beginner.s guide|here.s how)\b", re.I),
    "tool-demo": re.compile(r"\b(?:tool demo|gear demo|unboxing|i use this|i use .{1,36} to|this (?:tool|app|feature|lens|mic)|my (?:filming|editing|creator|camera|phone) setup|the gear i use)\b", re.I),
}


def format_match(video: dict) -> tuple[str | None, str | None]:
    transcript = (video.get("transcript") or "")[:650]
    for key, pattern in RULES.items():
        if pattern.search(transcript):
            return key, "Transcript"
        if pattern.search(video["caption"]):
            return key, "Caption"
    return None, None


def iso(stamp: int | None) -> str | None:
    return datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat().replace("+00:00", "Z") if stamp is not None else None


def velocity(rows: list[dict], now: int) -> float | None:
    observed = [row for row in rows if row["views"] is not None]
    if not observed or now - observed[0]["recorded_at"] > MAX_GAP:
        return None
    current = observed[0]
    older = [
        row for row in observed[1:]
        if MIN_GAP <= current["recorded_at"] - row["recorded_at"] <= MAX_GAP
    ]
    if not older:
        return None
    baseline = min(older, key=lambda row: abs(current["recorded_at"] - row["recorded_at"] - 12 * 3600))
    gained = current["views"] - baseline["views"]
    if gained < 0:
        return None
    return gained * 3600 / (current["recorded_at"] - baseline["recorded_at"])


def percentile(value: float, cohort: list[float]) -> float:
    return (sum(x < value for x in cohort) + 0.5 * sum(x == value for x in cohort)) / len(cohort)


def build_feed(videos: list[dict], snapshots: dict[str, list[dict]], now: int) -> dict:
    videos = [video for video in videos if now - WINDOW_DAYS * DAY <= video["posted_at"] <= now]
    matched = defaultdict(list)
    velocities_by_age = defaultdict(list)
    all_velocities = []
    all_share_rates = []
    tracked_creators = {video["creator"] for video in videos}

    for video in videos:
        observations = snapshots.get(video["id"], [])
        latest = observations[0] if observations else {}
        speed = velocity(observations, now)
        age = now - video["posted_at"]
        age_group = 0 if age < DAY else 1 if age < ADOPTION_WINDOW else 2
        if speed is not None:
            velocities_by_age[age_group].append(speed)
            all_velocities.append(speed)
        views, shares = latest.get("views"), latest.get("shares")
        share_rate = shares / views if shares is not None and views else None
        if share_rate is not None and views >= 100:
            all_share_rates.append(share_rate)
        key, evidence = format_match(video)
        if key:
            matched[key].append((video, latest, speed, age_group, share_rate, evidence))

    formats = []
    for key, group in matched.items():
        by_creator = {}
        for record in group:
            video, _, speed, _, _, _ = record
            if speed is None:
                continue
            existing = by_creator.get(video["creator"])
            if existing is None or speed > existing[2]:
                by_creator[video["creator"]] = record
        measured = sorted(by_creator.values(), key=lambda record: (-record[2], record[0]["id"]))
        if len(measured) < MIN_CREATORS:
            continue
        typical_speed = median(row[2] for row in measured)
        if typical_speed <= 0:
            continue

        velocity_percentiles = []
        share_rates = []
        for _, latest, speed, age_group, share_rate, _ in measured:
            age_cohort = velocities_by_age[age_group]
            velocity_percentiles.append(percentile(speed, age_cohort if len(age_cohort) >= 5 else all_velocities))
            if share_rate is not None and latest["views"] >= 100:
                share_rates.append(share_rate)
        momentum = median(velocity_percentiles)
        if momentum < 0.5:
            continue

        recent = {video["creator"] for video, *_ in group if video["posted_at"] >= now - ADOPTION_WINDOW}
        previous = {video["creator"] for video, *_ in group if now - 2 * ADOPTION_WINDOW <= video["posted_at"] < now - ADOPTION_WINDOW}
        new_creators = len(recent - previous)
        adoption = new_creators / len(recent | previous) if recent or previous else 0
        typical_shares = median(share_rates) if share_rates else None
        sharing = percentile(typical_shares, all_share_rates) if typical_shares is not None and all_share_rates else None
        weighted = 0.5 * momentum + 0.3 * adoption
        score = 100 * (weighted / 0.8 if sharing is None else weighted + 0.2 * sharing)

        formats.append({
            "id": key,
            **FORMATS[key],
            "score": round(score),
            "creators": len({video["creator"] for video, *_ in group}),
            "measuredCreators": len(measured),
            "videoCount": len(group),
            "viewsPerHour": round(typical_speed, 1),
            "newCreators": new_creators,
            "shareRate": typical_shares,
            "signals": {"momentum": round(momentum * 100), "adoption": round(adoption * 100),
                        "sharing": round(sharing * 100) if sharing is not None else None},
            "examples": [{
                "creator": "@" + video["creator"],
                "caption": video["caption"][:220],
                "url": video["url"],
                "evidence": evidence,
                "views": latest.get("views"),
                "viewsPerHour": round(speed, 1),
                "postedAt": iso(video["posted_at"]),
            } for video, latest, speed, _, _, evidence in measured[:3]],
        })
    formats.sort(key=lambda result: (-result["score"], -result["viewsPerHour"], result["id"]))
    return {"formats": formats[:5], "trackedVideos": len(videos), "trackedCreators": len(tracked_creators),
            "measuredVideos": len(all_velocities)}
