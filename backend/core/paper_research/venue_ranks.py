"""引用配色与摘要调度共用 venue-ranks.json，避免两端等级分歧。"""
import json
import re
from pathlib import Path

_POLICY = json.loads((Path(__file__).parent / "data" / "venue-ranks.json").read_text(encoding="utf-8"))
_RULES = [(item["group"], re.compile(item["pattern"], re.I)) for item in _POLICY["rules"]]
_EXCLUSIONS = [re.compile(pattern, re.I) for pattern in _POLICY["exclusions"]]


def venue_rank(venue: dict | str | None) -> str:
    """与阅读器一致：主会 A/B/C，网址、博客、非主会及未知来源为 unknown。"""
    if isinstance(venue, dict):
        if venue.get("workshop"):
            return "unknown"
        venue = venue.get("name")
    name = " ".join(str(venue or "").split())
    if not name or any(pattern.search(name) for pattern in _EXCLUSIONS):
        return "unknown"
    return next((group for group, pattern in _RULES if pattern.search(name)), "unknown")
