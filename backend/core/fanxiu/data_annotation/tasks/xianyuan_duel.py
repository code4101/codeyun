from __future__ import annotations

import itertools
import re
from typing import Any, Iterable

from backend.core.fanxiu.runtime_gui import (
    normalize_ocr_name,
    ocr_name_similarity,
)


def parse_xianyuan_duel_remaining(text: Any, *, maximum: int = 7) -> int | None:
    """Parse one count label; never guess away an extra OCR digit.

    The adjacent purchase '+' can contaminate a whole-frame OCR token (4+ ->
    41/44). Only a separately observed, bounded count is usable. A genuine
    multi-digit/out-of-budget reading remains rejected rather than truncated.
    """
    if type(maximum) is not int or maximum < 0:
        raise ValueError('次数上限必须为非负整数')
    compact = re.sub(r'\s+', '', str(text or ''))
    match = re.fullmatch(r'(?:(?:剩余挑战次数|挑战次数|剩余次数|次数)[:：]?)?(0|[1-9][0-9]*)\+?', compact)
    if match is None:
        return None
    value = int(match[1])
    if value > maximum:
        raise ValueError(f'次数{value}超出上限{maximum}')
    return value


def read_xianyuan_duel_remaining(context, payload=None):
    """Observe the annotated count crop first, without clicking or purchasing.

    Whole-frame OCR may join the nearby purchase control into the count. A
    recognized but invalid crop is retried as-is, never replaced by a guessed
    digit or an unrelated whole-frame token. Empty crops retain the bounded
    whole-frame fallback; both sources use the same strict parser and budget.
    """
    payload = payload or {}
    attempts = max(1, int(payload.get('remaining_ocr_attempts') or 6))
    padding = max(0, int(payload.get('remaining_ocr_padding') or 8))
    delay = max(0.2, float(payload.get('remaining_ocr_retry_seconds') or 1.0))
    maximum = max(0, int(payload.get('max_runs') or 7))
    last_text = ''
    rejected = None
    for attempt in range(attempts):
        numbers, last_text = context.ocr_numbers_in_shapes(308, ('次数',),
            padding=padding, crop=True, max_attempts=1)
        if not numbers:
            numbers, last_text = context.ocr_numbers_in_shapes(308, ('次数',),
                padding=padding, max_attempts=1)
        try:
            value = parse_xianyuan_duel_remaining(last_text, maximum=maximum)
        except ValueError:
            rejected = (numbers[0] if numbers else None, last_text)
        else:
            if value is not None:
                context.runner._log('detail', f'仙缘斗法：#308[次数] 剩余 {value}，OCR={last_text[:80]}')
                return value
        if attempt + 1 < attempts:
            yield from context.wait_action_settle(delay)
    if rejected is not None:
        value, text = rejected
        raise RuntimeError('仙缘斗法：#308[次数] OCR 超出单周期安全上限，'
            f'识别={value}、上限={maximum}、OCR={text[:120]}')
    raise RuntimeError(f'仙缘斗法：无法从 #308[次数] 识别剩余次数，最后 OCR={last_text[:120]}')


def normalize_xianyuan_duel_name(value: Any) -> str:
    """Compatibility alias for the shared OCR-name normalizer."""

    return normalize_ocr_name(value)

def xianyuan_duel_name_similarity(left: Any, right: Any) -> float:
    """Compatibility alias for the shared OCR-name edit similarity."""

    return ocr_name_similarity(left, right)


def map_xianyuan_duel_targets_to_slots(
    targets: Iterable[dict[str, Any]],
    ocr_names: Iterable[str],
    *,
    minimum_pair_score: float = 0.35,
    minimum_assignment_margin: float = 0.08,
) -> dict[str, Any]:
    """Map three Runtime targets onto the three UI slots by global fuzzy assignment.

    OCR names are the primary identity evidence.  If OCR is too weak, the
    verified UI score ordering is an explicit fallback; equal scores remain
    ambiguous instead of being resolved by Runtime array order or power.
    """

    target_list = [dict(item) for item in targets]
    name_list = [str(item or "") for item in ocr_names]
    if len(target_list) != 3 or len(name_list) != 3:
        raise ValueError("仙缘斗法目标映射要求恰好 3 个 Runtime 目标和 3 个姓名区域")

    assignments: list[tuple[float, float, tuple[int, ...], list[float]]] = []
    for permutation in itertools.permutations(range(3)):
        scores = [
            xianyuan_duel_name_similarity(name_list[slot], target_list[target_index].get("name"))
            for slot, target_index in enumerate(permutation)
        ]
        assignments.append((sum(scores), min(scores), permutation, scores))
    assignments.sort(key=lambda item: (item[0], item[1]), reverse=True)
    best = assignments[0]
    second_total = assignments[1][0]
    if best[0] > 0:
        mapped: list[dict[str, Any]] = []
        for slot, target_index in enumerate(best[2], start=1):
            item = dict(target_list[target_index])
            item.update(
                {
                    "ui_slot": slot,
                    "challenge_shape": f"挑战{slot}",
                    "ocr_name": name_list[slot - 1],
                    "name_similarity": best[3][slot - 1],
                }
            )
            mapped.append(item)
        return {
            "ok": True,
            "method": (
                "fuzzy_name_assignment"
                if best[1] >= float(minimum_pair_score)
                else "highest_name_similarity_fallback"
            ),
            "assignment_score": round(best[0], 6),
            "assignment_margin": round(best[0] - second_total, 6),
            "targets": mapped,
        }

    scores = [item.get("score") for item in target_list]
    if any(not isinstance(score, int) for score in scores) or len(set(scores)) != 3:
        return {
            "ok": False,
            "method": "ambiguous",
            "reason": "姓名 OCR 匹配置信不足且候选积分并列，无法可靠映射 UI",
            "assignment_score": round(best[0], 6),
            "assignment_margin": round(best[0] - second_total, 6),
            "targets": [],
        }
    ordered = sorted(target_list, key=lambda item: int(item["score"]), reverse=True)
    mapped = []
    for slot, item in enumerate(ordered, start=1):
        row = dict(item)
        row.update(
            {
                "ui_slot": slot,
                "challenge_shape": f"挑战{slot}",
                "ocr_name": name_list[slot - 1],
                "name_similarity": xianyuan_duel_name_similarity(name_list[slot - 1], item.get("name")),
            }
        )
        mapped.append(row)
    return {
        "ok": True,
        "method": "score_order_fallback",
        "assignment_score": round(best[0], 6),
        "assignment_margin": round(best[0] - second_total, 6),
        "targets": mapped,
    }


def choose_xianyuan_duel_target(
    targets: Iterable[dict[str, Any]],
    *,
    self_power: int,
    allow_unbeatable_fallback: bool = False,
) -> dict[str, Any] | None:
    """Choose a target with soft ally protection and an optional forced fallback."""

    target_list = [dict(item) for item in targets]
    beatable = [
        item
        for item in target_list
        if isinstance(item.get("team_power"), int)
        and 0 < int(item["team_power"]) < int(self_power)
    ]
    if not beatable:
        if not allow_unbeatable_fallback:
            return None
        valid = [
            item
            for item in target_list
            if isinstance(item.get("team_power"), int) and int(item["team_power"]) > 0
        ]
        if not valid:
            return None
        chosen = min(
            valid,
            key=lambda item: (
                int(item["team_power"]),
                item.get("camp") == "friendly",
                -int(item.get("score") or 0),
            ),
        )
        chosen["selection_group"] = "lowest_power_forced"
        return chosen
    non_friendly = [item for item in beatable if item.get("camp") == "non_friendly"]
    pool = non_friendly or beatable
    chosen = max(pool, key=lambda item: int(item.get("score") or 0))
    chosen["selection_group"] = "non_friendly" if non_friendly else "friendly_fallback"
    return chosen


def xianyuan_duel_dynamic_signature(facts: dict[str, Any]) -> tuple[Any, ...]:
    """Return only the round-changing facts; stable self power is excluded."""

    targets = tuple(
        (
            item.get("target_id"),
            str(item.get("name") or ""),
            item.get("score"),
            item.get("team_power"),
        )
        for item in facts.get("targets") or []
        if isinstance(item, dict)
    )
    return (
        facts.get("remaining_challenges"),
        facts.get("remaining_refreshes"),
        facts.get("rank"),
        targets,
    )


def xianyuan_duel_runtime_facts_advanced(
    previous: dict[str, Any],
    current: dict[str, Any],
) -> bool:
    return xianyuan_duel_dynamic_signature(current) != xianyuan_duel_dynamic_signature(previous)
