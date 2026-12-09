from urllib.parse import quote_plus

from .ranking import FORMATS

EXAMPLE_SEARCHES = {
    "before-after": ["Creator desk setup before and after", "CapCut color editing before and after", "Phone footage transformation"],
    "three-ways": ["Three ways to film b roll", "Phone microphone comparison", "Three camera angles for short videos"],
    "mistake-fix": ["Beginner phone filming mistakes", "Fix harsh video lighting", "CapCut editing mistakes and fixes"],
    "walkthrough": ["How to film overhead videos", "CapCut text tutorial", "Step by step phone video setup"],
    "tool-demo": ["Phone tripod demo", "Creator microphone test", "Phone editing app workflow"],
}
DEMO_METRICS = (
    ("before-after", 85, 8, 15, 2430, 6, 0.023, 92, 75, 82),
    ("three-ways", 79, 10, 18, 1860, 7, 0.019, 85, 70, 76),
    ("mistake-fix", 71, 7, 13, 1340, 4, 0.018, 78, 57, 72),
    ("walkthrough", 66, 9, 17, 1070, 5, 0.016, 73, 56, 64),
    ("tool-demo", 60, 6, 10, 860, 3, 0.014, 67, 50, 58),
)


def sample_formats() -> list[dict]:
    return [{
        "id": key,
        **FORMATS[key],
        "score": score,
        "creators": creators,
        "measuredCreators": creators,
        "videoCount": posts,
        "viewsPerHour": views,
        "newCreators": new_creators,
        "shareRate": share_rate,
        "signals": {"momentum": momentum, "adoption": adoption, "sharing": sharing},
        "examples": [{
            "creator": "TikTok search",
            "caption": topic,
            "url": "https://www.tiktok.com/search?q=" + quote_plus(topic),
        } for topic in EXAMPLE_SEARCHES[key]],
    } for key, score, creators, posts, views, new_creators, share_rate, momentum, adoption, sharing in DEMO_METRICS]
