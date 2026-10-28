"""岗位薪资规范化与画像匹配评分（纯函数，无 I/O）。"""
from __future__ import annotations

import re
from typing import Any

from .profile import JobProfile

WORK_TYPE_PATTERNS = {
    "full_time": re.compile(r"FULL[_ ]?TIME|全职", re.I),
    "part_time": re.compile(r"PART[_ ]?TIME|兼职", re.I),
    "remote": re.compile(r"TELECOMMUTE|REMOTE|远程|居家办公", re.I),
    "intern": re.compile(r"INTERN|实习", re.I),
}
_NUMBER_UNIT = r"(\d+(?:\.\d+)?)\s*([kK千万wW])?"
_SALARY_RE = re.compile(
    _NUMBER_UNIT + r"(?:\s*[-~至到]\s*" + _NUMBER_UNIT + r")?\s*(元|CNY|RMB|USD)?", re.I
)
_UNIT_FACTORS = {"K": 1000, "千": 1000, "万": 10000, "W": 10000}
_PERIODS = (
    (re.compile(r"/\s*(?:年|YEAR)|年薪", re.I), "year"),
    (re.compile(r"/\s*(?:月|MONTH)", re.I), "month"),
    (re.compile(r"/\s*(?:天|日|DAY)|元/天", re.I), "day"),
    (re.compile(r"/\s*(?:时|小时|HOUR)", re.I), "hour"),
    (re.compile(r"/\s*(?:周|WEEK)", re.I), "week"),
)


def parse_salary(text: str | None, *, default_currency: str | None = None) -> dict[str, Any]:
    """Parse a salary text into ``min``/``max``/``currency``/``period``/``months``.

    Only reliable patterns are parsed: ``20-30k·17薪``、``20k-30k``、``1.5-2万``、``1万-2万``、
    ``8千-1.2万``、``200-300元/天``、
    ``20000-30000 CNY/MONTH``. Anything else (``面议``、``20k-30`` with a unit on one
    side only, free text) yields ``None`` values;
    the original text is always kept separately by the caller. ``k``/``万`` without a
    period are treated as monthly, matching Chinese job-board convention.
    """
    result: dict[str, Any] = {"min": None, "max": None, "currency": None, "period": None, "months": None}
    if not text:
        return result
    match = _SALARY_RE.search(text)
    if not match:
        return result
    low_text, low_unit, high_text, high_unit, money = match.groups()
    if high_text and low_unit and not high_unit:
        return result  # "20k-30": the upper bound has no reliable unit
    low_factor = _UNIT_FACTORS.get((low_unit or high_unit or "").upper(), 1)
    high_factor = _UNIT_FACTORS.get((high_unit or "").upper(), low_factor) if high_text else low_factor
    factor = max(low_factor, high_factor)
    if factor == 1 and not money and not re.search(r"CNY|RMB|USD|元", text, re.I):
        return result
    low = float(low_text) * low_factor
    high_value = float(high_text) * high_factor if high_text else low
    if high_value < low:
        return result
    currency = "USD" if re.search(r"USD|\$", text, re.I) else (
        "CNY" if re.search(r"CNY|RMB|元|万|千", text, re.I) else default_currency
    )
    period = next((name for pattern, name in _PERIODS if pattern.search(text)), None)
    if period is None and factor > 1:
        period = "month"
    months = re.search(r"(\d{2})\s*薪", text)
    result.update(
        min=int(low), max=int(high_value), currency=currency, period=period,
        months=int(months.group(1)) if months else None,
    )
    return result


def detect_work_types(job: dict[str, Any]) -> list[str]:
    """Work types with explicit textual evidence (employment_type, title, description)."""
    text = " ".join(str(job.get(key) or "") for key in ("employment_type", "title", "description"))
    return [name for name, pattern in WORK_TYPE_PATTERNS.items() if pattern.search(text)]


def _contains(haystack: str, term: str) -> bool:
    return bool(term) and term.casefold() in haystack


def score_job(job: dict[str, Any], profile: JobProfile) -> dict[str, Any]:
    """Score one job (0–100) against the profile with per-dimension reasons.

    Returns ``{"score", "reasons", "unknown"}``. ``reasons`` items are
    ``{"kind", "term", "points"}``; ``unknown`` lists dimensions the profile cares about
    but the job has no evidence for (e.g. missing location), which never score.
    """
    weights = profile.scoring
    text = " ".join(
        str(job.get(key) or "") for key in ("title", "description", "requirements", "company")
    ).casefold()
    reasons: list[dict[str, Any]] = []
    unknown: list[str] = []
    for kind, terms, weight in (("skill", profile.skills, weights.skill), ("interest", profile.interests, weights.interest)):
        hits = [term for term in terms if _contains(text, term)][:3]
        reasons += [{"kind": kind, "term": term, "points": weight} for term in hits]
    for term in profile.exclude_terms:
        if _contains(text, term):
            reasons.append({"kind": "exclude", "term": term, "points": -weights.exclude_penalty})
    if profile.locations:
        location = str(job.get("location") or "").casefold()
        hit = next((term for term in profile.locations if _contains(location, term)), None)
        if not location:
            unknown.append("location")
        elif hit:
            reasons.append({"kind": "location", "term": hit, "points": weights.location})
    detected = detect_work_types(job)
    wanted = {name for name, enabled in profile.work_types.model_dump().items() if enabled}
    if not detected:
        unknown.append("work_type")
    else:
        hit = next((name for name in detected if name in wanted), None)
        if hit:
            reasons.append({"kind": "work_type", "term": hit, "points": weights.work_type})
    company = str(job.get("company") or "").casefold()
    if profile.watch_companies and not company:
        unknown.append("company")
    hit = next((term for term in profile.watch_companies if _contains(company, term)), None)
    if hit:
        reasons.append({"kind": "watched_company", "term": hit, "points": weights.watched_company})
    score = max(0, min(100, sum(int(item["points"]) for item in reasons)))
    return {"score": score, "reasons": reasons, "unknown": unknown}
