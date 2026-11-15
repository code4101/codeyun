from __future__ import annotations
from datetime import date, datetime
import threading
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.core.fanxiu.activity.ranking_lifecycle import (
    BEAST_ABYSS_AUTO_CLEAR_KIND,
    BEAST_ABYSS_FORMAL_KIND,
    BEAST_ABYSS_INITIALIZATION_KIND,
    BEAST_ABYSS_MANUAL_CLEAR_KIND,
    DAILY_RECONCILE_KIND,
    EXCHANGE_TAIL_KIND,
    MAGIC_INITIALIZATION_KIND,
    MAGIC_ACTIVE_KIND,
    MAGIC_FORMAL_KIND,
    MAGIC_MAIL_KIND,
    RANKING_CAPABILITY_STATUS,
    RANKING_TASK_REWARDS_KIND,
    RESOURCE_FREE_GIFT_KIND,
    TIANDI_YIJU_ACTIVE_KIND,
    XIANMENG_ACTIVE_KIND,
    XUTIAN_ACTIVE_KIND,
    XUTIAN_OPEN_COLLECTION_KIND,
    RankingActivityIdentity,
    RankingOccurrence,
    checkpoints_for_occurrence,
    discover_ranking_occurrences,
    due_ranking_checkpoints,
    next_ranking_lifecycle_time,
    occurrence_exchange_tail_window_contains,
    ranking_checkpoint_is_production,
)
from backend.core.fanxiu.activity.ranking_lifecycle_store import (
    completed_ranking_checkpoint_keys,
    record_ranking_checkpoint_result,
)
from backend.core.fanxiu.data_annotation.tasks import ranking_lifecycle as lifecycle_task


TZ = ZoneInfo("Asia/Shanghai")


def test_merchant_identity_is_distinct_from_lingzhuang_and_schedules_only_native_trade():
    raw = {"id": 8044501400004, "activityId": 8044501, "baseId": 8044501,
           "activityType": 112, "name": "商盟争霸", "identityComplete": True,
           "startTime": 1791856800000, "endTime": 1791900000000,
           "prepareEndTime": 1791752400000, "closePanelTime": 1791993539000,
           "serverCount": 8}
    occurrences = discover_ranking_occurrences({"items": [raw]})
    assert len(occurrences) == 1
    assert occurrences[0].activity_type == "celebration-trade"
    assert occurrences[0].family == "gameplay_rank"
    checkpoints = checkpoints_for_occurrence(occurrences[0], business_day=date(2026, 10, 13))
    assert [c.checkpoint_kind for c in checkpoints] == ['celebration_trade_2045', 'celebration_trade_2145']
    assert checkpoints_for_occurrence(occurrences[0], business_day=date(2026, 10, 14)) == ()


def test_yunmeng_tail_uses_exact_end_and_does_not_repeat_next_day():
    occurrence = RankingOccurrence(
        activity_type="yunmeng-trial", family="gameplay_rank",
        runtime_id="4210001400004", activity_id=4210001, cross_count=4,
        prepare_at=datetime(2026, 10, 12, 10, tzinfo=TZ),
        start_at=datetime(2026, 10, 12, 10, tzinfo=TZ),
        end_at=datetime(2026, 10, 12, 22, tzinfo=TZ),
        close_at=datetime(2026, 10, 13, 23, 58, 59, tzinfo=TZ),
    )
    rows = checkpoints_for_occurrence(occurrence, business_day=date(2026, 10, 12))
    tail = next(row for row in rows if row.checkpoint_kind == EXCHANGE_TAIL_KIND)
    assert tail.due_at == datetime(2026, 10, 12, 22, 1, tzinfo=TZ)
    before = due_ranking_checkpoints([occurrence], now=datetime(2026, 10, 12, 22, tzinfo=TZ), production_only=True)
    assert tail.key not in {row.key for row in before}
    after = due_ranking_checkpoints([occurrence], now=tail.due_at, production_only=True)
    assert tail.key in {row.key for row in after}
    replay = due_ranking_checkpoints([occurrence], now=datetime(2026, 10, 13, 0, 30, tzinfo=TZ), completed_keys=[tail.key], production_only=True)
    assert tail.key not in {row.key for row in replay}


def test_tiandi_yiju_capability_status_matches_production_assembly() -> None:
    assert RANKING_CAPABILITY_STATUS["tiandi-yiju"] == (
        "implemented_active_and_idempotent_exchange_tail"
    )


def test_shequn_lingchong_only_registers_the_occurrence_before_collection() -> None:
    assert RANKING_CAPABILITY_STATUS["shequn-lingchong"] == "observed_unhandled"


@pytest.mark.parametrize('cross_count', [1, 8])
def test_production_magic_wakes_at_1900_after_collection(cross_count) -> None:
    magic = RankingOccurrence(
        activity_type="magic-invasion",
        family="gameplay_rank",
        runtime_id="8070001400004",
        activity_id=8070001,
        start_at=datetime(2026, 8, 22, 0, 0, tzinfo=TZ),
        end_at=datetime(2026, 8, 22, 22, 0, tzinfo=TZ),
        prepare_at=datetime(2026, 8, 22, 0, 0, tzinfo=TZ),
        close_at=datetime(2026, 8, 23, 23, 59, 59, tzinfo=TZ),
        cross_count=cross_count,
    )

    catalog_due = due_ranking_checkpoints(
        (magic,), now=datetime(2026, 8, 22, 19, 0, tzinfo=TZ)
    )
    production_due = due_ranking_checkpoints(
        (magic,),
        now=datetime(2026, 8, 22, 19, 0, tzinfo=TZ),
        production_only=True,
    )

    assert {item.checkpoint_kind for item in catalog_due} >= {
        MAGIC_INITIALIZATION_KIND,
        MAGIC_MAIL_KIND,
        MAGIC_ACTIVE_KIND,
    }
    assert [item.checkpoint_kind for item in production_due] == [
        MAGIC_INITIALIZATION_KIND,
        MAGIC_ACTIVE_KIND,
    ]
    assert {
        item.checkpoint_kind
        for item in catalog_due
        if ranking_checkpoint_is_production(item)
    } == {MAGIC_INITIALIZATION_KIND, MAGIC_ACTIVE_KIND}
    initialized = {item.key for item in production_due
                   if item.checkpoint_kind == MAGIC_INITIALIZATION_KIND}
    assert next_ranking_lifecycle_time(
        (magic,), now=datetime(2026, 8, 22, 11, 15, tzinfo=TZ),
        completed_keys=initialized, production_only=True,
    ) == datetime(2026, 8, 22, 19, 0, tzinfo=TZ)
    assert [item.checkpoint_kind for item in due_ranking_checkpoints(
        (magic,), now=datetime(2026, 8, 22, 19, 12, tzinfo=TZ),
        completed_keys=initialized, production_only=True,
    )] == [MAGIC_ACTIVE_KIND, MAGIC_FORMAL_KIND]
    # Completing 19:00 cannot hide the independent formal reward progression.
    remaining = due_ranking_checkpoints(
        (magic,), now=datetime(2026, 8, 22, 19, 12, tzinfo=TZ),
        completed_keys={item.key for item in production_due}, production_only=True,
    )
    assert [item.checkpoint_kind for item in remaining] == [MAGIC_FORMAL_KIND]


def test_xianmeng_active_is_production_and_retry_drives_next_time() -> None:
    occurrence = RankingOccurrence(
        activity_type="xianmeng-competition",
        family="gameplay_rank",
        runtime_id="xianmeng-1",
        activity_id=28000,
        start_at=datetime(2026, 9, 20, 0, 0, tzinfo=TZ),
        end_at=datetime(2026, 9, 20, 22, 0, tzinfo=TZ),
        prepare_at=datetime(2026, 9, 20, 0, 0, tzinfo=TZ),
        close_at=datetime(2026, 9, 20, 22, 0, tzinfo=TZ),
        cross_count=1,
    )
    now = datetime(2026, 9, 20, 10, 0, tzinfo=TZ)

    catalog_due = due_ranking_checkpoints((occurrence,), now=now)
    production_due = due_ranking_checkpoints(
        (occurrence,), now=now, production_only=True
    )

    assert {item.checkpoint_kind for item in catalog_due} == {
        DAILY_RECONCILE_KIND,
        XIANMENG_ACTIVE_KIND,
    }
    assert [item.checkpoint_kind for item in production_due] == [XIANMENG_ACTIVE_KIND]
    assert ranking_checkpoint_is_production(production_due[0]) is True

    retry_at = datetime(2026, 9, 20, 10, 44, tzinfo=TZ)
    assert next_ranking_lifecycle_time(
        (occurrence,),
        now=now,
        retry_times=[retry_at],
        production_only=True,
    ) == retry_at


RESOURCE_RANK_ACTIVITY_ID_CASES = (
    *((value, "lingzhuang-huadao") for value in (
        1044501, 1044301, 2044301, 4044301, 1044311,
        8044301, 16044301, 32044301,
    )),
    *((value, "yaochi-flower-festival") for value in (
        1042801, 2042801, 4042801, 1042811,
        8042801, 16042801, 32042801,
    )),
    *((value, "yuanding-sansheng") for value in (
        16045101, 32045101, 64045101,
    )),
    *((value, "lingchong-jingwu") for value in (
        1042001, 1042901, 2042901, 4042901, 1042911,
        8042901, 16042901, 32042901,
    )),
    *((value, "shequn-lingchong") for value in (
        2043501, 4043501, 8043501, 16043501,
    )),
    *((value, "lianti-faxiang") for value in (
        1041701, 1043001, 2043001, 4043001, 1043011,
        8043001, 16043001, 32043001,
    )),
    *((value, "dandao-wending") for value in (
        1041401, 1043101, 2043101, 4043101, 1043111,
        8043101, 16043101, 32043101,
    )),
)


def _ms(value: str) -> int:
    return int(datetime.fromisoformat(value).timestamp() * 1000)


def _schedule() -> dict:
    return {
        "items": [
            {
                "class": "MagicInvadeActivityVO",
                "id": 1070011400004,
                "activityId": 1070011,
                "serverCount": 1,
                "prepareEndTime": _ms("2026-08-20T00:00:00+08:00"),
                "startTime": _ms("2026-08-21T10:00:00+08:00"),
                "endTime": _ms("2026-08-21T22:00:00+08:00"),
                "closePanelTime": _ms("2026-08-22T23:59:59+08:00"),
            },
            {
                "class": "MagicInvadeActivityVO",
                "id": 8070001400004,
                "activityId": 8070001,
                "serverCount": 8,
                "prepareEndTime": _ms("2026-08-21T00:00:00+08:00"),
                "startTime": _ms("2026-08-22T10:00:00+08:00"),
                "endTime": _ms("2026-08-22T22:00:00+08:00"),
                "closePanelTime": _ms("2026-08-23T23:59:59+08:00"),
            },
            {
                "class": "ResourceActivityVO",
                "id": 9001,
                "activityId": 9002,
                "serverCount": 8,
                "prepareEndTime": _ms("2026-08-21T00:00:00+08:00"),
                "startTime": _ms("2026-08-22T10:00:00+08:00"),
                "endTime": _ms("2026-08-24T22:00:00+08:00"),
                "closePanelTime": _ms("2026-08-25T23:59:59+08:00"),
            },
            {"class": "UnknownActivityVO", "id": 1},
        ],
    }


IDENTITIES = (
    RankingActivityIdentity(
        "magic-invasion", "gameplay_rank", ("MagicInvadeActivityVO",)
    ),
    RankingActivityIdentity(
        "resource-example", "resource_rank", ("ResourceActivityVO",)
    ),
)


def test_discovery_preserves_multiple_previous_current_and_resource_occurrences() -> None:
    rows = discover_ranking_occurrences(_schedule(), identities=IDENTITIES)

    assert [(row.activity_type, row.runtime_id) for row in rows] == [
        ("magic-invasion", "1070011400004"),
        ("magic-invasion", "8070001400004"),
        ("resource-example", "9001"),
    ]
    assert len({row.instance_key for row in rows}) == 3
    assert rows[0].cross_count == 1
    assert rows[1].cross_count == 8


def test_discovery_uses_normalized_stable_activity_type_without_raw_vo_class() -> None:
    schedule = _schedule()
    magic = dict(schedule["items"][1])
    magic.pop("class")
    magic["activityType"] = 7
    identity = RankingActivityIdentity(
        "magic-invasion",
        "gameplay_rank",
        ("MagicInvadeActivityVO",),
        runtime_activity_types=(7,),
    )

    rows = discover_ranking_occurrences({"items": [magic]}, identities=(identity,))

    assert len(rows) == 1
    assert rows[0].runtime_id == "8070001400004"


@pytest.mark.parametrize(
    ("activity_id", "activity_type", "base_id"),
    ((8090001, 9, 90000), (8090002, 13, 90001), (8090004, 17, 90002),
     (16090001, 9, 90000), (16090002, 13, 90001), (16090004, 17, 90002)),
)
def test_discovery_uses_stable_tiandi_yiju_runtime_identity(
    activity_id: int,
    activity_type: int,
    base_id: int,
) -> None:
    rows = discover_ranking_occurrences({
        "items": [{
            "id": activity_id * 100000 + 4,
            "activityId": activity_id,
            "activityType": activity_type,
            "baseId": base_id,
            "name": "天地弈局",
            "identityComplete": True,
            "serverCount": 8,
            "prepareEndTime": _ms("2026-08-27T00:00:00+08:00"),
            "startTime": _ms("2026-08-28T10:00:00+08:00"),
            "endTime": _ms("2026-08-28T22:00:00+08:00"),
            "closePanelTime": _ms("2026-08-29T23:59:59+08:00"),
        }]
    })

    if base_id == 90001:
        # A schedule child shares the authoritative name with its parent;
        # it must never reach the shop seeder as an independent occurrence.
        assert rows == ()
        return
    assert len(rows) == 1
    assert rows[0].activity_type == "tiandi-yiju"
    assert rows[0].activity_id == activity_id


def test_shengxian_shared_runtime_type_is_not_a_tiandi_board() -> None:
    # Live normalized schedule, 2026-09-29: type 17 is not gameplay identity.
    rows = discover_ranking_occurrences({"items": [{
        "id": 16010001400049, "activityId": 16010001,
        "activityType": 17, "baseId": 10000, "name": "升仙会",
        "identityComplete": True, "serverCount": 16,
        "startTime": 1790647200000, "endTime": 1790692500000,
        "prepareEndTime": 1790629200000, "closePanelTime": 1790697539000,
    }]})
    assert len(rows) == 1
    occurrence = rows[0]
    assert occurrence.activity_type == "shengxian-hui"
    assert occurrence.family == "gameplay_rank"
    from backend.core.fanxiu.activity.ranking_lifecycle import (
        RANKING_CAPABILITY_STATUS,
        occurrence_has_exchange_shop,
        ranking_checkpoint_is_production,
    )

    assert RANKING_CAPABILITY_STATUS[occurrence.activity_type] == "implemented_peak_final_qualifier_still_rnd"
    assert not occurrence_has_exchange_shop(occurrence)
    checkpoints = checkpoints_for_occurrence(
        occurrence, business_day=occurrence.start_at.date()
    )
    assert all(item.checkpoint_kind != EXCHANGE_TAIL_KIND for item in checkpoints)
    assert len(checkpoints) == 1
    checkpoint = checkpoints[0]
    assert checkpoint.checkpoint_kind == 'shengxian_peak_final_2330'
    assert checkpoint.due_at == datetime(2026, 9, 29, 23, 30, tzinfo=TZ)
    assert ranking_checkpoint_is_production(checkpoint)
    assert due_ranking_checkpoints(rows, now=datetime(2026, 9, 29, 23, 29, tzinfo=TZ), production_only=True) == ()
    assert due_ranking_checkpoints(rows, now=checkpoint.due_at, production_only=True) == (checkpoint,)
    assert due_ranking_checkpoints(rows, now=checkpoint.due_at, completed_keys=[checkpoint.key], production_only=True) == ()
    assert due_ranking_checkpoints(rows, now=datetime(2026, 9, 30, 0, 1, tzinfo=TZ), production_only=True) == ()
    from dataclasses import replace
    child = replace(occurrence, base_id=10001, activity_id=101016)
    assert checkpoints_for_occurrence(child, business_day=occurrence.end_at.date()) == ()
    early_close = replace(occurrence, close_at=datetime(2026, 9, 29, 23, 0, tzinfo=TZ))
    assert checkpoints_for_occurrence(early_close, business_day=occurrence.end_at.date())[0].due_at == datetime(2026, 9, 29, 22, 55, tzinfo=TZ)


def test_tiandi_yiju_checkpoint_only_targets_real_board_occurrences() -> None:
    def occurrence(activity_id: int) -> RankingOccurrence:
        return RankingOccurrence(
            activity_type="tiandi-yiju",
            family="gameplay_rank",
            runtime_id=f"runtime-{activity_id}",
            activity_id=activity_id,
            start_at=datetime(2026, 8, 28, 10, tzinfo=TZ),
            end_at=datetime(2026, 8, 28, 22, tzinfo=TZ),
            prepare_at=datetime(2026, 8, 27, 0, tzinfo=TZ),
            close_at=datetime(2026, 8, 29, 23, 59, 59, tzinfo=TZ),
            cross_count=8,
        )

    board = checkpoints_for_occurrence(
        occurrence(8090004), business_day=datetime(2026, 8, 28, tzinfo=TZ).date()
    )
    group_selection = checkpoints_for_occurrence(
        occurrence(8090002), business_day=datetime(2026, 8, 28, tzinfo=TZ).date()
    )

    assert TIANDI_YIJU_ACTIVE_KIND in {item.checkpoint_kind for item in board}
    assert TIANDI_YIJU_ACTIVE_KIND not in {
        item.checkpoint_kind for item in group_selection
    }


def test_tiandi_yiju_active_checkpoint_catches_up_only_while_board_is_open() -> None:
    occurrence = RankingOccurrence(
        activity_type="tiandi-yiju",
        family="gameplay_rank",
        runtime_id="8090001400004",
        activity_id=8090001,
        start_at=datetime(2026, 8, 27, 10, tzinfo=TZ),
        end_at=datetime(2026, 8, 27, 22, tzinfo=TZ),
        prepare_at=datetime(2026, 8, 27, 0, tzinfo=TZ),
        close_at=datetime(2026, 8, 30, 23, 59, 59, tzinfo=TZ),
        cross_count=1,
    )

    active = due_ranking_checkpoints(
        (occurrence,), now=datetime(2026, 8, 27, 15, tzinfo=TZ)
    )
    expired = due_ranking_checkpoints(
        (occurrence,), now=datetime(2026, 8, 27, 22, 1, tzinfo=TZ)
    )

    assert TIANDI_YIJU_ACTIVE_KIND in {item.checkpoint_kind for item in active}
    assert TIANDI_YIJU_ACTIVE_KIND not in {item.checkpoint_kind for item in expired}


def test_tiandi_yiju_exchange_tail_is_due_during_post_end_grace_period() -> None:
    occurrence = RankingOccurrence(
        activity_type="tiandi-yiju",
        family="gameplay_rank",
        runtime_id="8090001400004",
        activity_id=8090001,
        start_at=datetime(2026, 8, 27, 10, tzinfo=TZ),
        end_at=datetime(2026, 8, 27, 22, tzinfo=TZ),
        prepare_at=datetime(2026, 8, 26, 10, tzinfo=TZ),
        close_at=datetime(2026, 8, 30, 23, 59, 59, tzinfo=TZ),
        cross_count=1,
    )

    due = due_ranking_checkpoints(
        (occurrence,), now=datetime(2026, 8, 28, 0, 31, tzinfo=TZ)
    )

    assert EXCHANGE_TAIL_KIND in {item.checkpoint_kind for item in due}


@pytest.mark.parametrize(
    ("activity_type", "activity_id"),
    (("beast-abyss", 8150001), ("xutian-palace", 8080001)),
)
def test_registered_shop_owns_tail_capability_inside_runtime_grace_window(
    activity_type: str,
    activity_id: int,
) -> None:
    occurrence = RankingOccurrence(
        activity_type=activity_type,
        family="gameplay_rank",
        runtime_id=f"runtime-{activity_type}",
        activity_id=activity_id,
        start_at=datetime(2026, 9, 2, 10, tzinfo=TZ),
        end_at=datetime(2026, 9, 3, 22, tzinfo=TZ),
        prepare_at=datetime(2026, 9, 2, 0, tzinfo=TZ),
        close_at=datetime(2026, 9, 4, 23, 58, 59, tzinfo=TZ),
        cross_count=8,
    )

    rows = checkpoints_for_occurrence(
        occurrence,
        business_day=datetime(2026, 9, 4, tzinfo=TZ).date(),
    )

    tail = next(item for item in rows if item.checkpoint_kind == EXCHANGE_TAIL_KIND)
    assert tail.due_at == datetime(2026, 9, 4, 0, 10, tzinfo=TZ)


def test_magic_exchange_tail_runs_before_runtime_closing_minute_at_0030() -> None:
    occurrence = RankingOccurrence(
        activity_type="magic-invasion",
        family="gameplay_rank",
        runtime_id="8070001400008",
        activity_id=8070001,
        start_at=datetime(2026, 9, 4, 19, 0, tzinfo=TZ),
        end_at=datetime(2026, 9, 5, 21, 59, 59, tzinfo=TZ),
        prepare_at=datetime(2026, 9, 4, 19, 0, tzinfo=TZ),
        close_at=datetime(2026, 9, 6, 0, 30, tzinfo=TZ),
        cross_count=8,
    )

    due = due_ranking_checkpoints(
        (occurrence,),
        now=datetime(2026, 9, 6, 0, 25, tzinfo=TZ),
        production_only=True,
    )

    tail = [item for item in due if item.checkpoint_kind == EXCHANGE_TAIL_KIND]
    assert len(tail) == 1
    assert tail[0].runtime_id == occurrence.runtime_id
    assert tail[0].instance_key == occurrence.instance_key
    assert tail[0].due_at == datetime(2026, 9, 6, 0, 10, tzinfo=TZ)
    assert next_ranking_lifecycle_time(
        (occurrence,),
        now=datetime(2026, 9, 6, 0, 9, 59, tzinfo=TZ),
        production_only=True,
    ) == datetime(2026, 9, 6, 0, 10, tzinfo=TZ)
    assert occurrence_exchange_tail_window_contains(
        occurrence,
        datetime(2026, 9, 6, 0, 30, 59, 999999, tzinfo=TZ),
    )
    assert not occurrence_exchange_tail_window_contains(
        occurrence,
        datetime(2026, 9, 6, 0, 31, tzinfo=TZ),
    )

    completed = {tail[0].key}
    assert EXCHANGE_TAIL_KIND not in {
        item.checkpoint_kind
        for item in due_ranking_checkpoints(
            (occurrence,),
            now=datetime(2026, 9, 6, 0, 30, 30, tzinfo=TZ),
            completed_keys=completed,
            production_only=True,
        )
    }


def test_activity_without_registered_shop_never_gets_exchange_tail() -> None:
    occurrence = RankingOccurrence(
        activity_type="dandao-wending",
        family="resource_rank",
        runtime_id="runtime-dandao",
        activity_id=1043111,
        start_at=datetime(2026, 9, 2, 10, tzinfo=TZ),
        end_at=datetime(2026, 9, 3, 22, tzinfo=TZ),
        prepare_at=datetime(2026, 9, 2, 0, tzinfo=TZ),
        close_at=datetime(2026, 9, 4, 23, 58, 59, tzinfo=TZ),
        cross_count=1,
    )

    rows = checkpoints_for_occurrence(
        occurrence,
        business_day=datetime(2026, 9, 4, tzinfo=TZ).date(),
    )

    assert EXCHANGE_TAIL_KIND not in {item.checkpoint_kind for item in rows}


def test_shop_tail_moves_before_an_early_runtime_close() -> None:
    occurrence = RankingOccurrence(
        activity_type="xutian-palace",
        family="gameplay_rank",
        runtime_id="runtime-xutian",
        activity_id=8080001,
        start_at=datetime(2026, 9, 2, 10, tzinfo=TZ),
        end_at=datetime(2026, 9, 3, 22, tzinfo=TZ),
        prepare_at=datetime(2026, 9, 2, 0, tzinfo=TZ),
        close_at=datetime(2026, 9, 4, 0, 15, tzinfo=TZ),
        cross_count=8,
    )

    rows = checkpoints_for_occurrence(
        occurrence,
        business_day=datetime(2026, 9, 4, tzinfo=TZ).date(),
    )

    tail = next(item for item in rows if item.checkpoint_kind == EXCHANGE_TAIL_KIND)
    assert tail.due_at == datetime(2026, 9, 4, 0, 10, tzinfo=TZ)


def test_shop_capability_does_not_invent_tail_without_five_minute_window() -> None:
    occurrence = RankingOccurrence(
        activity_type="xutian-palace",
        family="gameplay_rank",
        runtime_id="runtime-xutian",
        activity_id=8080001,
        start_at=datetime(2026, 9, 2, 10, tzinfo=TZ),
        end_at=datetime(2026, 9, 3, 22, tzinfo=TZ),
        prepare_at=datetime(2026, 9, 2, 0, tzinfo=TZ),
        close_at=datetime(2026, 9, 3, 22, 5, tzinfo=TZ),
        cross_count=8,
    )

    rows = checkpoints_for_occurrence(
        occurrence,
        business_day=datetime(2026, 9, 3, tzinfo=TZ).date(),
    )

    assert EXCHANGE_TAIL_KIND not in {item.checkpoint_kind for item in rows}


def test_tiandi_yiju_exchange_tail_dispatches_the_idempotent_executor(monkeypatch) -> None:
    from backend.core.fanxiu.data_annotation.tasks import tiandi_yiju_tail

    occurrence = RankingOccurrence(
        activity_type="tiandi-yiju",
        family="gameplay_rank",
        runtime_id="8090001400004",
        activity_id=8090001,
        start_at=datetime(2026, 8, 27, 10, tzinfo=TZ),
        end_at=datetime(2026, 8, 27, 22, tzinfo=TZ),
        prepare_at=datetime(2026, 8, 26, 10, tzinfo=TZ),
        close_at=datetime(2026, 8, 30, 23, 59, 59, tzinfo=TZ),
        cross_count=1,
    )
    calls = []

    def execute(*args, **kwargs):
        calls.append((args, kwargs))
        if False:
            yield None
        return {"status": "completed", "purchases": []}

    monkeypatch.setattr(
        tiandi_yiju_tail,
        "execute_tiandi_yiju_exchange_tail_checkpoint",
        execute,
    )
    generator = lifecycle_task._execute_exchange_tail_checkpoint(
        object(), {}, {}, threading.Event(), occurrence=occurrence
    )

    with pytest.raises(StopIteration) as stopped:
        next(generator)

    result = stopped.value.value
    assert result == {"status": "completed", "purchases": []}
    assert calls[0][1]["occurrence"] == occurrence


def test_tiandi_yiju_group_selection_never_gets_exchange_tail() -> None:
    occurrence = RankingOccurrence(
        activity_type="tiandi-yiju",
        family="gameplay_rank",
        runtime_id="8090002400004",
        activity_id=8090002,
        start_at=datetime(2026, 8, 28, 10, tzinfo=TZ),
        end_at=datetime(2026, 8, 29, 22, tzinfo=TZ),
        prepare_at=datetime(2026, 8, 27, 10, tzinfo=TZ),
        close_at=datetime(2026, 8, 30, 23, 59, 59, tzinfo=TZ),
        cross_count=8,
    )

    rows = checkpoints_for_occurrence(
        occurrence, business_day=datetime(2026, 8, 30, tzinfo=TZ).date()
    )

    assert EXCHANGE_TAIL_KIND not in {item.checkpoint_kind for item in rows}


@pytest.mark.parametrize(
    ("activity_id", "expected_type"),
    RESOURCE_RANK_ACTIVITY_ID_CASES,
)
def test_discovery_covers_retained_resource_rank_variants_without_vo_class(
    activity_id: int,
    expected_type: str,
) -> None:
    schedule = {
        "items": [
            {
                "id": activity_id * 100000 + 4,
                "activityId": activity_id,
                "activityType": 12,
                "serverCount": 32,
                "prepareEndTime": _ms("2026-08-31T00:00:00+08:00"),
                "startTime": _ms("2026-09-01T10:00:00+08:00"),
                "endTime": _ms("2026-09-02T22:00:00+08:00"),
                "closePanelTime": _ms("2026-09-03T23:59:59+08:00"),
            }
        ]
    }

    occurrences = discover_ranking_occurrences(schedule)

    assert len(occurrences) == 1
    assert occurrences[0].activity_type == expected_type


def test_exact_activity_id_wins_over_shared_legacy_vo_class() -> None:
    schedule = {
        "items": [
            {
                "class": "CrossRankActivityVO",
                "id": 16044301000004,
                "activityId": 16044301,
                "activityType": 12,
                "serverCount": 16,
                "prepareEndTime": _ms("2026-08-31T00:00:00+08:00"),
                "startTime": _ms("2026-09-01T10:00:00+08:00"),
                "endTime": _ms("2026-09-02T22:00:00+08:00"),
                "closePanelTime": _ms("2026-09-03T23:59:59+08:00"),
            }
        ]
    }

    occurrences = discover_ranking_occurrences(schedule)

    assert len(occurrences) == 1
    assert occurrences[0].activity_type == "lingzhuang-huadao"


def test_0030_collects_previous_tail_today_start_resource_and_missed_days() -> None:
    rows = discover_ranking_occurrences(_schedule(), identities=IDENTITIES)
    due = due_ranking_checkpoints(
        rows,
        now=datetime(2026, 8, 22, 0, 30, tzinfo=TZ),
    )

    assert len(due) == 4
    assert {item.checkpoint_kind for item in due} == {
        DAILY_RECONCILE_KIND,
        EXCHANGE_TAIL_KIND,
        MAGIC_INITIALIZATION_KIND,
    }
    assert {item.runtime_id for item in due} == {
        "1070011400004",
        "9001",
    }
    assert {
        (item.runtime_id, item.checkpoint_kind, item.business_date)
        for item in due
    } == {
        ("1070011400004", MAGIC_INITIALIZATION_KIND, "2026-08-21"),
        ("1070011400004", EXCHANGE_TAIL_KIND, "2026-08-22"),
        ("9001", DAILY_RECONCILE_KIND, "2026-08-21"),
        ("9001", DAILY_RECONCILE_KIND, "2026-08-22"),
    }
    tails = [item for item in due if item.checkpoint_kind == EXCHANGE_TAIL_KIND]
    assert [(item.runtime_id, item.business_date) for item in tails] == [
        ("1070011400004", "2026-08-22")
    ]


def test_free_gift_checkpoint_is_limited_to_activities_with_a_proven_adapter() -> None:
    def occurrence(activity_type: str, activity_id: int) -> RankingOccurrence:
        return RankingOccurrence(
            activity_type=activity_type,
            family="resource_rank",
            runtime_id=f"runtime-{activity_type}",
            activity_id=activity_id,
            start_at=datetime(2026, 8, 26, 5, 0, 5, tzinfo=TZ),
            end_at=datetime(2026, 8, 26, 22, 0, tzinfo=TZ),
            prepare_at=datetime(2026, 8, 26, 0, 0, tzinfo=TZ),
            close_at=datetime(2026, 8, 27, 23, 59, 59, tzinfo=TZ),
            cross_count=1,
        )

    dandao = checkpoints_for_occurrence(
        occurrence("dandao-wending", 1043111),
        business_day=datetime(2026, 8, 26, tzinfo=TZ).date(),
    )
    lingzhuang = checkpoints_for_occurrence(
        occurrence("lingzhuang-huadao", 1044311),
        business_day=datetime(2026, 8, 26, tzinfo=TZ).date(),
    )
    yaochi = checkpoints_for_occurrence(
        occurrence("yaochi-flower-festival", 2042801),
        business_day=datetime(2026, 8, 26, tzinfo=TZ).date(),
    )

    assert RESOURCE_FREE_GIFT_KIND in {item.checkpoint_kind for item in dandao}
    assert RESOURCE_FREE_GIFT_KIND in {
        item.checkpoint_kind for item in lingzhuang
    }
    assert RESOURCE_FREE_GIFT_KIND in {item.checkpoint_kind for item in yaochi}
    lingchong = checkpoints_for_occurrence(
        occurrence("shequn-lingchong", 4043501),
        business_day=datetime(2026, 8, 26, tzinfo=TZ).date(),
    )
    assert RESOURCE_FREE_GIFT_KIND in {item.checkpoint_kind for item in lingchong}


def test_exchange_tail_is_never_replayed_after_panel_close() -> None:
    server = next(
        row
        for row in discover_ranking_occurrences(_schedule(), identities=IDENTITIES)
        if row.runtime_id == "1070011400004"
    )

    due = due_ranking_checkpoints(
        (server,),
        now=datetime(2026, 8, 23, 0, 1, tzinfo=TZ),
    )

    assert all(item.checkpoint_kind != EXCHANGE_TAIL_KIND for item in due)


def test_xianyuan_exchange_tail_is_due_at_midnight() -> None:
    occurrence = RankingOccurrence(
        activity_type="xianyuan-duokui",
        family="gameplay_rank",
        runtime_id="846001400015",
        activity_id=846001,
        start_at=datetime(2026, 8, 26, 10, tzinfo=TZ),
        end_at=datetime(2026, 8, 26, 22, tzinfo=TZ),
        prepare_at=datetime(2026, 8, 26, 0, tzinfo=TZ),
        close_at=datetime(2026, 8, 27, 23, 59, 59, tzinfo=TZ),
        cross_count=8,
    )

    checkpoints = checkpoints_for_occurrence(
        occurrence,
        business_day=datetime(2026, 8, 27, tzinfo=TZ).date(),
    )
    tail = next(item for item in checkpoints if item.checkpoint_kind == EXCHANGE_TAIL_KIND)

    assert tail.due_at == datetime(2026, 8, 27, 0, 0, tzinfo=TZ)
    due = due_ranking_checkpoints(
        (occurrence,),
        now=datetime(2026, 8, 27, 0, 0, tzinfo=TZ),
    )
    assert any(item.key == tail.key for item in due)


def test_expired_magic_action_is_never_replayed_but_safe_same_day_mail_catches_up() -> None:
    server = next(
        row
        for row in discover_ranking_occurrences(_schedule(), identities=IDENTITIES)
        if row.runtime_id == "1070011400004"
    )

    due = due_ranking_checkpoints(
        (server,),
        now=datetime(2026, 8, 21, 23, 0, tzinfo=TZ),
    )

    assert due
    assert {item.checkpoint_kind for item in due} == {
        MAGIC_INITIALIZATION_KIND,
        MAGIC_MAIL_KIND,
        RANKING_TASK_REWARDS_KIND,
    }


def test_magic_initialization_is_one_start_day_checkpoint_not_prepare_day_reconcile() -> None:
    occurrence = RankingOccurrence(
        activity_type="magic-invasion",
        family="gameplay_rank",
        runtime_id="4070001400004",
        activity_id=4070001,
        start_at=datetime(2026, 9, 5, 10, 0, tzinfo=TZ),
        end_at=datetime(2026, 9, 5, 22, 0, tzinfo=TZ),
        prepare_at=datetime(2026, 9, 4, 10, 0, 5, tzinfo=TZ),
        close_at=datetime(2026, 9, 6, 23, 58, 59, tzinfo=TZ),
        cross_count=4,
    )

    prepare_day = checkpoints_for_occurrence(
        occurrence,
        business_day=datetime(2026, 9, 4, tzinfo=TZ).date(),
    )
    start_day = checkpoints_for_occurrence(
        occurrence,
        business_day=datetime(2026, 9, 5, tzinfo=TZ).date(),
    )

    assert MAGIC_INITIALIZATION_KIND not in {
        item.checkpoint_kind for item in prepare_day
    }
    initialization = [
        item for item in start_day
        if item.checkpoint_kind == MAGIC_INITIALIZATION_KIND
    ]
    assert len(initialization) == 1
    assert initialization[0].due_at == datetime(2026, 9, 5, 10, 1, tzinfo=TZ)
    assert DAILY_RECONCILE_KIND not in {
        item.checkpoint_kind for item in (*prepare_day, *start_day)
    }


def test_magic_1900_is_extra_checkpoint_not_a_parallel_job() -> None:
    rows = discover_ranking_occurrences(_schedule(), identities=IDENTITIES)
    cross = next(row for row in rows if row.runtime_id == "8070001400004")
    daily_due = due_ranking_checkpoints(
        (cross,),
        now=datetime(2026, 8, 22, 0, 30, tzinfo=TZ),
    )
    completed = {item.key for item in daily_due}

    assert next_ranking_lifecycle_time(
        (cross,),
        now=datetime(2026, 8, 22, 0, 31, tzinfo=TZ),
        completed_keys=completed,
    ) == datetime(2026, 8, 22, 5, 0, tzinfo=TZ)
    mail_due = due_ranking_checkpoints(
        (cross,),
        now=datetime(2026, 8, 22, 12, 0, tzinfo=TZ),
        completed_keys=completed,
    )
    assert [item.checkpoint_kind for item in mail_due] == [MAGIC_INITIALIZATION_KIND, MAGIC_MAIL_KIND]
    completed.update(item.key for item in mail_due)
    active_due = due_ranking_checkpoints(
        (cross,),
        now=datetime(2026, 8, 22, 19, 0, tzinfo=TZ),
        completed_keys=completed,
    )
    assert [item.checkpoint_kind for item in active_due] == [MAGIC_ACTIVE_KIND]


def test_magic_mail_is_one_account_checkpoint_for_server_and_cross_instances() -> None:
    common = dict(
        activity_type="magic-invasion",
        family="gameplay_rank",
        activity_id=8070001,
        start_at=datetime(2026, 9, 4, 0, 0, tzinfo=TZ),
        end_at=datetime(2026, 9, 4, 22, 0, tzinfo=TZ),
        prepare_at=datetime(2026, 9, 4, 0, 0, tzinfo=TZ),
        close_at=datetime(2026, 9, 5, 23, 59, 59, tzinfo=TZ),
    )
    server = RankingOccurrence(runtime_id="server", cross_count=1, **common)
    cross = RankingOccurrence(runtime_id="cross", cross_count=8, **common)

    due = due_ranking_checkpoints(
        (server, cross), now=datetime(2026, 9, 4, 12, 0, tzinfo=TZ)
    )
    mail = [item for item in due if item.checkpoint_kind == MAGIC_MAIL_KIND]

    assert len(mail) == 1
    assert mail[0].instance_key == "account:magic-invasion-mail"
    later_due = due_ranking_checkpoints(
        (cross,),
        now=datetime(2026, 9, 4, 12, 1, tzinfo=TZ),
        completed_keys={mail[0].key},
    )
    assert MAGIC_MAIL_KIND not in {item.checkpoint_kind for item in later_due}


def test_xutian_1000_is_one_occurrence_scoped_checkpoint() -> None:
    occurrence = RankingOccurrence(
        activity_type="xutian-palace",
        family="gameplay_rank",
        runtime_id="4080001400020",
        activity_id=4080001,
        start_at=datetime(2026, 8, 31, 10, tzinfo=TZ),
        end_at=datetime(2026, 9, 1, 22, tzinfo=TZ),
        prepare_at=datetime(2026, 8, 31, 0, tzinfo=TZ),
        close_at=datetime(2026, 9, 2, 23, 59, 59, tzinfo=TZ),
        cross_count=8,
    )
    before_open = due_ranking_checkpoints(
        (occurrence,), now=datetime(2026, 8, 31, 9, 59, tzinfo=TZ)
    )
    completed = {item.key for item in before_open}

    assert next_ranking_lifecycle_time(
        (occurrence,),
        now=datetime(2026, 8, 31, 9, 59, tzinfo=TZ),
        completed_keys=completed,
    ) == datetime(2026, 8, 31, 10, tzinfo=TZ)
    at_open = due_ranking_checkpoints(
        (occurrence,),
        now=datetime(2026, 8, 31, 10, tzinfo=TZ),
        completed_keys=completed,
    )
    assert [item.checkpoint_kind for item in at_open] == [XUTIAN_ACTIVE_KIND]

    collection_due = due_ranking_checkpoints(
        (occurrence,),
        now=datetime(2026, 8, 31, 10, 5, tzinfo=TZ),
        completed_keys={*completed, *(item.key for item in at_open)},
        production_only=True,
    )
    assert [item.checkpoint_kind for item in collection_due] == [
        XUTIAN_OPEN_COLLECTION_KIND,
    ]
    assert collection_due[0].instance_key == occurrence.instance_key


def test_beast_shop_and_challenge_obligations_wait_for_real_open() -> None:
    occurrence = RankingOccurrence(
        activity_type="beast-abyss",
        family="gameplay_rank",
        runtime_id="4150001400008",
        activity_id=4150001,
        start_at=datetime(2026, 8, 24, 10, tzinfo=TZ),
        end_at=datetime(2026, 8, 25, 22, tzinfo=TZ),
        prepare_at=datetime(2026, 8, 24, 0, tzinfo=TZ),
        close_at=datetime(2026, 8, 26, 23, 59, 59, tzinfo=TZ),
        cross_count=8,
    )

    first_day = checkpoints_for_occurrence(
        occurrence,
        business_day=datetime(2026, 8, 24, tzinfo=TZ).date(),
    )
    assert {item.checkpoint_kind: item.due_at.strftime("%H:%M") for item in first_day} == {
        DAILY_RECONCILE_KIND: "10:00", RANKING_TASK_REWARDS_KIND: "21:30",
        BEAST_ABYSS_INITIALIZATION_KIND: "10:00", BEAST_ABYSS_FORMAL_KIND: "10:05",
        BEAST_ABYSS_AUTO_CLEAR_KIND: "20:45", BEAST_ABYSS_MANUAL_CLEAR_KIND: "21:50",
    }
    assert ranking_checkpoint_is_production(first_day[0])
    assert not due_ranking_checkpoints(
        (occurrence,), now=datetime(2026, 8, 24, 9, 59, tzinfo=TZ)
    )

    tail_day = checkpoints_for_occurrence(
        occurrence,
        business_day=datetime(2026, 8, 26, tzinfo=TZ).date(),
    )
    assert [(item.checkpoint_kind, item.due_at.strftime("%H:%M")) for item in tail_day] == [
        (EXCHANGE_TAIL_KIND, "00:10"),
    ]


def test_beast_abyss_slots_keep_auto_window_and_wake_next_day() -> None:
    occurrence = RankingOccurrence(
        activity_type="beast-abyss",
        family="gameplay_rank",
        runtime_id="4150001400008",
        activity_id=4150001,
        start_at=datetime(2026, 8, 24, 10, tzinfo=TZ),
        end_at=datetime(2026, 8, 27, 22, tzinfo=TZ),
        prepare_at=datetime(2026, 8, 24, 0, tzinfo=TZ),
        close_at=datetime(2026, 8, 28, 23, 59, 59, tzinfo=TZ),
        cross_count=8,
    )

    after_auto_window = due_ranking_checkpoints(
        (occurrence,), now=datetime(2026, 8, 25, 21, 30, tzinfo=TZ)
    )
    assert {
        BEAST_ABYSS_INITIALIZATION_KIND,
        BEAST_ABYSS_FORMAL_KIND,
        BEAST_ABYSS_AUTO_CLEAR_KIND,
    }.isdisjoint(item.checkpoint_kind for item in after_auto_window)

    next_day_open = due_ranking_checkpoints(
        (occurrence,), now=datetime(2026, 8, 26, 10, 0, tzinfo=TZ)
    )
    assert {item.checkpoint_kind for item in next_day_open} == {
        DAILY_RECONCILE_KIND, BEAST_ABYSS_INITIALIZATION_KIND,
    }


def test_xutian_instance_key_survives_runtime_id_drift() -> None:
    common = dict(
        activity_type="xutian-palace",
        family="gameplay_rank",
        activity_id=4080001,
        start_at=datetime(2026, 8, 31, 10, tzinfo=TZ),
        end_at=datetime(2026, 9, 1, 22, tzinfo=TZ),
        prepare_at=datetime(2026, 8, 31, 0, tzinfo=TZ),
        close_at=datetime(2026, 9, 2, 23, 59, 59, tzinfo=TZ),
        cross_count=8,
    )
    early = RankingOccurrence(runtime_id="4080001400020", **common)
    settled = RankingOccurrence(runtime_id="4080001400004", **common)

    assert early.instance_key == settled.instance_key
    assert early.instance_key.startswith("activity:xutian-palace:4080001:")


def test_checkpoint_store_is_occurrence_scoped_and_idempotently_updates_one_row() -> None:
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    cross = next(
        row
        for row in discover_ranking_occurrences(_schedule(), identities=IDENTITIES)
        if row.runtime_id == "8070001400004"
    )
    checkpoint = due_ranking_checkpoints(
        (cross,),
        # This fixture opens at 10:00; collection is due one minute later.
        now=datetime(2026, 8, 22, 10, 1, tzinfo=TZ),
    )[0]

    with Session(engine) as session:
        first = record_ranking_checkpoint_result(
            session,
            checkpoint,
            status="retained",
            message="榜单未开放，静态奖励与既有事实已对齐",
        )
        second = record_ranking_checkpoint_result(
            session,
            checkpoint,
            status="completed",
            message="重复对账已确认",
        )

        assert first.id == second.id
        assert second.attempt_count == 2
        assert completed_ranking_checkpoint_keys(session) == {checkpoint.key}


def test_invalid_or_duplicate_runtime_rows_fail_closed_without_duplicate_checkpoint() -> None:
    schedule = _schedule()
    schedule["items"].append(dict(schedule["items"][1]))
    schedule["items"].append(
        {
            "class": "MagicInvadeActivityVO",
            "id": 99,
            "activityId": 1,
            "startTime": _ms("2026-08-22T22:00:00+08:00"),
            "endTime": _ms("2026-08-22T10:00:00+08:00"),
        }
    )

    rows = discover_ranking_occurrences(schedule, identities=IDENTITIES)

    assert len(rows) == 3


@pytest.mark.parametrize("cross_count,expected", [(1, 1), (8, 1), (16, 1), (32, 1)])
def test_lingzhuang_resource_use_is_once_per_occurrence(cross_count, expected):
    from backend.core.fanxiu.activity.ranking_lifecycle import LINGZHUANG_STRENGTHENING_KIND
    occurrence = RankingOccurrence(
        activity_type="lingzhuang-huadao", family="resource_rank", runtime_id="test", activity_id=1044311,
        start_at=datetime(2026, 9, 10, 5, 0, 5, tzinfo=TZ),
        prepare_at=datetime(2026, 9, 10, 5, tzinfo=TZ),
        end_at=datetime(2026, 9, 11, 22, tzinfo=TZ),
        close_at=datetime(2026, 9, 12, 22, tzinfo=TZ), cross_count=cross_count,
    )
    checkpoints = [c for c in checkpoints_for_occurrence(occurrence, business_day=occurrence.start_at.date())
                   if c.checkpoint_kind == LINGZHUANG_STRENGTHENING_KIND]
    assert len(checkpoints) == expected
    due = [c for c in due_ranking_checkpoints(
        [occurrence], now=datetime(2026, 9, 10, 18, tzinfo=TZ), production_only=True,
    ) if c.checkpoint_kind == LINGZHUANG_STRENGTHENING_KIND]
    assert len(due) == expected
    if checkpoints:
        checkpoint = checkpoints[0]
        assert checkpoint.due_at == occurrence.start_at
        tomorrow = checkpoints_for_occurrence(occurrence, business_day=date(2026, 9, 11))
        assert next(c for c in tomorrow if c.checkpoint_kind == LINGZHUANG_STRENGTHENING_KIND).key == checkpoint.key
        assert all(c.checkpoint_kind != LINGZHUANG_STRENGTHENING_KIND for c in due_ranking_checkpoints(
            [occurrence], now=datetime(2026, 9, 10, 18, tzinfo=TZ), completed_keys=[checkpoint.key]))


@pytest.mark.parametrize("status,result,reopen", [
    ("unavailable", {"error_type": "RuntimeError"}, True),
    ("unavailable", {"terminal_reason": "implicit_retry_budget_exhausted"}, True),
    ("unavailable", {"terminal_reason": "shop_closed"}, False),
    ("completed", {"error_type": "RuntimeError"}, False),
    ("retained", {"error_type": "RuntimeError"}, False),
])
def test_reopen_only_legacy_failure_preserves_history(status, result, reopen):
    from backend.core.fanxiu.activity.ranking_lifecycle_store import (
        reopen_failed_ranking_checkpoint,
    )
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    occurrence = discover_ranking_occurrences(_schedule(), identities=IDENTITIES)[0]
    checkpoint = due_ranking_checkpoints(
        (occurrence,), now=datetime(2026, 8, 22, 0, 30, tzinfo=TZ),
    )[0]
    with Session(engine) as session:
        original = record_ranking_checkpoint_result(
            session, checkpoint, status=status, result=result,
            evidence={"fact": "keep"}, message="original failure",
        )
        args = dict(instance_key=checkpoint.instance_key,
                    checkpoint_kind=checkpoint.checkpoint_kind,
                    business_date=checkpoint.business_date)
        if not reopen:
            with pytest.raises(ValueError, match="Only legacy"):
                reopen_failed_ranking_checkpoint(session, **args)
            assert original.status == status
            return
        repaired = reopen_failed_ranking_checkpoint(session, **args)
        assert repaired.status == "error"
        assert repaired.completed_at == repaired.retry_at == ""
        assert repaired.attempt_count == 1
        assert repaired.evidence == {"fact": "keep"}
        assert repaired.result == result
        assert repaired.message == "original failure"
        assert completed_ranking_checkpoint_keys(session) == set()
        with pytest.raises(ValueError, match="Only legacy"):
            reopen_failed_ranking_checkpoint(session, **args)


def test_yuanding_resource_unit_runs_five_daily_slots_while_open() -> None:
    """缘定三生正式运行单元：活动期每天 10/12/15/18/20 五个时点各一次。

    运行单元本身负责「任务奖励 + 使用资源」两段连跑并回到 #34；排程只决定这些时点
    在活动开放期内是否生成 checkpoint，以及是否属于生产准入。
    """

    occurrence = RankingOccurrence(
        activity_type="yuanding-sansheng",
        family="resource_rank",
        runtime_id="runtime-yuanding",
        activity_id=16045101,
        start_at=datetime(2026, 9, 21, 5, 0, 5, tzinfo=TZ),
        end_at=datetime(2026, 9, 22, 22, 0, 0, tzinfo=TZ),
        prepare_at=datetime(2026, 9, 20, 5, 0, 0, tzinfo=TZ),
        close_at=datetime(2026, 9, 22, 22, 0, 0, tzinfo=TZ),
        cross_count=16,
    )
    day_two = [
        checkpoint
        for checkpoint in checkpoints_for_occurrence(occurrence, business_day=date(2026, 9, 22))
        if checkpoint.checkpoint_kind.startswith("yuanding_resource_")
    ]
    assert [checkpoint.checkpoint_kind for checkpoint in day_two] == [
        "yuanding_resource_1000",
        "yuanding_resource_1200",
        "yuanding_resource_1500",
        "yuanding_resource_1800",
        "yuanding_resource_2000",
    ]
    assert [checkpoint.due_at.hour for checkpoint in day_two] == [10, 12, 15, 18, 20]
    assert all(ranking_checkpoint_is_production(checkpoint) for checkpoint in day_two)

    # 开盘当天（05:00:05 开盘）时点晚于开盘，同样要生成；实例结束后不再生成。
    day_one = {
        checkpoint.checkpoint_kind
        for checkpoint in checkpoints_for_occurrence(occurrence, business_day=date(2026, 9, 21))
    }
    assert {"yuanding_resource_1000", "yuanding_resource_2000"} <= day_one
    after_close = {
        checkpoint.checkpoint_kind
        for checkpoint in checkpoints_for_occurrence(occurrence, business_day=date(2026, 9, 23))
    }
    assert not any(kind.startswith("yuanding_resource_") for kind in after_close)


@pytest.mark.parametrize("complete,allowed", [(False,True), (True,False), (None,False)])
def test_reopen_false_resource_completion_requires_recorded_incomplete_scope(complete, allowed):
    from backend.core.fanxiu.activity.ranking_lifecycle_store import reopen_incomplete_ranking_checkpoint
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    occurrence = RankingOccurrence(
        activity_type="lingzhuang-huadao",family="resource_rank",runtime_id="period",activity_id=1044311,
        start_at=datetime(2026,9,10,5,0,5,tzinfo=TZ),prepare_at=datetime(2026,9,10,5,tzinfo=TZ),
        end_at=datetime(2026,9,10,22,tzinfo=TZ),close_at=datetime(2026,9,12,22,tzinfo=TZ),cross_count=1,
    )
    checkpoint = next(c for c in checkpoints_for_occurrence(occurrence,business_day=occurrence.start_at.date())
                      if c.checkpoint_kind == DAILY_RECONCILE_KIND)
    receipt={"facts":{"scopes":{"personal":{"complete":complete}}}}
    with Session(engine) as session:
        original=record_ranking_checkpoint_result(session,checkpoint,status="completed",result=receipt,evidence={"keep":1})
        args=dict(instance_key=checkpoint.instance_key,business_date=checkpoint.business_date,occurrence=occurrence,
                  now=datetime(2026,9,10,12,tzinfo=TZ))
        if not allowed:
            with pytest.raises(ValueError):
                reopen_incomplete_ranking_checkpoint(session,**args)
            assert original.status == "completed"
        else:
            repaired=reopen_incomplete_ranking_checkpoint(session,**args)
            assert repaired.status == "error" and repaired.attempt_count == 1
            assert repaired.result == receipt and repaired.evidence == {"keep":1}
            assert checkpoint.key not in completed_ranking_checkpoint_keys(session)
            with pytest.raises(ValueError):
                reopen_incomplete_ranking_checkpoint(session,**args)


def test_resource_unavailable_after_scoring_date_stays_terminal_until_panel_closes():
    from backend.core.fanxiu.activity.ranking_lifecycle_store import reopen_failed_ranking_checkpoint
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    occurrence = RankingOccurrence(
        activity_type="lingzhuang-huadao", family="resource_rank", runtime_id="closed-score", activity_id=1044311,
        start_at=datetime(2026, 9, 30, 5, 0, 5, tzinfo=TZ), prepare_at=datetime(2026, 9, 30, 5, tzinfo=TZ),
        end_at=datetime(2026, 9, 30, 22, tzinfo=TZ), close_at=datetime(2026, 10, 2, 22, tzinfo=TZ), cross_count=1,
    )
    checkpoint = next(c for c in checkpoints_for_occurrence(occurrence, business_day=date(2026, 9, 30))
                      if c.checkpoint_kind == DAILY_RECONCILE_KIND)
    with Session(engine) as session:
        row = record_ranking_checkpoint_result(session, checkpoint, status="unavailable",
            result={"terminal_reason": "activity_out_of_effective_dates"})
        with pytest.raises(ValueError, match="Only legacy"):
            reopen_failed_ranking_checkpoint(session, instance_key=checkpoint.instance_key,
                checkpoint_kind=checkpoint.checkpoint_kind, business_date=checkpoint.business_date,
                occurrence=occurrence, now=datetime(2026, 10, 1, 12, tzinfo=TZ))
        assert row.status == "unavailable" and row.attempt_count == 1
        assert checkpoint.key in completed_ranking_checkpoint_keys(session)
