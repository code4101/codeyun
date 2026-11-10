"""Focused pure-algorithm regression tests for mail time identity.

These tests only exercise in-memory OCR/Runtime value objects.  They never touch
a live Runtime, GUI, Kernel or external data directory.
"""

from __future__ import annotations

import pytest

from backend.core.fanxiu.runtime_gui.mail import (
    MailVisualObservation,
    align_mail_window,
    best_mail_time_relation,
    mail_runtime_time_key,
    mail_time_is_match,
    mail_time_relation,
)
from backend.core.fanxiu.runtime_gui.mail_window import (
    MailWindowAmbiguous,
    map_ordered_mail_window,
)

_DATE_OLD = "2026年08月30日23:59"
_DATE_NEW = "2026年09月13日23:59"


def _image121() -> dict:
    return {
        "width": 900,
        "height": 1600,
        "shapes": [
            {"kind": "shape", "title": "第1封", "x": 0, "y": 0.2, "w": 1, "h": 0.1},
            {"kind": "shape", "title": "第2封", "x": 0, "y": 0.31875, "w": 1, "h": 0.1},
            {"kind": "shape", "title": "邮件清单2", "x": 0, "y": 0.2, "w": 1, "h": 0.6},
        ],
    }


def _fragments(rows: list[tuple[str, str]]) -> list[dict]:
    """Build title/time OCR fragments for slots 0..3 on the 190px lattice."""

    centers = (400.0, 590.0, 780.0, 970.0)
    fragments: list[dict] = []
    for index, (title, time_text) in enumerate(rows):
        y = centers[index]
        if title:
            fragments.append({"text": title, "y": y})
        if time_text:
            fragments.append({"text": time_text, "y": y})
    return fragments


def _snapshot(items: list[dict]) -> dict:
    return {"complete": True, "decoded_count": len(items), "items": items}


def _item(index: int, title: str, time_text: str) -> dict:
    return {
        "runtime_index": index,
        "id": f"m{index}",
        "title": title,
        "create_time_text": time_text,
    }


# --------------------------------------------------------------------------- #
# Shared time helper
# --------------------------------------------------------------------------- #


def test_complete_date_conflict_is_never_downgraded_to_hhmm() -> None:
    assert mail_time_relation(_DATE_NEW, "202609132359") == "exact"
    assert mail_time_relation(_DATE_NEW, "202608302359") == "conflict"
    assert mail_time_is_match("conflict") is False


def test_only_hhmm_yields_a_restricted_weak_match() -> None:
    assert mail_time_relation("23:59", "202609132359") == "weak"
    assert mail_time_relation(_DATE_NEW, "2359") == "weak"
    assert mail_time_is_match("weak") is True


def test_full_date_conflict_outranks_a_date_less_weak_reading() -> None:
    relation = best_mail_time_relation(["23:59", _DATE_OLD], "202609132359")
    assert relation == "conflict"
    assert mail_time_is_match(relation) is False


def test_epoch_is_normalized_before_comparison() -> None:
    key = mail_runtime_time_key({"create_time_ms": 1_700_000_000_000})
    assert len(key) == 12 and key.isdigit()
    candidate = f"{key[0:4]}年{key[4:6]}月{key[6:8]}日{key[8:10]}:{key[10:12]}"
    assert mail_time_relation(candidate, key) == "exact"

    conflicting = key[:6] + ("01" if key[6:8] != "01" else "02") + key[8:]
    assert conflicting[-4:] == key[-4:]
    assert mail_time_relation(candidate, conflicting) == "conflict"


# --------------------------------------------------------------------------- #
# Shared align algorithm
# --------------------------------------------------------------------------- #


def test_align_selects_the_true_date_over_same_hhmm_title_twins() -> None:
    rows = [
        _item(index, "重名", _DATE_OLD if index < 4 else _DATE_NEW)
        for index in range(8)
    ]
    observations = [
        MailVisualObservation(slot, 0.0, ("重名",), (_DATE_NEW,))
        for slot in range(4)
    ]

    result = align_mail_window(rows, observations, visible_slots=range(4))

    assert result.status == "aligned"
    assert result.runtime_offset == 4
    assert [item["mail_id"] for item in result.mappings] == ["m4", "m5", "m6", "m7"]


def test_align_does_not_anchor_a_conflicting_date_on_a_strong_title() -> None:
    rows = [
        _item(0, "独有邮件", _DATE_OLD),
        _item(1, "占位邮件", "2026年09月20日10:00"),
    ]
    observations = [MailVisualObservation(0, 0.0, ("独有邮件",), (_DATE_NEW,))]

    result = align_mail_window(rows, observations, visible_slots=range(1))

    assert result.status != "aligned"
    assert result.runtime_offset is None
    assert all(item.anchor_count == 0 for item in result.hypotheses)


def test_align_keeps_true_duplicate_dates_ambiguous() -> None:
    rows = [_item(index, "重名", _DATE_NEW) for index in range(8)]
    observations = [
        MailVisualObservation(slot, 0.0, ("重名",), (_DATE_NEW,))
        for slot in range(4)
    ]

    result = align_mail_window(rows, observations, visible_slots=range(4))

    assert result.status == "ambiguous"
    assert result.runtime_offset is None


def test_align_hhmm_only_cannot_fabricate_a_unique_date_identity() -> None:
    rows = [
        _item(index, "重名", _DATE_OLD if index < 4 else _DATE_NEW)
        for index in range(8)
    ]
    observations = [
        MailVisualObservation(slot, 0.0, ("重名",), ("23:59",))
        for slot in range(4)
    ]

    result = align_mail_window(rows, observations, visible_slots=range(4))

    assert result.status == "ambiguous"
    assert result.runtime_offset is None


# --------------------------------------------------------------------------- #
# Ordered runtime window mapping (the observed failure branch)
# --------------------------------------------------------------------------- #


def test_ordered_mapping_picks_the_matching_full_date_over_hhmm_twins() -> None:
    rows = [
        _item(index, "重名", _DATE_OLD if index < 4 else _DATE_NEW)
        for index in range(8)
    ]
    fragments = _fragments([("重名", _DATE_NEW)] * 4)

    window = map_ordered_mail_window(
        _snapshot(rows),
        _image121(),
        fragments,
        previous_offset=0,
        known_top=False,
    )

    assert window["runtime_offset"] == 4
    assert [item["mail_id"] for item in window["mappings"]] == [
        "m4",
        "m5",
        "m6",
        "m7",
    ]


def test_ordered_mapping_hhmm_only_does_not_resolve_cross_date_twins() -> None:
    rows = [
        _item(index, "重名", _DATE_OLD if index < 4 else _DATE_NEW)
        for index in range(8)
    ]
    fragments = _fragments([("重名", "23:59")] * 4)

    with pytest.raises(MailWindowAmbiguous):
        map_ordered_mail_window(
            _snapshot(rows),
            _image121(),
            fragments,
            previous_offset=0,
            known_top=False,
        )


def test_ordered_mapping_true_duplicate_dates_stay_ambiguous() -> None:
    rows = [_item(index, "重名", _DATE_NEW) for index in range(8)]
    fragments = _fragments([("重名", _DATE_NEW)] * 4)

    with pytest.raises(MailWindowAmbiguous):
        map_ordered_mail_window(
            _snapshot(rows),
            _image121(),
            fragments,
            previous_offset=0,
            known_top=False,
        )


def test_ambiguous_mail_window_can_only_scroll_when_every_candidate_precedes_target() -> None:
    error = MailWindowAmbiguous(
        "同名同时间窗口", candidate_offsets=(74, 75, 76, 77), last_visible_slot=3,
    )
    assert error.scroll_boundary_before(92) == (74, 81)
    assert error.scroll_boundary_before(81) is None
    assert error.scroll_boundary_before(76) is None
    assert MailWindowAmbiguous("没有候选证据").scroll_boundary_before(92) is None


def test_ordered_mapping_recovers_scrolled_row_phase_from_recorded_date_baselines() -> None:
    image = _image121()
    for shape, y, h in zip(image["shapes"], (343.333, 533.333, 538.333), (131.667, 131.667, 656.667)):
        shape.update(y=y / 1600, h=h / 1600)
    image["shapes"] += [
        {"title": "邮件模板", "x": 0, "y": 300 / 1600, "w": 1, "h": 200 / 1600},
        {"title": "标题", "x": 0, "y": 365 / 1600, "w": 1, "h": 0},
        {"title": "时间", "x": 0, "y": 432.5 / 1600, "w": 1, "h": 0},
    ]
    rows = [_item(i, title, _DATE_NEW) for i, title in enumerate(
        ("旧活动", "未取之宝", "未取之宝", "未取之宝", "洞天福地联盟排行",
         "洞天福地个人排行", "万仙伐劫位面排行", "万仙伐劫个人排行")
    )]
    fragments = [{"text": _DATE_NEW, "y": 335, "h": 17}]
    for title, title_y, time_y in (
        ("未取之宝", 468.5, 535),
        ("洞天福地联盟排行", 660, 727),
        ("洞天福地个人排行", 852, 919),
        ("万仙伐劫位面排行", 1044.5, 1111),
    ):
        fragments.extend(({"text": title, "y": title_y}, {"text": _DATE_NEW, "y": time_y}))
    window = map_ordered_mail_window(
        _snapshot(rows), image, fragments, previous_offset=2, known_top=False,
    )
    assert window["runtime_offset"] == 3
    assert [m["mail_id"] for m in window["mappings"]] == ["m3", "m4", "m5", "m6"]
    assert window["click_geometry"].row_center_y(0) == pytest.approx(505, abs=3)


def test_ordered_mapping_top_branch_vetoes_conflicting_dates() -> None:
    rows = [
        _item(0, "独有邮件", _DATE_NEW),
        _item(1, "重名一", _DATE_OLD),
        _item(2, "重名二", _DATE_OLD),
        _item(3, "重名三", _DATE_OLD),
    ]
    fragments = _fragments(
        [
            ("", ""),
            ("重名一", _DATE_NEW),
            ("重名二", _DATE_NEW),
            ("重名三", _DATE_NEW),
        ]
    )

    with pytest.raises(RuntimeError):
        map_ordered_mail_window(
            _snapshot(rows),
            _image121(),
            fragments,
            previous_offset=-1,
            known_top=True,
        )
