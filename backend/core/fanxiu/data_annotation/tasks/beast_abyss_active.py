from __future__ import annotations

"""Occurrence-scoped Beast Abyss initialization and active-run coordinator."""

from dataclasses import asdict, replace
from datetime import datetime
from fractions import Fraction
import threading
import time
from typing import Any, Callable, Iterator, Mapping, Sequence
import uuid

from sqlmodel import Session, select

from backend.core.fanxiu.activity.beast_abyss import (
    BEAST_ABYSS_INITIALIZATION_STATE_KEY,
)
from backend.core.fanxiu.activity.beast_abyss_challenge_planning import (
    BEAST_ABYSS_MEASUREMENT_EXPLORES,
    BeastAbyssBatchMeasurement,
    BeastAbyssResourceLedger,
    build_beast_abyss_shop_snapshot_key,
    beast_abyss_completed_count_matches,
    build_beast_abyss_yield_scatter_model,
    measure_beast_abyss_completed_batch,
    plan_beast_abyss_formal_batch,
    plan_beast_abyss_measurement_batch,
)
from backend.core.fanxiu.data_annotation.tasks.beast_abyss_native_auto import (
    DEFAULT_BEAST_ABYSS_NATIVE_AUTO_ASSETS,
    BeastAbyssAutoTerminal,
    BeastAbyssAutoStalled,
    BeastAbyssAutoSettings,
    BeastAbyssNativeAutoRequest,
    enter_beast_abyss_explore,
    classify_beast_abyss_auto_terminal,
    configure_beast_abyss_native_auto_settings,
    prepare_beast_abyss_native_auto,
    read_beast_abyss_native_auto_settings,
    run_prepared_beast_abyss_native_auto,
    stopped_natural_clear_progress,
    require_beast_auto_memory_headroom,
)
from backend.core.fanxiu.data_annotation.tasks.beast_abyss_task_rewards import (
    claim_beast_abyss_task_rewards,
)
from backend.models import FanxiuExchangeActivity


BEAST_ABYSS_INITIALIZATION_KEY = BEAST_ABYSS_INITIALIZATION_STATE_KEY
BEAST_ABYSS_FORMAL_KEY = "beast_abyss_formal"
BEAST_ABYSS_INITIALIZATION_MAX_BATCHES = 1


class BeastAbyssBatchResourceInsufficient(RuntimeError):
    """A full authorized batch cannot be funded; no smaller batch is started."""


class BeastAbyssShopSnapshotMissing(RuntimeError):
    """The exact occurrence is known but its shop has not been collected."""


class BeastAbyssBatchReplan(RuntimeError):
    """An unstarted authorization was retired after an external layer change."""


class BeastAbyssBatchYield(RuntimeError):
    """Unsubmitted batch yields to a fresh engineering trigger without consumption."""

    def __init__(self, admission: dict[str, Any]):
        self.admission = admission
        super().__init__(admission['reason'])



def validate_beast_abyss_occurrence(
    occurrence: Any,
    activities: Sequence[FanxiuExchangeActivity],
) -> FanxiuExchangeActivity:
    if str(getattr(occurrence, "activity_type", "")) != "beast-abyss":
        raise RuntimeError("兽渊 checkpoint 收到非兽渊 occurrence")
    matches = [
        activity
        for activity in activities
        if activity.activity_type == "beast-abyss"
        and str(activity.runtime_id or "") == str(occurrence.runtime_id or "")
        and str(activity.instance_key or "") == str(occurrence.instance_key or "")
        and int(activity.game_activity_id or 0) == int(occurrence.activity_id)
        and int(activity.cross_count or 0) == int(occurrence.cross_count)
        and str(activity.start_date or "") == occurrence.start_at.date().isoformat()
        and str(activity.end_date or "") == occurrence.end_at.date().isoformat()
    ]
    if len(matches) != 1:
        raise RuntimeError(
            "兽渊 occurrence 无法唯一对齐本期实例："
            f"activity_id={occurrence.activity_id}, cross={occurrence.cross_count}, "
            f"matches={len(matches)}"
        )
    return matches[0]


def _load_activity(occurrence: Any) -> FanxiuExchangeActivity:
    from backend.db import engine

    with Session(engine) as session:
        activities = list(session.exec(select(FanxiuExchangeActivity).where(
            FanxiuExchangeActivity.activity_type == "beast-abyss"
        )).all())
        activity = validate_beast_abyss_occurrence(occurrence, activities)
        session.expunge(activity)
        return activity


def _load_detail(activity_id: str) -> Any:
    from backend.core.fanxiu.activity.exchange_event import (
        list_exchange_activity_snapshot,
    )
    from backend.db import engine

    with Session(engine) as session:
        detail = list_exchange_activity_snapshot(
            session,
            activity_type="beast-abyss",
            activity_id=activity_id,
        ).selected_activity
    return _validate_initialization_detail(detail, activity_id)


def _validate_initialization_detail(detail: Any, activity_id: str) -> Any:
    if detail is None or str(detail.id) != str(activity_id):
        raise RuntimeError("兽渊兑换宝阁实例发生切换")
    # Historical wallet freshness belongs to challenge planning, not to the
    # initialization entry. Here we only need an occurrence-bound, complete
    # shop identity; fresh wallet/ranking facts are sampled after navigation.
    if not detail.shop_items:
        raise BeastAbyssShopSnapshotMissing("兽渊本期兑换宝阁快照不完整")
    _shop_snapshot_key(detail)
    return detail


def _shop_snapshot_key(detail: Any) -> str:
    return build_beast_abyss_shop_snapshot_key(
        (item.model_dump() for item in detail.shop_items),
        captured_at=(
            str(detail.shop_snapshot_captured_at or "")
            or str(detail.captured_at or "")
        ),
    )


def _read_ledger(
    activity: FanxiuExchangeActivity,
    detail: Any,
    *,
    personal_score_override: int | None = None,
    personal_rank_object_identity_override: str = "",
) -> tuple[BeastAbyssResourceLedger, dict[str, Any]]:
    from backend.core.fanxiu.instrumentation.beast_abyss_runtime import (
        read_beast_abyss_budget_snapshot,
    )
    from backend.core.fanxiu.instrumentation.wallet import (
        read_wallet_currency_snapshot,
    )
    budget = read_beast_abyss_budget_snapshot()
    # The initialized game wallet omits an event currency until its first gain.
    wallet = read_wallet_currency_snapshot(14, allow_discovery=False, missing_as_zero=True)
    if wallet.get("source") != "runtime_memory":
        raise RuntimeError("兽渊钱包没有提供 Runtime 实时事实")
    rank_activity_id = int(activity.game_rank_activity_id or 0)
    personal_identity = dict(
        dict(activity.evidence or {}).get("rank_scope_identities", {}).get("personal")
        or {}
    )
    if rank_activity_id <= 0 or int(personal_identity.get("runtime_rank_activity_id") or 0) != rank_activity_id:
        raise RuntimeError("兽渊本期个人榜 Runtime 身份未得到实例证据")
    wallet_process = dict(wallet.get("evidence") or {})
    budget_process = dict(budget.get("evidence") or {})
    if (
        int(wallet_process.get("pid") or 0) != int(budget_process.get("pid") or 0)
        or int(wallet_process.get("process_start_ticks") or 0)
        != int(budget_process.get("process_start_ticks") or 0)
    ):
        raise RuntimeError("兽渊兑币与个人积分来自不同游戏进程")
    personal_rank = dict(budget.get("personal_rank") or {})
    explore_config = dict(budget["count_configs"][1])
    challenge_config = dict(budget["count_configs"][2])
    item_counts = dict(budget.get("supplement_item_counts") or {})
    explore_item_id = int(explore_config.get("supplement_item_id") or 0)
    challenge_item_id = int(challenge_config.get("supplement_item_id") or 0)
    ledger = BeastAbyssResourceLedger(
        activity_instance_id=str(activity.id),
        shop_snapshot_key=_shop_snapshot_key(detail),
        hierarchy=int(budget["current_hierarchy"]),
        cumulative_currency=int(wallet["cumulative_currency"]),
        current_currency=int(wallet["exchange_currency"]),
        explore_points=int(budget["explore"]["count"]),
        explore_items=int(item_counts.get(explore_item_id, 0)),
        challenge_points=int(budget["challenge"]["count"]),
        challenge_items=int(item_counts.get(challenge_item_id, 0)),
        personal_score=(
            int(personal_score_override)
            if personal_score_override is not None
            else int(personal_rank.get("score") or 0)
        ),
        personal_rank_object_identity=(
            str(personal_rank_object_identity_override or "")
            if personal_score_override is not None
            else str(personal_rank.get("runtime_object_identity") or "")
        ),
    )
    return ledger, {**budget, "baseline": {"wallet": wallet, "personal_rank": personal_rank}}


def _jsonable_dataclass(value: Any) -> dict[str, Any]:
    return {
        key: (str(current) if isinstance(current, Fraction) else current)
        for key, current in asdict(value).items()
    }


def _measurement_from_dict(raw: Mapping[str, Any]) -> BeastAbyssBatchMeasurement:
    values = dict(raw)
    values.pop("batch_id", None)
    values.pop("runtime_timings", None)
    # Rows written before the crash-safe timing protocol cannot prove that
    # their duration excludes downtime. Fail closed for speed modeling.
    values.setdefault("duration_reliable", False)
    for key in ("currency_per_explore", "challenge_per_explore"):
        values[key] = Fraction(str(values[key]))
    return BeastAbyssBatchMeasurement(**values)


def _ledger_from_dict(raw: Mapping[str, Any]) -> BeastAbyssResourceLedger:
    """Restore a persisted ledger across the rank-identity field rename."""

    values = dict(raw)
    legacy_identity = values.pop("personal_rank_revision", "")
    values.setdefault("personal_rank_object_identity", str(legacy_identity or ""))
    return BeastAbyssResourceLedger(**values)


def _reward_check_complete(value: Any) -> bool:
    return bool(
        isinstance(value, Mapping)
        and value.get("checked") is True
        and value.get("gui_opened") is True
        and isinstance(value.get("remaining_claimable"), (list, tuple))
        and not value.get("remaining_claimable")
    )


def _stored_scatter_model_matches(
    value: Any,
    measurements: Sequence[BeastAbyssBatchMeasurement],
) -> bool:
    if not isinstance(value, Mapping):
        return False
    try:
        expected = build_beast_abyss_yield_scatter_model(measurements)
        points = tuple(
            tuple(int(component) for component in point)
            for point in value.get("points") or ()
        )
        transitions = tuple(
            tuple(int(component) for component in point)
            for point in value.get("hierarchy_transitions") or ()
        )
        hierarchy = int(value.get("hierarchy") or 0)
        seconds_per_explore = (None if value.get("seconds_per_explore") is None
                               else float(value["seconds_per_explore"]))
    except (KeyError, TypeError, ValueError):
        return False
    return bool(
        points == expected.points
        and str(value.get("currency_per_explore"))
        == str(expected.currency_per_explore)
        and str(value.get("personal_score_per_explore"))
        == str(expected.personal_score_per_explore)
        and str(value.get("challenge_per_explore"))
        == str(expected.challenge_per_explore)
        and seconds_per_explore == expected.seconds_per_explore
        and transitions == expected.hierarchy_transitions
        and str(value.get("activity_instance_id") or "")
        == expected.activity_instance_id
        and str(value.get("shop_snapshot_key") or "")
        == expected.shop_snapshot_key
        and hierarchy == expected.hierarchy
    )


def _initialization_state_complete(
    state: Mapping[str, Any],
    *,
    expected_activity_id: str | None = None,
) -> bool:
    if (
        state.get("status") != "completed"
        or state.get("pending_batch") is not None
    ):
        return False
    try:
        if int(state.get("batch_size") or 0) != BEAST_ABYSS_MEASUREMENT_EXPLORES:
            return False
        raw_measurements = state.get("measurements") or ()
        if not isinstance(raw_measurements, (list, tuple)) or not all(
            isinstance(item, Mapping) for item in raw_measurements
        ):
            return False
        measurements = [
            _measurement_from_dict(item)
            for item in raw_measurements
        ]
        if expected_activity_id is not None and (
            str(state.get("activity_instance_id") or "")
            != str(expected_activity_id)
            or any(
                str(item.activity_instance_id) != str(expected_activity_id)
                for item in measurements
            )
        ):
            return False
        sampled = (
            len(measurements) >= 1
            and all(
                item.requested_explores == BEAST_ABYSS_MEASUREMENT_EXPLORES
                and beast_abyss_completed_count_matches(
                    item.requested_explores, item.completed_explores, item.native_batch_size,
                )
                for item in measurements
            )
        )
    except (KeyError, TypeError, ValueError):
        return False
    return bool(
        sampled
        and _reward_check_complete(state.get("final_reward_check"))
        and _stored_scatter_model_matches(state.get("model"), measurements)
    )


def _formal_measurements(activity: FanxiuExchangeActivity) -> list[BeastAbyssBatchMeasurement]:
    state = dict(dict(activity.instance_data or {}).get(BEAST_ABYSS_FORMAL_KEY) or {})
    rows = state.get("measurements") or ()
    if not isinstance(rows, (list, tuple)) or not all(
        isinstance(item, Mapping) for item in rows
    ):
        raise RuntimeError("兽渊正式运行散点记录损坏")
    measurements = [_measurement_from_dict(item) for item in rows]
    if any(
        str(item.activity_instance_id) != str(activity.id)
        for item in measurements
    ):
        raise RuntimeError("兽渊正式运行散点混入其他 occurrence")
    return measurements


def _initialization_measurements(
    activity: FanxiuExchangeActivity,
) -> list[BeastAbyssBatchMeasurement]:
    state = dict(
        dict(activity.instance_data or {}).get(BEAST_ABYSS_INITIALIZATION_KEY) or {}
    )
    if not _initialization_state_complete(
        state,
        expected_activity_id=str(activity.id),
    ):
        raise RuntimeError("兽渊10:05正式运行要求本期10:00初始化已完成")
    return [
        _measurement_from_dict(item)
        for item in state.get("measurements") or ()
    ]


def _rebase_formal_exchange_plan(
    detail: Any,
    ledger: BeastAbyssResourceLedger,
) -> dict[str, Any]:
    """Combine retained shop rows with the current live currency ledgers."""

    from backend.core.fanxiu.activity.exchange_challenge_planning import exchange_challenge_milestones
    return {"budget_ready": True, "milestones": exchange_challenge_milestones(
        [row.model_dump() if hasattr(row, "model_dump") else dict(row) for row in detail.shop_items]
    )}


def _persist_formal_progress(
    activity_id: str,
    initialization_measurements: Sequence[BeastAbyssBatchMeasurement],
    formal_measurements: Sequence[BeastAbyssBatchMeasurement],
    *,
    status: str,
    terminal_reason: str = "",
    last_plan: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist formal samples separately while fitting one combined model."""

    from backend.db import engine

    if status not in {"in_progress", "completed", "unavailable", "deferred", "pending"}:
        raise ValueError(f"兽渊正式运行状态无效：{status}")
    combined = [*initialization_measurements, *formal_measurements]
    if not combined or any(
        str(item.activity_instance_id) != str(activity_id) for item in combined
    ):
        raise RuntimeError("兽渊正式运行模型与目标 occurrence 不一致")
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    state = {
        "status": status,
        "measurements": [_jsonable_dataclass(item) for item in formal_measurements],
        "model": _jsonable_dataclass(build_beast_abyss_yield_scatter_model(combined)),
        "terminal_reason": str(terminal_reason or ""),
        "last_plan": dict(last_plan or {}),
        "updated_at": now,
        "completed_at": now if status == "completed" else None,
    }
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None or activity.activity_type != "beast-abyss":
            raise RuntimeError("兽渊正式运行失去本期实例写入目标")
        current_initialization = dict(
            dict(activity.instance_data or {}).get(BEAST_ABYSS_INITIALIZATION_KEY)
            or {}
        )
        if not _initialization_state_complete(
            current_initialization,
            expected_activity_id=str(activity.id),
        ):
            raise RuntimeError("兽渊正式运行写入前发现初始化状态失效")
        state.update({
            "activity_instance_id": str(activity.id),
            "instance_key": str(activity.instance_key or ""),
            "runtime_id": str(activity.runtime_id or ""),
        })
        instance_data = dict(activity.instance_data or {})
        previous = dict(instance_data.get(BEAST_ABYSS_FORMAL_KEY) or {})
        if previous.get("pending_batch"):
            raise RuntimeError("兽渊正式批次尚未结算，拒绝覆盖证据")
        state["settled_batch_ids"] = list(previous.get("settled_batch_ids") or [])
        state["pending_batch"] = None
        state["aborted_batches"] = list(previous.get("aborted_batches") or [])
        state["reward_checks"] = dict(previous.get("reward_checks") or {})
        for row, previous_row in zip(state["measurements"], previous.get("measurements") or []):
            if previous_row.get("batch_id"):
                row["batch_id"] = previous_row["batch_id"]
            if previous_row.get("runtime_timings"):
                row["runtime_timings"] = previous_row["runtime_timings"]
        instance_data[BEAST_ABYSS_FORMAL_KEY] = state
        activity.instance_data = instance_data
        activity.updated_at = time.time()
        session.add(activity)
        session.commit()
    return state


def _persist_initialization_progress(
    activity_id: str,
    measurements: Sequence[BeastAbyssBatchMeasurement],
    *,
    completed: bool,
    first_reward_check: Mapping[str, Any] | None = None,
    final_reward_check: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    from backend.db import engine

    rows = [_jsonable_dataclass(item) for item in measurements]
    if any(
        str(item.activity_instance_id) != str(activity_id)
        for item in measurements
    ):
        raise RuntimeError("兽渊初始化样本与目标 occurrence 不一致")
    if completed:
        if any(
            item.requested_explores != BEAST_ABYSS_MEASUREMENT_EXPLORES
            or not beast_abyss_completed_count_matches(
                item.requested_explores, item.completed_explores, item.native_batch_size,
            )
            for item in measurements
        ):
            raise RuntimeError("兽渊初始化须请求100次且真实完成数符合原生批次边界")
        if not measurements:
            raise RuntimeError("兽渊首次100次样本尚未完成")
        if not _reward_check_complete(final_reward_check):
            raise RuntimeError("兽渊末次任务奖励未保底检查至无待领取")
    model = (
        build_beast_abyss_yield_scatter_model(measurements)
        if measurements
        else None
    )
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    state = {
        "status": "completed" if completed else "in_progress",
        "batch_size": BEAST_ABYSS_MEASUREMENT_EXPLORES,
        "measurements": rows,
        "model": _jsonable_dataclass(model) if model is not None else None,
        "first_reward_check": dict(first_reward_check) if first_reward_check else None,
        "final_reward_check": dict(final_reward_check) if completed else None,
        "updated_at": now,
        "completed_at": now if completed else None,
    }
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None or activity.activity_type != "beast-abyss":
            raise RuntimeError("兽渊测速结果失去本期实例写入目标")
        state.update({
            "activity_instance_id": str(activity.id),
            "instance_key": str(activity.instance_key or ""),
            "runtime_id": str(activity.runtime_id or ""),
        })
        instance_data = dict(activity.instance_data or {})
        previous = dict(instance_data.get(BEAST_ABYSS_INITIALIZATION_KEY) or {})
        if completed and previous.get("pending_batch") is not None:
            raise RuntimeError("兽渊仍有未结批次，拒绝标记初始化完成")
        previous_rows = [
            dict(item)
            for item in previous.get("measurements") or ()
            if isinstance(item, Mapping)
        ]
        for index, row in enumerate(rows):
            if index >= len(previous_rows):
                break
            previous_row = previous_rows[index]
            try:
                same_measurement = (
                    _measurement_from_dict(previous_row) == measurements[index]
                )
            except (KeyError, TypeError, ValueError):
                same_measurement = False
            batch_id = str(previous_row.get("batch_id") or "")
            if same_measurement and batch_id:
                row["batch_id"] = batch_id
                if previous_row.get("runtime_timings"):
                    row["runtime_timings"] = previous_row["runtime_timings"]
        if not state.get("first_reward_check"):
            previous_first = previous.get("first_reward_check")
            state["first_reward_check"] = (
                dict(previous_first) if isinstance(previous_first, Mapping) else None
            )
        state["settled_batch_ids"] = list(previous.get("settled_batch_ids") or ())
        state["aborted_batches"] = list(previous.get("aborted_batches") or [])
        state["pending_batch"] = previous.get("pending_batch")
        instance_data[BEAST_ABYSS_INITIALIZATION_KEY] = state
        activity.instance_data = instance_data
        activity.updated_at = time.time()
        session.add(activity)
        session.commit()
    return state


def _arm_auto_batch(
    activity_id: str,
    before: BeastAbyssResourceLedger,
    settings: BeastAbyssAutoSettings,
    state_key: str = BEAST_ABYSS_INITIALIZATION_KEY,
) -> dict[str, Any]:
    """Atomically persist and read back authorization before the irreversible click."""

    from backend.db import engine

    if str(before.activity_instance_id) != str(activity_id):
        raise RuntimeError("兽渊批次基线与授权 occurrence 不一致")
    if int(settings.requested_explores or 0) <= 0 or (state_key == BEAST_ABYSS_INITIALIZATION_KEY and settings.requested_explores != 100):
        raise RuntimeError("兽渊批次授权次数不是100")
    marker = {
        "protocol_version": 2,
        "batch_id": uuid.uuid4().hex,
        "target_explores": int(settings.requested_explores),
        "before": _jsonable_dataclass(before),
        "settings": asdict(settings),
        "armed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "armed_epoch": time.time(),
    }
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None or activity.activity_type != "beast-abyss":
            raise RuntimeError("兽渊批次授权失去本期实例")
        instance_data = dict(activity.instance_data or {})
        state = dict(instance_data.get(state_key) or {})
        if isinstance(state.get("pending_batch"), Mapping):
            raise RuntimeError("兽渊仍有未结批次，拒绝覆盖防重证据")
        state.update({"status": "in_progress", "pending_batch": marker})
        instance_data[state_key] = state
        activity.instance_data = instance_data
        activity.updated_at = time.time()
        session.add(activity)
        session.commit()
        session.refresh(activity)
        persisted = dict(
            dict(activity.instance_data or {}).get(state_key)
            or {}
        ).get("pending_batch")
        if persisted != marker:
            raise RuntimeError("兽渊批次防重证据落库回读失败")
    return marker


def validate_beast_abyss_unstarted_ledger(previous: BeastAbyssResourceLedger,
                                        current: BeastAbyssResourceLedger) -> None:
    """Only natural point increases may occur between configuring and starting."""
    stable = replace(current, explore_points=previous.explore_points,
                     challenge_points=previous.challenge_points)
    if (stable != previous or current.explore_points < previous.explore_points
            or current.challenge_points < previous.challenge_points):
        changed = {k: (asdict(previous)[k], value) for k, value in asdict(current).items()
                   if asdict(previous)[k] != value}
        raise RuntimeError(f"兽渊未启动批次发生非恢复性变化，禁止点击：{changed}")


def _retire_unstarted_hierarchy_change(activity_id, marker, previous, current, *, state_key):
    """Cancel only a never-clicked v2 authorization, keeping its full audit.

    PvP may move the role while count configuration is open. A different
    hierarchy invalidates that plan; it does not authorize a start or imply
    consumption. Every other resource/identity field retains its old guard.
    """
    from backend.db import engine
    from backend.core.fanxiu.instrumentation.beast_abyss_runtime import read_beast_abyss_auto_progress_snapshot
    if (previous.hierarchy == current.hierarchy or int(marker.get('protocol_version') or 0) < 2
            or marker.get('start_click_intent_at') or marker.get('terminal_confirmed')):
        raise RuntimeError('兽渊层级重规划缺少明确的未启动边界')
    validate_beast_abyss_unstarted_ledger(previous, replace(current, hierarchy=previous.hierarchy))
    native = read_beast_abyss_auto_progress_snapshot()
    if native['auto_requested']:
        raise RuntimeError('兽渊仍有原生自动请求，禁止撤销批次')
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        data = dict(activity.instance_data or {})
        state = dict(data.get(state_key) or {})
        pending = dict(state.get('pending_batch') or {})
        if pending.get('batch_id') != marker.get('batch_id') or pending.get('start_click_intent_at'):
            raise RuntimeError('兽渊撤销前启动边界已变化，保留原批次')
        archived = {**pending, 'terminal_reason': 'unstarted_hierarchy_changed',
                    'recovery_resources': _jsonable_dataclass(current), 'recovery_progress': native,
                    'retired_at': datetime.now().astimezone().isoformat()}
        state.update(pending_batch=None, status='pending', terminal_reason='unstarted_hierarchy_changed',
                     aborted_batches=[*(state.get('aborted_batches') or []), archived])
        data[state_key] = state
        activity.instance_data = data
        session.add(activity)
        session.commit()
    raise BeastAbyssBatchReplan(f'未启动计划层级 {previous.hierarchy}→{current.hierarchy}，旧授权已撤销；按新鲜事实重规划')


def _record_auto_batch_start_intent(
    activity_id: str,
    marker: Mapping[str, Any],
    state_key: str = BEAST_ABYSS_INITIALIZATION_KEY,
    *, before: BeastAbyssResourceLedger | None = None,
) -> dict[str, Any]:
    """Durably cross the exactly-once boundary before clicking ``开启自动``.

    A crash after this write is deliberately ambiguous and must not be healed
    by clicking again.  A marker without the intent is still safe to start.
    """

    from backend.db import engine

    batch_id = str(marker.get("batch_id") or "")
    if not batch_id:
        raise RuntimeError("兽渊启动意图缺少 batch_id")
    if int(marker.get("protocol_version") or 0) < 2:
        raise RuntimeError("兽渊旧批次缺少启动防重协议，拒绝继续点击")
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None or activity.activity_type != "beast-abyss":
            raise RuntimeError("兽渊启动意图失去本期实例")
        instance_data = dict(activity.instance_data or {})
        state = dict(instance_data.get(state_key) or {})
        pending = state.get("pending_batch")
        if not isinstance(pending, Mapping) or str(pending.get("batch_id") or "") != batch_id:
            raise RuntimeError("兽渊启动意图与当前防重标记不一致")
        updated = dict(pending)
        if updated.get("start_click_intent_at"):
            raise RuntimeError("兽渊开启自动点击结果不确定，禁止重复点击")
        if before is not None:
            validate_beast_abyss_unstarted_ledger(_ledger_from_dict(dict(updated["before"])), before)
            updated["before"] = _jsonable_dataclass(before)
        updated.update({
            "start_click_intent_at": datetime.now().astimezone().isoformat(
                timespec="seconds"
            ),
            "start_click_intent_epoch": time.time(),
        })
        state["pending_batch"] = updated
        instance_data[state_key] = state
        activity.instance_data = instance_data
        activity.updated_at = time.time()
        session.add(activity)
        session.commit()
        session.refresh(activity)
        persisted = dict(
            dict(
                dict(activity.instance_data or {}).get(
                    state_key
                )
                or {}
            ).get("pending_batch")
            or {}
        )
        if not persisted.get("start_click_intent_at"):
            raise RuntimeError("兽渊启动意图落库回读失败")
        return persisted


def _confirm_auto_batch_terminal(
    activity_id: str,
    marker: Mapping[str, Any],
    *,
    terminal_scene: int,
    duration_seconds: float | None = None,
    duration_reliable: bool = False,
    state_key: str = BEAST_ABYSS_INITIALIZATION_KEY,
    native_completion: Mapping[str, Any] | None = None,
    duration_is_upper_bound: bool = False,
) -> dict[str, Any]:
    """Persist terminal proof before leaving the result page.

    The activity-local ledger is read after closing this result. Persisting
    completion first lets recovery finish that read without replaying a batch.
    """

    from backend.db import engine

    batch_id = str(marker.get("batch_id") or "")
    if not batch_id:
        raise RuntimeError("兽渊终态确认缺少 batch_id")
    if int(terminal_scene) not in (382, 657):
        raise RuntimeError(f"兽渊终态确认场景无效：{terminal_scene}")
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None or activity.activity_type != "beast-abyss":
            raise RuntimeError("兽渊终态确认失去本期实例")
        instance_data = dict(activity.instance_data or {})
        state = dict(instance_data.get(state_key) or {})
        pending = state.get("pending_batch")
        if not isinstance(pending, Mapping) or str(pending.get("batch_id") or "") != batch_id:
            raise RuntimeError("兽渊终态确认与当前防重标记不一致")
        updated = dict(pending)
        if int(terminal_scene) == 657:
            proof = dict(native_completion or {})
            target = int(updated.get("target_explores") or 0)
            unit = 10 if dict(updated.get("settings") or {}).get("fast_auto") else 1
            if (not updated.get("start_click_intent_at") or target <= 0
                    or proof.get("auto_requested") is not False
                    or proof.get("requested_explores") != target
                    or not beast_abyss_completed_count_matches(target, proof.get("dispatched_explores"), unit)):
                raise RuntimeError("兽渊已关闭结果页缺少本批完整原生终态证据")
        if not bool(updated.get("terminal_confirmed")):
            updated.update(
                {
                    "terminal_confirmed": True,
                    "terminal_scene": int(terminal_scene),
                    "terminal_confirmed_at": datetime.now().astimezone().isoformat(
                        timespec="seconds"
                    ),
                    "duration_seconds": max(0.001, float(duration_seconds or 0.001)),
                    "duration_reliable": bool(duration_reliable),
                    "duration_is_upper_bound": bool(duration_is_upper_bound),
                    "native_completion": dict(native_completion) if native_completion is not None else None,
                }
            )
            state["pending_batch"] = updated
            instance_data[state_key] = state
            activity.instance_data = instance_data
            activity.updated_at = time.time()
            session.add(activity)
            session.commit()
            session.refresh(activity)
            updated = dict(
                dict(
                    dict(activity.instance_data or {}).get(
                        state_key
                    )
                    or {}
                ).get("pending_batch")
                or {}
            )
        if not bool(updated.get("terminal_confirmed")):
            raise RuntimeError("兽渊终态确认落库回读失败")
        return updated


def _seal_auto_batch_after(
    activity_id: str,
    marker: Mapping[str, Any],
    after: BeastAbyssResourceLedger,
    *,
    challenge_item_automatic: int,
    state_key: str = BEAST_ABYSS_INITIALIZATION_KEY,
    wallet_snapshot: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist the final wallet/rank ledger before the batch is settled.

    Recovery must use this sealed ledger instead of reading mutable game state
    again; otherwise unrelated activity between terminal confirmation and DB
    settlement could be charged to this measurement batch.
    """

    from backend.db import engine

    batch_id = str(marker.get("batch_id") or "")
    if not batch_id:
        raise RuntimeError("兽渊批次终值缺少 batch_id")
    if str(after.activity_instance_id) != str(activity_id):
        raise RuntimeError("兽渊批次终值与本期实例不一致")
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None or activity.activity_type != "beast-abyss":
            raise RuntimeError("兽渊批次终值失去本期实例")
        instance_data = dict(activity.instance_data or {})
        state = dict(instance_data.get(state_key) or {})
        pending = state.get("pending_batch")
        if not isinstance(pending, Mapping) or str(pending.get("batch_id") or "") != batch_id:
            raise RuntimeError("兽渊批次终值与当前防重标记不一致")
        updated = dict(pending)
        sealed_after = updated.get("after")
        if sealed_after is not None:
            if (
                dict(sealed_after) != _jsonable_dataclass(after)
                or int(updated.get("after_challenge_item_automatic") or 0)
                != int(challenge_item_automatic)
            ):
                raise RuntimeError("兽渊批次终值已经封存，拒绝覆盖")
            return updated
        updated.update({
            "after": _jsonable_dataclass(after),
            "after_challenge_item_automatic": int(challenge_item_automatic),
            "after_sealed_at": datetime.now().astimezone().isoformat(
                timespec="seconds"
            ),
        })
        state["pending_batch"] = updated
        instance_data[state_key] = state
        activity.instance_data = instance_data
        if wallet_snapshot is not None:
            from backend.core.fanxiu.activity.standard_observation import store_runtime_currency_fact

            wallet = dict(wallet_snapshot)
            if (wallet.get("source") != "runtime_memory"
                    or wallet.get("currency_type") != 14
                    or wallet.get("exchange_currency") != after.current_currency
                    or wallet.get("cumulative_currency") != after.cumulative_currency):
                raise RuntimeError("兽渊结算钱包事实与封存台账不一致")
            store_runtime_currency_fact(session, wallet)
            activity.current_currency = after.current_currency
            activity.cumulative_currency = after.cumulative_currency
            evidence = dict(activity.evidence or {})
            evidence["refresh_status"] = {
                **dict(evidence.get("refresh_status") or {}),
                "currency": "updated", "currency_stale": False,
                "currency_reason": "", "currency_captured_at": wallet["captured_at"],
            }
            activity.evidence = evidence
        activity.updated_at = time.time()
        session.add(activity)
        session.commit()
        session.refresh(activity)
        persisted = dict(
            dict(
                dict(activity.instance_data or {}).get(
                    state_key
                )
                or {}
            ).get("pending_batch")
            or {}
        )
        if dict(persisted.get("after") or {}) != _jsonable_dataclass(after):
            raise RuntimeError("兽渊批次终值落库回读失败")
        return persisted


def _read_settled_activity_rank_snapshot(
    context: Any,
    rank_activity_id: int,
    *,
    require_personal_score: bool,
    label: str,
    self_only: bool = False,
) -> Iterator[Any]:
    """Return two consecutive complete reads after one bounded settle window."""
    from backend.core.fanxiu.instrumentation.activity_rank_runtime import (
        prepare_activity_rank_runtime,
        read_activity_rank_runtime_snapshot,
        read_activity_rank_self_snapshot,
    )
    read_snapshot = read_activity_rank_self_snapshot if self_only else read_activity_rank_runtime_snapshot
    yield from context.wait_action_settle(2.0)
    snapshot: dict[str, Any] = {}
    stable_fingerprint: tuple[Any, ...] | None = None
    stable_reads = 0
    for _attempt in range(12):
        yield from context.wait_action_settle(1.0)
        snapshot = read_snapshot(rank_activity_id)
        if snapshot.get("error_code") in {
            "process_cache_miss",
            "root_cache_miss",
        }:
            loaded = prepare_activity_rank_runtime([rank_activity_id])
            if not loaded.get("ok"):
                snapshot = {"reason": loaded.get("reason")}
                continue
            snapshot = read_snapshot(rank_activity_id)
        raw_score = dict(snapshot.get("self_ranking") or {}).get("score")
        current_score = int(raw_score) if raw_score is not None else -1
        structurally_valid = bool(
            snapshot.get("ok")
            and snapshot.get("complete")
            and int(snapshot.get("rank_activity_id") or 0) == rank_activity_id
            and (not require_personal_score or current_score >= 0)
        )
        if not structurally_valid:
            stable_fingerprint = None
            stable_reads = 0
            continue
        self_ranking = dict(snapshot.get("self_ranking") or {})
        fingerprint = (
            current_score,
            self_ranking.get("rank"),
            self_ranking.get("role_id") or self_ranking.get("role_key"),
            int(snapshot.get("rank_list_size") or 0),
            int(snapshot.get("loaded_rank_count") or 0),
            int(snapshot.get("declared_rank_count") or 0),
        )
        if fingerprint == stable_fingerprint:
            stable_reads += 1
        else:
            stable_fingerprint = fingerprint
            stable_reads = 1
        if stable_reads >= 2:
            break
    else:
        raise RuntimeError(
            str(snapshot.get("reason") or f"{label} Runtime 快照未稳定")
        )
    return snapshot


def _settle_auto_batch(
    activity_id: str,
    marker: Mapping[str, Any],
    measurement: BeastAbyssBatchMeasurement,
    state_key: str = BEAST_ABYSS_INITIALIZATION_KEY,
    *,
    runtime_timings: Mapping[str, Any] | None = None,
) -> list[BeastAbyssBatchMeasurement]:
    """Append one batch and clear exactly its marker in one DB transaction."""

    from backend.db import engine

    batch_id = str(marker.get("batch_id") or "")
    if not batch_id:
        raise RuntimeError("兽渊未结批次缺少 batch_id")
    if (measurement.requested_explores != int(marker.get("target_explores") or 0)
            or not beast_abyss_completed_count_matches(measurement.requested_explores, measurement.completed_explores, measurement.native_batch_size)):
        raise RuntimeError("兽渊结算次数与授权不一致")
    marked_before = _ledger_from_dict(dict(marker.get("before") or {}))
    if (
        str(marked_before.activity_instance_id) != str(activity_id)
        or measurement.activity_instance_id != marked_before.activity_instance_id
        or measurement.shop_snapshot_key != marked_before.shop_snapshot_key
    ):
        raise RuntimeError("兽渊批次结算与授权基线身份不一致")
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None or activity.activity_type != "beast-abyss":
            raise RuntimeError("兽渊批次结算失去本期实例")
        instance_data = dict(activity.instance_data or {})
        state = dict(instance_data.get(state_key) or {})
        pending = state.get("pending_batch")
        settled_ids = [str(value) for value in state.get("settled_batch_ids") or ()]
        rows = [dict(item) for item in state.get("measurements") or ()]
        if batch_id in settled_ids:
            if isinstance(pending, Mapping) and str(pending.get("batch_id") or "") == batch_id:
                raise RuntimeError("兽渊批次已结算但防重标记未清除")
            stored = next((item for item in rows if item.get("batch_id") == batch_id), None)
            if stored is None or _measurement_from_dict(stored) != measurement:
                raise RuntimeError("兽渊重复结算内容冲突")
            return [_measurement_from_dict(item) for item in rows]
        if not isinstance(pending, Mapping) or str(pending.get("batch_id") or "") != batch_id:
            raise RuntimeError("兽渊批次结算与当前防重标记不一致")
        if not pending.get("terminal_confirmed") or not pending.get("after"):
            raise RuntimeError("兽渊批次缺少终态或封存台账，拒绝结算")
        rows.append({**_jsonable_dataclass(measurement), "batch_id": batch_id})
        if runtime_timings is not None:
            rows[-1]["runtime_timings"] = dict(runtime_timings)
        settled_measurements = [_measurement_from_dict(item) for item in rows]
        state.update({
            "status": "in_progress",
            "measurements": rows,
            "model": _jsonable_dataclass(
                build_beast_abyss_yield_scatter_model(settled_measurements)
            ),
            "settled_batch_ids": [*settled_ids, batch_id],
            "pending_batch": None,
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        })
        instance_data[state_key] = state
        activity.instance_data = instance_data
        activity.updated_at = time.time()
        session.add(activity)
        session.commit()
    return [_measurement_from_dict(item) for item in rows]


def _ensure_entry_surface(context: Any) -> Iterator[Any]:
    assets = DEFAULT_BEAST_ABYSS_NATIVE_AUTO_ASSETS
    accepted = (
        assets.home_scene_id,
        assets.explore_scene_id,
        assets.cutscene_scene_id,
        assets.skip_confirm_scene_id,
        assets.npc_entry_scene_id,
        assets.region_map_scene_id,
    )
    _wait_scene_match = yield from context.wait_scene(accepted, wait=5.0, required=False)
    (scene_id, _score, _frame) = (
        (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
        if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
    )
    if scene_id not in accepted:
        yield from context.go_scene(assets.home_scene_id)


def _close_auto_terminal(context: Any, scene_id: int | None) -> Iterator[Any]:
    assets = DEFAULT_BEAST_ABYSS_NATIVE_AUTO_ASSETS
    if scene_id != 382:
        raise RuntimeError(f"兽渊自动批次没有停在已验证终态：scene={scene_id!r}")
    _wait_scene_match = yield from context.wait_scene((382,), wait=5.0, required=False)
    (observed, _score, frame) = (
        (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
        if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
    )
    if observed != 382 or "点击屏幕关闭" not in context.ocr_text_in_shapes(
        382, ["关闭"], frame_data_url=frame,
    ).replace(" ", ""):
        raise RuntimeError("兽渊#382完成页缺少完整完成证据，拒绝关闭")
    context.click_shape_center(382, "关闭")
    for _attempt in range(20):
        yield from context.wait_action_settle(0.5)
        _wait_scene_match = yield from context.wait_scene((657, 382), wait=5.0, required=False)
        (observed, _score, _frame) = (
            (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
            if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
        )
        if observed in {657, 742}:
            # The result mask has closed even when a new defeat notice wins
            # the next frame. Settlement owns that independent interruption.
            return
    raise RuntimeError(f"兽渊完成页关闭后未到达探查页：实际场景#{observed}；保留已完成批次，禁止重放")


def _reach_beast_abyss_settlement(context: Any, assets: Any) -> Iterator[Any]:
    """Drain a confirmed batch's late notice and result before reading resources."""
    processed = set()
    scenes = [657, 742, assets.completed_notice_scene_id, *assets.terminal_scene_ids]
    for _ in range(len(scenes)):
        landing = yield from context.wait_scene_exact(
            scenes, timeout=12.0, label="兽渊批次：在探查页读取结算资源",
        )
        scene_id = landing.scene_id
        if scene_id == 657:
            return
        if scene_id in processed:
            raise RuntimeError(f"兽渊结算场景 #{scene_id} 未推进，保留已完成批次")
        processed.add(scene_id)
        if scene_id == assets.completed_notice_scene_id:
            text = context.ocr_text_in_shapes(
                scene_id, ["自动探查完成标识", "本次探查次数"],
                frame_data_url=landing.frame_data_url,
            )
            if classify_beast_abyss_auto_terminal(text) is not BeastAbyssAutoTerminal.COMPLETED:
                raise RuntimeError("兽渊结算提示未证明自动探查完成，保留现场")
            yield from context.wait_click_then_scene(
                scene_id, assets.completed_notice_confirm, *assets.terminal_scene_ids,
                657, 742, timeout=20.0, label="兽渊结算：确认延迟出现的完成提示",
            )
        elif scene_id in assets.terminal_scene_ids:
            yield from _close_auto_terminal(context, scene_id)
        elif scene_id == 742:
            from .beast_abyss_native_auto import dismiss_beast_abyss_defeat
            yield from dismiss_beast_abyss_defeat(context)
    raise RuntimeError("兽渊结算未回到探查页，保留已完成批次")


def _restore_confirmed_beast_abyss_settlement(context: Any, occurrence: Any, pending: Mapping) -> Iterator[Any]:
    """Re-enter only to read resources when a sealed batch lost its result UI."""
    if not pending.get("terminal_confirmed") or pending.get("after") is not None:
        return
    assets = DEFAULT_BEAST_ABYSS_NATIVE_AUTO_ASSETS
    scenes = [657, 742, assets.completed_notice_scene_id, *assets.terminal_scene_ids]
    landing = yield from context.wait_scene(scenes, wait=5.0, required=False)
    if landing is None or landing.scene_id not in scenes:
        yield from _enter_beast_abyss_occurrence_home(
            context, occurrence, label="兽渊已完成批次：恢复结算页面",
            anchor=datetime.now().astimezone(),
        )
        yield from enter_beast_abyss_explore(context, assets)


def stop_stalled_beast_abyss_batch(context: Any, activity_id: str, *, expected_batch_id: str) -> Iterator[Any]:
    """Stop a live formal batch without turning partial work into a yield sample.

    Persist stop intent before the UI action. Interrupted recovery must finish
    this operation instead of accepting the generic completed-screen text.
    """
    from backend.db import engine
    from backend.core.fanxiu.instrumentation.beast_abyss_runtime import read_beast_abyss_auto_progress_snapshot

    progress = read_beast_abyss_auto_progress_snapshot()
    fields = progress["auto_fields"]
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None or activity.activity_type != "beast-abyss":
            raise RuntimeError("兽渊停止操作缺少本期实例")
        data = dict(activity.instance_data or {})
        state = dict(data.get(BEAST_ABYSS_FORMAL_KEY) or {})
        marker = dict(state.get("pending_batch") or {})
        if not marker:
            matches = [item for item in state.get("aborted_batches") or []
                       if item.get("batch_id") == expected_batch_id
                       and item.get("terminal_reason") == "stalled_partial"]
            if len(matches) == 1 and not progress.get("auto_requested"):
                return matches[0]  # Stop committed; finish only safe exit.
        if (not marker or marker.get("batch_id") != expected_batch_id
                or int(fields.get("_MaxAutoExploreNum") or 0) != int(marker["target_explores"])):
            raise RuntimeError("运行批次与未结批次不一致，拒绝停止")
        marker.update(stop_intent_at=marker.get("stop_intent_at") or progress["captured_at"],
                      stop_progress=marker.get("stop_progress") or progress)
        state["pending_batch"] = marker
        data[BEAST_ABYSS_FORMAL_KEY] = state
        activity.instance_data = data
        session.add(activity)
        session.commit()
    match = yield from context.wait_scene([876, 382, 657], wait=5.0, required=False)
    if match is None:
        raise RuntimeError("停止意图已保存，当前页未识别，未点击")
    if match.scene_id in (876, 657) and 999 in progress["selected_type_ids"]:
        if not context.shape_visible(match.scene_id, "停止自动").check(context, context.cur_frame(update=True)).matched:
            raise RuntimeError("停止意图已保存，停止按钮未识别，未点击")
        context.click_shape_center(match.scene_id, "停止自动")
        yield from context.wait_action_settle(1.0)
        match = yield from context.wait_scene([382, 657], wait=5.0, required=False)
        if match is None:
            raise RuntimeError("停止未出现结算页，保留未结记录")
    if match.scene_id == 382:
        yield from _close_auto_terminal(context, 382)
    match = yield from context.wait_scene([657], wait=5.0, required=False)
    if match is None:
        raise RuntimeError("停止结算后未返回探查页，保留未结记录")
    after = read_beast_abyss_auto_progress_snapshot()
    if 999 in after["selected_type_ids"]:
        raise RuntimeError("停止后自动探查标记仍开启，保留未结批次")
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        ledger, budget = _read_ledger(activity, _load_detail(activity_id))
    before = _ledger_from_dict(marker["before"])
    if (ledger.activity_instance_id != before.activity_instance_id
            or ledger.cumulative_currency < before.cumulative_currency
            or ledger.personal_score < before.personal_score):
        raise RuntimeError("停止后本期资源事实不一致，保留未结批次")
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        data = dict(activity.instance_data or {})
        state = dict(data.get(BEAST_ABYSS_FORMAL_KEY) or {})
        pending = dict(state.get("pending_batch") or {})
        if pending.get("batch_id") != marker.get("batch_id"):
            raise RuntimeError("停止后批次标记发生变化")
        aborted = {**pending, "terminal_reason": "stalled_partial", "stopped_progress": after,
                   "recovery_resources": _jsonable_dataclass(ledger),
                   "recovery_wallet": budget["baseline"]["wallet"],
                   "observed_auto_explores": int(marker["stop_progress"]["auto_fields"].get("_AutoExploreNum") or 0)}
        state.update(pending_batch=None, status="interrupted", terminal_reason="stalled_partial",
                     aborted_batches=[*(state.get("aborted_batches") or []), aborted])
        data[BEAST_ABYSS_FORMAL_KEY] = state
        activity.instance_data = data
        session.add(activity)
        session.commit()
    return aborted


def retire_beast_abyss_lost_session_batch(context: Any, activity_id: str, *, expected_batch_id: str):
    """Archive an unverifiable formal batch after native session counters vanished.

    Explicit repair only: require the exact pending identity, idle exploration
    page, absent native batch counters and fresh same-occurrence resources.
    Never replay its input or infer a completed count from currency gains.
    The next formal invocation replans the deficit from the live wallet.
    """
    from backend.db import engine
    from backend.core.fanxiu.instrumentation.beast_abyss_runtime import read_beast_abyss_auto_progress_snapshot

    yield from context.wait_scene_exact([657], timeout=10.0)
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None or activity.activity_type != "beast-abyss":
            raise RuntimeError("兽渊恢复缺少精确活动实例")
        state = dict(dict(activity.instance_data or {}).get(BEAST_ABYSS_FORMAL_KEY) or {})
        marker = dict(state.get("pending_batch") or {})
        if marker.get("batch_id") != expected_batch_id or not marker.get("start_click_intent_at"):
            raise RuntimeError("兽渊恢复批次身份或启动证据不符")
        if marker.get("terminal_confirmed") or marker.get("after") or marker.get("stop_intent_at"):
            raise RuntimeError("兽渊存在可恢复结算或停止证据，应使用原恢复入口")
        after, budget = _read_ledger(activity, _load_detail(activity_id))
    progress = read_beast_abyss_auto_progress_snapshot()
    if (progress.get("requested_explores") is not None
            or progress.get("dispatched_explores") is not None):
        raise RuntimeError("兽渊原生批次计数仍存在或正在运行，不能归档为会话丢失")
    # OpenAutoCheck (999) is server-persisted and survives process death;
    # the client counters/timers do not. HelpView creates a fresh run only
    # after setting both counters and explicitly opening StopAutoView. An
    # orphaned flag is not a live batch. Require the real idle page and no
    # visible stop control as independent proof; never toggle native memory.
    idle = yield from context.wait_scene_exact([657], timeout=10.0)
    if context.shape_visible(657, '停止自动').check(context, idle.frame_data_url).matched:
        raise RuntimeError('兽渊仍有可见停止自动控件，保留未结批次')
    before = _ledger_from_dict(marker["before"])
    if (after.activity_instance_id != before.activity_instance_id
            or after.cumulative_currency < before.cumulative_currency
            or after.personal_score < before.personal_score):
        raise RuntimeError("兽渊会话恢复的实例或累计事实不一致")
    archived = {**marker, "terminal_reason": "session_counters_lost",
                "completed_explores": None, "recovery_progress": progress,
                "orphaned_auto_flag": bool(progress.get('auto_requested')),
                "recovery_resources": _jsonable_dataclass(after),
                "recovery_wallet": budget["baseline"]["wallet"]}
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        data = dict(activity.instance_data or {})
        state = dict(data.get(BEAST_ABYSS_FORMAL_KEY) or {})
        if dict(state.get("pending_batch") or {}).get("batch_id") != expected_batch_id:
            raise RuntimeError("兽渊恢复期间未结批次已变化")
        state.update(pending_batch=None, status="in_progress", terminal_reason="session_counters_lost",
                     aborted_batches=[*(state.get("aborted_batches") or []), archived])
        data[BEAST_ABYSS_FORMAL_KEY] = state
        activity.instance_data = data
        session.add(activity)
        session.commit()
    return {"status": "reconciled", "batch_id": expected_batch_id,
            "completed_explores": None, "current_currency": after.current_currency,
            "cumulative_currency": after.cumulative_currency,
            "message": "旧批次计数丢失，保留未确认记录；未生成完整收益样本，按当前钱包重规划"}


def _record_beast_abyss_resource_stop(activity_id, marker, *, state_key, terminal_scene, evidence=None):
    """Keep failed-batch evidence without inventing a complete yield sample."""
    from backend.db import engine
    with Session(engine) as session:
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None or activity.activity_type != "beast-abyss":
            raise RuntimeError("兽渊资源终态失去本期实例")
        data = dict(activity.instance_data or {})
        state = dict(data.get(state_key) or {})
        pending = state.get("pending_batch")
        if not pending or pending.get("batch_id") != marker.get("batch_id"):
            raise RuntimeError("兽渊资源终态与授权批次不一致")
        aborted = {**pending, "terminal_reason": "resource_exhausted", "terminal_scene": terminal_scene}
        if evidence is not None:
            aborted["terminal_evidence"] = evidence
        state.update(pending_batch=None, status="unavailable", terminal_reason="resource_exhausted",
                     aborted_batches=[*(state.get("aborted_batches") or []), aborted])
        data[state_key] = state
        activity.instance_data = data
        session.add(activity)
        session.commit()


def _natural_clear_stop_evidence(activity, detail, request, before):
    from backend.core.fanxiu.instrumentation.beast_abyss_runtime import read_beast_abyss_auto_progress_snapshot

    if request.auto_use_explore_items:
        return None
    native = read_beast_abyss_auto_progress_snapshot()
    if not stopped_natural_clear_progress(native, request.requested_explores):
        return None
    after, budget = _read_ledger(activity, detail)
    cost = int(budget["capacity"]["explore_cost"])
    if after.explore_items < before.explore_items or after.explore_points >= cost:
        return None
    return {"completed_explores": native["dispatched_explores"], "remaining_points": after.explore_points,
            "explore_cost": cost, "after": _jsonable_dataclass(after)}


def _execute_or_recover_auto_batch(
    context: Any,
    activity: FanxiuExchangeActivity,
    detail: Any,
    request: BeastAbyssNativeAutoRequest,
    *,
    pending: Mapping[str, Any] | None,
    state_key: str = BEAST_ABYSS_INITIALIZATION_KEY,
    preflight: tuple[BeastAbyssResourceLedger, dict[str, Any]] | None = None,
    before_arm: Callable[[], None] | None = None,
) -> Iterator[Any]:
    """Run/recover either phase using its isolated authorization journal."""

    iteration_started = time.perf_counter()
    runtime_timings: dict[str, Any] = {"recovered": pending is not None}
    assets = DEFAULT_BEAST_ABYSS_NATIVE_AUTO_ASSETS
    prepared_here = pending is None
    observed_duration_seconds: float | None = None
    observed_duration_reliable = False
    if pending is None:
        runtime_timings['memory_before_configuration'] = require_beast_auto_memory_headroom()
        from backend.core.fanxiu.activity.exchange_challenge_planning import GAMEPLAY_RANK_MINIMUM_BATCH
        if (request.auto_use_explore_items and not request.measurement
                and request.requested_explores < GAMEPLAY_RANK_MINIMUM_BATCH):
            raise ValueError("兽渊主动补档批次至少100次，禁止配置或启动小批次")
        # BeastexplodeMgr owns the live score shown on #657. The generic
        # ActivityrankMgr cache requires unrelated navigation and must not
        # replace these activity-local facts during batch measurement.
        ready = yield from context.wait_scene_exact([657, 658], timeout=10.0,
                                                   label="兽渊批次：在活动内读取前置资源")
        runtime_timings["started_on_settings"] = ready.scene_id == assets.help_view_scene_id
        # The formal planner just read these facts in this same attempt.
        # Reuse them for configuration; the start guard still obtains a new
        # ledger after all GUI changes and before granting click intent.
        before, budget = preflight if preflight is not None else _read_ledger(activity, detail)
        explore_config = dict(budget["count_configs"][1])
        challenge_config = dict(budget["count_configs"][2])
        if request.measurement:
            if int(budget["capacity"]["explore_attempts_with_items"]) < 100:
                raise BeastAbyssBatchResourceInsufficient("兽渊首次100次探查资源不足，本轮pass")
            plan_beast_abyss_measurement_batch(
                before, hierarchy_consume=int(budget["capacity"]["max_explore_cost"]),
                explore_item_automatic=int(explore_config.get("automatic") or 0),
                challenge_item_automatic=int(challenge_config.get("automatic") or 0))
        capacity = budget["capacity"]
        available = (int(capacity["explore_attempts_with_items"]) if request.auto_use_explore_items
                     else before.explore_points // int(capacity["explore_cost"]))
        if available < request.requested_explores:
            raise BeastAbyssBatchResourceInsufficient("兽渊规划后探查资源减少，整轮停止")
        request = replace(
            request,
            maximum_explores=available,
        )
        if ready.scene_id == assets.help_view_scene_id:
            # Fresh batch: opening this panel can reset its count. Configure
            # the new plan here; only an already-armed batch is read-only.
            settings = yield from configure_beast_abyss_native_auto_settings(context, assets, request)
        else:
            settings = yield from prepare_beast_abyss_native_auto(
                context, assets, request, explore_ready=True,
            )
        if settings.requested_explores != request.requested_explores:
            raise RuntimeError("兽渊配置次数与本轮规划不一致，未授权启动")
        # Configuration can take minutes. Recheck live scheduling after it,
        # while no batch identity or start intent has yet been granted.
        if before_arm is not None:
            before_arm()
        runtime_timings['memory_before_authorization'] = require_beast_auto_memory_headroom()
        marker = _arm_auto_batch(str(activity.id), before, settings, state_key=state_key)
        runtime_timings["prepare_seconds"] = time.perf_counter() - iteration_started
    else:
        marker = dict(pending)
        if marker.get("stop_intent_at"):
            raise RuntimeError("兽渊批次有停止意图，须先完成停滞恢复，不能记作完整批次")
        if int(marker.get("target_explores") or 0) != request.requested_explores:
            raise RuntimeError("兽渊未结批次次数与初始化契约不一致")
        before = _ledger_from_dict(dict(marker.get("before") or {}))
        settings = BeastAbyssAutoSettings(**dict(marker.get("settings") or {}))

    terminal_scene = int(marker.get("terminal_scene") or 0) or None
    if not bool(marker.get("terminal_confirmed")):
        _wait_scene_match = yield from context.wait_scene((assets.help_view_scene_id, assets.completed_notice_scene_id, assets.explore_scene_id, *assets.terminal_scene_ids), wait=5.0, required=False)
        (scene_id, _score, frame) = (
            (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
            if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
        )
        if (int(marker.get("protocol_version") or 0) >= 2
                and not marker.get("start_click_intent_at")
                and scene_id != assets.help_view_scene_id):
            raise RuntimeError("兽渊未记录启动意图却已离开配置页，不能归因到本批次")
        if scene_id == assets.help_view_scene_id:
            guard_started = time.perf_counter()
            current, _ = _read_ledger(
                activity,
                detail,
                personal_score_override=before.personal_score,
                personal_rank_object_identity_override=(
                    before.personal_rank_object_identity
                ),
            )
            if before.hierarchy != current.hierarchy:
                _retire_unstarted_hierarchy_change(str(activity.id), marker, before, current, state_key=state_key)
            validate_beast_abyss_unstarted_ledger(before, current)
            current_settings = read_beast_abyss_native_auto_settings(
                context, assets, measurement=request.measurement
            )
            if current_settings != settings:
                raise RuntimeError("兽渊未结批次#658配置已变化，禁止重复点击")
            if not prepared_here and int(marker.get("protocol_version") or 0) < 2:
                raise RuntimeError("兽渊旧批次启动状态不确定，禁止重复点击")
            marker = _record_auto_batch_start_intent(
                str(activity.id), marker, state_key=state_key, before=current
            )
            before = current
            runtime_timings["start_guard_seconds"] = time.perf_counter() - guard_started
            started_at = time.perf_counter()
            result = yield from run_prepared_beast_abyss_native_auto(
                context, assets, request, settings
            )
            observed_duration_seconds = max(0.001, time.perf_counter() - started_at)
            observed_duration_reliable = True
            runtime_timings["native_and_confirmation_seconds"] = observed_duration_seconds
            if result.terminal is BeastAbyssAutoTerminal.RESOURCE_EXHAUSTED:
                evidence = None
                if result.scene_id == assets.explore_scene_id and not request.auto_use_explore_items:
                    evidence = _natural_clear_stop_evidence(activity, detail, request, before)
                    if evidence is None:
                        raise RuntimeError("兽渊自然体力终态回读不完整，保留未结批次")
                _record_beast_abyss_resource_stop(str(activity.id), marker, state_key=state_key,
                                                 terminal_scene=result.scene_id, evidence=evidence)
                if result.scene_id == 382:
                    yield from _close_auto_terminal(context, 382)
                raise BeastAbyssBatchResourceInsufficient("兽渊运行中资源耗尽；记录未完整批次，本轮pass")
            if result.terminal is not BeastAbyssAutoTerminal.COMPLETED:
                raise RuntimeError(f"兽渊批次未完整完成，保留授权证据：{result.terminal}")
            terminal_scene = result.scene_id
        elif scene_id == assets.completed_notice_scene_id:
            terminal = classify_beast_abyss_auto_terminal(context.ocr_text_in_shapes(
                662, ["自动探查完成标识", "本次探查次数"], frame_data_url=frame,
            ))
            if terminal is not BeastAbyssAutoTerminal.COMPLETED:
                raise RuntimeError("兽渊#662完成弹窗缺少完整完成证据；保留标记")
            landed = yield from context.wait_click_then_scene(
                assets.completed_notice_scene_id,
                assets.completed_notice_confirm,
                *assets.terminal_scene_ids,
                assets.explore_scene_id,
                assets.running_scene_id,
                timeout=20.0,
                label="兽渊初始化恢复：确认完成弹窗进入结果页",
            )
            terminal_scene = int(getattr(landed, "id", landed))
            if terminal_scene == assets.running_scene_id:
                from backend.core.fanxiu.instrumentation.beast_abyss_runtime import read_beast_abyss_auto_progress_snapshot
                progress = read_beast_abyss_auto_progress_snapshot()
                if (progress.get("auto_requested")
                        or progress.get("requested_explores") != request.requested_explores
                        or not beast_abyss_completed_count_matches(request.requested_explores,
                            progress.get("dispatched_explores"), 10 if settings.fast_auto else 1)):
                    raise RuntimeError("兽渊恢复完成弹窗后批次计数不符，保留结果层")
                yield from context.wait_click_then_scene(
                    assets.running_scene_id, "上方背景关闭", assets.explore_scene_id, timeout=20.0)
                terminal_scene = assets.explore_scene_id
        elif scene_id == assets.explore_scene_id and marker.get("start_click_intent_at"):
            evidence = _natural_clear_stop_evidence(activity, detail, request, before)
            if evidence is not None:
                _record_beast_abyss_resource_stop(str(activity.id), marker, state_key=state_key,
                                                 terminal_scene=scene_id, evidence=evidence)
                raise BeastAbyssBatchResourceInsufficient("兽渊自然体力已用尽，原批次已核账")
            # A completed native result can already have been dismissed by the
            # operator. The shared live counter gate below must still prove
            # this exact authorized batch finished; never replay its start.
            terminal_scene = int(scene_id)
        elif scene_id in assets.terminal_scene_ids:
            # #382 是多玩法共用结算页；通用 OCR 只读「关闭」身份，兽渊
            # 恢复必须显式读取本业务标题，不能据此误判已展示的终态缺失。
            terminal = classify_beast_abyss_auto_terminal(context.ocr_text_in_shapes(
                382, ["兽渊探查结束", "关闭"], frame_data_url=frame,
            ) if scene_id == 382 else context.ocr_text(frame))
            if terminal is BeastAbyssAutoTerminal.RESOURCE_EXHAUSTED:
                _record_beast_abyss_resource_stop(str(activity.id), marker, state_key=state_key,
                                                 terminal_scene=scene_id)
                yield from _close_auto_terminal(context, int(scene_id))
                raise BeastAbyssBatchResourceInsufficient("兽渊恢复时确认资源耗尽，本轮pass")
            if terminal is not BeastAbyssAutoTerminal.COMPLETED:
                raise RuntimeError(
                    "兽渊未结批次已离开#658，但终态未证明完整完成；保留标记"
                )
            terminal_scene = int(scene_id)
        else:
            raise RuntimeError(
                "兽渊未结批次既不在#658也无已验证终态；保留标记并拒绝重放"
            )
        from backend.core.fanxiu.instrumentation.beast_abyss_runtime import read_beast_abyss_auto_progress_snapshot
        native_completion = read_beast_abyss_auto_progress_snapshot()
        native_batch_size = 10 if settings.fast_auto else 1
        if (native_completion.get("requested_explores") != request.requested_explores
                or native_completion.get("auto_requested")
                or not beast_abyss_completed_count_matches(request.requested_explores,
                    native_completion.get("dispatched_explores"), native_batch_size)):
            raise RuntimeError(
                f"兽渊结算完成次数尚未证明完整批次：目标{request.requested_explores}，"
                f"终态计数{native_completion.get('dispatched_explores')}，保留终态与标记")
        duration_is_upper_bound = False
        if not observed_duration_reliable and marker.get("start_click_intent_epoch"):
            # Includes interrupted observation time; safe for time capacity,
            # excluded from exact speed fitting. Never invent game-only time.
            elapsed = time.time() - float(marker["start_click_intent_epoch"])
            if elapsed > 0:
                observed_duration_seconds = elapsed
                duration_is_upper_bound = True
        marker = _confirm_auto_batch_terminal(
            str(activity.id),
            marker,
            terminal_scene=int(terminal_scene or 0),
            duration_seconds=observed_duration_seconds,
            duration_reliable=observed_duration_reliable,
            state_key=state_key,
            native_completion=native_completion,
            duration_is_upper_bound=duration_is_upper_bound,
        )
    sealed_after = marker.get("after")
    settlement_started = time.perf_counter()
    if sealed_after is None:
        yield from _reach_beast_abyss_settlement(context, assets)
        after, after_budget = _read_ledger(activity, detail)
        challenge_config = dict(after_budget["count_configs"][2])
        marker = _seal_auto_batch_after(
            str(activity.id),
            marker,
            after,
            challenge_item_automatic=int(challenge_config.get("automatic") or 0),
            state_key=state_key,
            wallet_snapshot=after_budget["baseline"]["wallet"],
        )
    else:
        after = _ledger_from_dict(dict(sealed_after))
        challenge_config = {
            "automatic": int(marker.get("after_challenge_item_automatic") or 0)
        }
    if not request.auto_use_explore_items and after.explore_items < before.explore_items:
        raise RuntimeError("兽渊自然体力批次观察到探查符减少，保留凭证")
    measurement = measure_beast_abyss_completed_batch(
        before,
        after,
        requested_explores=request.requested_explores,
        completed_explores=int((marker.get("native_completion") or {}).get("dispatched_explores") or request.requested_explores),
        duration_seconds=max(0.001, float(marker.get("duration_seconds") or 0.001)),
        challenge_item_automatic=int(challenge_config.get("automatic") or 0),
        duration_reliable=bool(marker.get("duration_reliable")),
        native_batch_size=10 if marker.get("native_completion") and settings.fast_auto else 1,
        duration_is_upper_bound=bool(marker.get("duration_is_upper_bound")),
    )
    runtime_timings["settlement_seconds"] = time.perf_counter() - settlement_started
    runtime_timings["total_seconds"] = time.perf_counter() - iteration_started
    measurements = _settle_auto_batch(
        str(activity.id), marker, measurement, state_key=state_key,
        runtime_timings=runtime_timings,
    )
    return measurements


def run_beast_abyss_measurement_batch(
    context: Any,
    activity: FanxiuExchangeActivity,
    detail: Any,
    *,
    pending: Mapping[str, Any] | None = None,
) -> Iterator[Any]:
    """Run or recover one self-contained 100-explore measurement batch.

    The unit owns configuration, Runtime before/after ledgers, native-auto
    terminal handling, durable settlement, and scatter-model refresh.  It does
    not navigate to ranking pages or claim task rewards.
    """

    request = BeastAbyssNativeAutoRequest(
        auto_use_explore_items=True,
        measurement=True,
        requested_explores=BEAST_ABYSS_MEASUREMENT_EXPLORES,
    )
    return (yield from _execute_or_recover_auto_batch(
        context,
        activity,
        detail,
        request,
        pending=pending,
    ))


def read_beast_abyss_challenge_state(occurrence: Any) -> dict[str, Any]:
    """Read exact-occurrence recovery state before any navigation is attempted."""
    from backend.db import engine

    with Session(engine) as session:
        activities = list(session.exec(select(FanxiuExchangeActivity).where(
            FanxiuExchangeActivity.activity_type == "beast-abyss",
            FanxiuExchangeActivity.instance_key == occurrence.instance_key,
        )).all())
        if not activities:
            return {}
        activity = validate_beast_abyss_occurrence(occurrence, activities)
        data = dict(activity.instance_data or {})
        return {"initialization": dict(data.get(BEAST_ABYSS_INITIALIZATION_KEY) or {}),
                "formal": dict(data.get(BEAST_ABYSS_FORMAL_KEY) or {}),
                "manual": dict(data.get("beast_abyss_manual_clear") or {}),
                "auto_clear": {key: dict(value) for key, value in data.items()
                               if key.startswith("beast_abyss_auto_clear:") and isinstance(value, Mapping)}}


def read_beast_abyss_initialization_state(occurrence: Any) -> dict[str, Any]:
    """Compatibility projection of the occurrence's initialization journal."""
    return read_beast_abyss_challenge_state(occurrence).get("initialization", {})


def replenish_authorized_beast_explore_batch(context, activity, detail, occurrence, payload, *, explores):
    """Fund one full batch only for owner-authorized, exact live occurrences.

    Never leave an unsettled batch to visit the bag. Callers use this only
    before a first start or after a completed batch has been reconciled.
    """
    keys = payload.get('beast_abyss_explore_supply_instance_keys', [])
    if not isinstance(keys, list) or any(not isinstance(key, str) for key in keys):
        raise ValueError('兽渊探查符补给授权须为精确实例列表')
    # Owner seq1482 makes shortage exchange a standing gameplay-rank policy.
    # Retain validation of legacy exact-instance payloads and explicit opt-out.
    if payload.get('gameplay_rank_shortage_exchange', True) is False:
        return False
    now = datetime.now().astimezone()
    if not occurrence.start_at <= now < occurrence.end_at:
        raise RuntimeError('兽渊补给已不在本期真实挑战窗口')
    from .beast_abyss_supply import (
        required_beast_explore_stock, ensure_beast_explore_stock)
    before, budget = _read_ledger(activity, detail)
    config = budget['count_configs'][1]
    if int(config.get('supplement_item_id') or 0) != 30050000:
        raise RuntimeError('兽渊探查资源身份不符，禁止兑换')
    required = required_beast_explore_stock(
        explores=explores, points=before.explore_points,
        points_per_item=int(config.get('automatic') or 0),
        cost_per_explore=int(budget['capacity']['max_explore_cost']))
    requests = [(30050000, before.explore_items, required, ensure_beast_explore_stock)]
    from backend.core.fanxiu.data_annotation.kernel_scheduler_control import record_world_discovery
    changed = False
    for item_id, current, stock, supply in requests:
        if current >= stock:
            continue
        supplied = yield from supply(context, required_stock=stock)
        if int(supplied.get('stock_after') or 0) < stock:
            raise RuntimeError('兽渊补给没有满足当前整轮资源缺口')
        record_world_discovery(f'beast-abyss-supply:{occurrence.instance_key}:{item_id}',
            {**supplied, 'required_stock': stock, 'planned_explores': explores,
             'captured_at': datetime.now().astimezone().isoformat()})
        changed = True
    if not changed:
        return False
    yield from _enter_beast_abyss_occurrence_home(
        context, occurrence, label='兽渊补给后返回', anchor=datetime.now().astimezone())
    yield from enter_beast_abyss_explore(context, DEFAULT_BEAST_ABYSS_NATIVE_AUTO_ASSETS)
    return True


def execute_beast_abyss_initialization_checkpoint(
    runner: Any,
    ctx: dict[str, Any],
    payload: dict[str, Any],
    stop_event: threading.Event,
    *,
    occurrence: Any,
) -> Iterator[Any]:
    activity = _load_activity(occurrence)
    initialization = dict(
        dict(activity.instance_data or {}).get(BEAST_ABYSS_INITIALIZATION_KEY) or {}
    )
    if _initialization_state_complete(
        initialization,
        expected_activity_id=str(activity.id),
    ):
        return {
            "status": "completed",
            "phase": "initialization",
            "performed_actions": False,
            "message": "兽渊本期初始化已完成",
            "initialization": initialization,
        }
    context = runner._behavior_tree_context(
        ctx,
        ctx.get("asset_tree_path"),
        stop_event=stop_event,
    )
    pending = initialization.get("pending_batch")
    if not isinstance(pending, Mapping) and not initialization.get("measurements"):
        now = datetime.now().astimezone()
        cutoff = min(occurrence.end_at.timestamp(), now.replace(hour=21, minute=0, second=0, microsecond=0).timestamp())
        if time.time() >= cutoff - 90:
            return {"status": "unavailable", "outcome": "pass", "achieved": False,
                    "message": "兽渊首次100次快速运行窗口不足，本轮pass"}
    try:
        detail = _load_detail(activity.id)
    except BeastAbyssShopSnapshotMissing:
        formal = dict(dict(activity.instance_data or {}).get(BEAST_ABYSS_FORMAL_KEY) or {})
        if isinstance(pending, Mapping) or initialization.get("measurements") or formal.get("pending_batch"):
            # A prior batch binds its result to the existing snapshot and may
            # still own the screen. Never replace that evidence by navigating.
            raise
        detail = yield from _collect_beast_abyss_occurrence_shop(
            context, occurrence, str(activity.id),
        )
    # A settled sample authorizes reward reconciliation, not a saved GUI
    # cursor. Another completed Job may have returned to the world meanwhile.
    # Keep a currently visible reward page; otherwise enter this occurrence
    # afresh without buying another measurement batch.
    if not isinstance(pending, Mapping) and initialization.get("measurements"):
        reward_entry = yield from context.wait_scene([535, 657, 664], wait=5.0, required=False)
        if reward_entry is None or int(reward_entry.scene_id or 0) not in {535, 657, 664}:
            from backend.core.fanxiu.data_annotation.tasks.beast_abyss_native_auto import (
                dismiss_beast_abyss_defeat,
            )
            yield from dismiss_beast_abyss_defeat(context)
            yield from _enter_beast_abyss_occurrence_home(
                context, occurrence, label="兽渊初始化奖励续验",
                anchor=datetime.now().astimezone(),
            )
    if not isinstance(pending, Mapping) and not initialization.get("measurements"):
        from backend.core.fanxiu.data_annotation.tasks.beast_abyss_native_auto import (
            dismiss_beast_abyss_defeat,
        )
        # A failed count configuration has no armed batch and leaves #658
        # open. It is already a stable entry to the same full batch provider;
        # do not treat that dialog as an unknown world skin and click 日程.
        ready = yield from context.wait_scene([657, 658], wait=5.0, required=False)
        if ready is None or ready.scene_id not in (657, 658):
            yield from dismiss_beast_abyss_defeat(context)
            yield from _enter_beast_abyss_occurrence_home(
                context,
                occurrence,
                label="兽渊10:00初始化",
                anchor=datetime.now().astimezone(),
            )
            yield from enter_beast_abyss_explore(
                context, DEFAULT_BEAST_ABYSS_NATIVE_AUTO_ASSETS
            )
    measurements = [
        _measurement_from_dict(item)
        for item in initialization.get("measurements") or ()
        if isinstance(item, Mapping)
    ]
    # One completed sample is sufficient; preserve historical points and
    # recover the existing authorization before considering another run.
    first_rewards = initialization.get("first_reward_check")
    if isinstance(pending, Mapping) or not measurements:
        if isinstance(pending, Mapping):
            yield from _restore_confirmed_beast_abyss_settlement(context, occurrence, pending)
        else:
            yield from replenish_authorized_beast_explore_batch(
                context, activity, detail, occurrence, payload, explores=100)
        try:
            measurements = yield from run_beast_abyss_measurement_batch(
                context, activity, detail,
                pending=pending if isinstance(pending, Mapping) else None)
        except BeastAbyssBatchResourceInsufficient as exc:
            if not payload.get("stay_in_activity"):
                yield from context.go_scene(34)
            return {"status": "unavailable", "outcome": "pass", "phase": "initialization",
                    "achieved": False, "message": str(exc)}
    # Save the sample before reward collection; a retry never buys sample #2.
    _persist_initialization_progress(
        activity.id,
        measurements,
        completed=False,
        first_reward_check=(
            first_rewards if isinstance(first_rewards, Mapping) else None
        ),
    )
    final_rewards = yield from claim_beast_abyss_task_rewards(context, activity_id=occurrence.activity_id)
    state = _persist_initialization_progress(
        activity.id,
        measurements,
        completed=True,
        first_reward_check=(
            first_rewards if isinstance(first_rewards, Mapping) else None
        ),
        final_reward_check=final_rewards,
    )
    model = build_beast_abyss_yield_scatter_model(measurements)
    return {
        "status": "completed",
        "message": f"兽渊10:00初始化完成：{len(measurements)} 批双 y 建模",
        "phase": "initialization",
        "performed_actions": True,
        "batch_count": len(measurements),
        "scatter_points": list(model.points),
        "initialization": state,
        "first_batch_rewards": first_rewards,
        "final_rewards": final_rewards,
    }


def execute_beast_abyss_formal_checkpoint(
    runner: Any, ctx: dict[str, Any], payload: dict[str, Any], stop_event: threading.Event,
    *, occurrence: Any,
) -> Iterator[Any]:
    """First 100 → rewards → next commodity, using the durable batch journal."""
    activity = _load_activity(occurrence)
    initialization = dict(dict(activity.instance_data or {}).get(BEAST_ABYSS_INITIALIZATION_KEY) or {})
    formal = dict(dict(activity.instance_data or {}).get(BEAST_ABYSS_FORMAL_KEY) or {})
    if not _initialization_state_complete(initialization, expected_activity_id=str(activity.id)):
        if formal.get("pending_batch"):
            raise RuntimeError("兽渊正式未结批次存在但初始化证据缺失，保留现场")
        initial = yield from execute_beast_abyss_initialization_checkpoint(
            runner, ctx, payload, stop_event, occurrence=occurrence)
        if initial.get("status") != "completed":
            return initial
        activity = _load_activity(occurrence)
    initial_rows = _initialization_measurements(activity)
    formal_rows = _formal_measurements(activity)
    context = runner._behavior_tree_context(ctx, ctx.get("asset_tree_path"), stop_event=stop_event)
    pending = formal.get("pending_batch")
    if payload.get('retire_lost_session_batch_id'):
        # Explicit maintenance recovery through the original Job. Native
        # counters vanished after process death: the provider proves exact
        # identity, idle exploration and monotonic same-period resources.
        # It archives unknown work without manufacturing a completed sample.
        yield from _enter_beast_abyss_occurrence_home(
            context, occurrence, label='兽渊进程退出后账本核对', anchor=datetime.now().astimezone())
        yield from enter_beast_abyss_explore(context, DEFAULT_BEAST_ABYSS_NATIVE_AUTO_ASSETS)
        receipt = yield from retire_beast_abyss_lost_session_batch(
            context, str(activity.id), expected_batch_id=str(payload['retire_lost_session_batch_id']))
        yield from context.go_scene(34)
        return {'status': 'pending', 'achieved': False, 'phase': 'formal_session_reconciled',
                'retry_at': datetime.fromtimestamp(time.time() + 30).astimezone().isoformat(),
                'message': receipt['message'], 'reconciliation': receipt}
    if payload.get("stop_stalled_batch_id"):
        aborted = yield from stop_stalled_beast_abyss_batch(
            context, str(activity.id), expected_batch_id=str(payload["stop_stalled_batch_id"]))
        yield from context.go_scene(34)
        return {"status": "pending", "outcome": "pass", "achieved": False,
                "retry_at": datetime.fromtimestamp(time.time() + 30).astimezone().isoformat(),
                "phase": "formal_partial_stop", "aborted_batch": aborted,
                "message": "停滞部分批次已停止并核对本期余额；未记作完整收益样本，须重新规划缺口"}
    results = []
    stale_event_recoveries = 0
    # Prefer quick exploration with skipped animation. Ordinary-mode timing
    # research must not override the user's production preference. Already
    # armed batches retain their recorded settings and are settled once.
    prefer_fast_auto = True
    native_batch_size = 10 if prefer_fast_auto else 1
    for _ in range(max(1, min(200, int(payload.get("max_formal_batches") or 80)))):
        if stop_event.is_set():
            raise InterruptedError()
        detail = _load_detail(activity.id)
        if pending:
            yield from _restore_confirmed_beast_abyss_settlement(context, occurrence, pending)
            request = BeastAbyssNativeAutoRequest(auto_use_explore_items=True, measurement=False,
                fast_auto=bool(dict(pending.get("settings") or {}).get("fast_auto", True)),
                skip_animation=bool(dict(pending.get("settings") or {}).get("skip_animation", True)),
                requested_explores=int(pending["target_explores"]))
            try:
                formal_rows = yield from _execute_or_recover_auto_batch(
                    context, activity, detail, request, pending=pending, state_key=BEAST_ABYSS_FORMAL_KEY)
            except BeastAbyssBatchReplan as exc:
                yield from context.go_scene(34)
                return {'status': 'pending', 'achieved': False, 'phase': 'formal_replan',
                        'retry_at': datetime.fromtimestamp(time.time() + 30).astimezone().isoformat(),
                        'message': str(exc)}
            except BeastAbyssBatchResourceInsufficient as exc:
                if not payload.get("stay_in_activity"):
                    yield from context.go_scene(34)
                return {"status": "unavailable", "outcome": "pass", "achieved": False,
                        "message": str(exc)}
            pending = None
            continue
        from backend.core.fanxiu.data_annotation.kernel_scheduler_control import (
            read_scheduler_batch_admission, read_scheduler_research_batch_admission)
        scheduler_task_id = str(payload.get('__scheduler_task_id') or '').strip()

        def current_admission(seconds: float) -> dict[str, Any]:
            admission = (read_scheduler_batch_admission(task_id=scheduler_task_id,
                batch_seconds=seconds, release_seconds=120.0) if scheduler_task_id else
                read_scheduler_research_batch_admission(batch_seconds=seconds, release_seconds=120.0))
            if admission['admitted'] and time.time() + seconds + 120 >= min(
                occurrence.end_at.timestamp(),
                float(payload.get('yield_before_epoch') or float('inf')),
                datetime.now().astimezone().replace(hour=21, minute=0, second=0, microsecond=0).timestamp()):
                return {'admitted': False, 'reason': '完整批次超出授权时窗',
                        'retry_at': datetime.now().astimezone().isoformat()}
            return admission

        # Before navigation or supply, ensure even the minimum authorized
        # batch fits. Pending native batches above always settle first.
        timing = next((row for row in reversed([*initial_rows, *formal_rows])
            if (row.duration_reliable or row.duration_is_upper_bound)
            and row.native_batch_size == native_batch_size), None)
        admission = current_admission(300 + (100 + native_batch_size - 1) *
            (timing.seconds_per_explore if timing is not None else 180.0))
        if not admission['admitted']:
            state = _persist_formal_progress(activity.id, initial_rows, formal_rows,
                status="pending", terminal_reason="scheduler_yield")
            yield from context.go_scene(34)
            return {"status": "pending", "outcome": "pass", "achieved": False,
                    "phase": "formal", "performed_actions": bool(results),
                    "yield_reason": "higher_priority_trigger",
                    "message": "兽渊下一整批覆盖实时工程触发时间，未导航或补给并安全让位",
                    "admission": admission, "retry_at": admission['retry_at'],
                    "formal": state, "batches": results}
        current = yield from context.wait_scene([657, 658], wait=5.0, required=False)
        if current is None or current.scene_id not in (657, 658):
            yield from _enter_beast_abyss_occurrence_home(
                context, occurrence, label="兽渊10:05逐档挑战", anchor=datetime.now().astimezone())
            yield from enter_beast_abyss_explore(context, DEFAULT_BEAST_ABYSS_NATIVE_AUTO_ASSETS)
        # Task rewards are collected after the first 100-run initialization
        # and at the shared 21:30 checkpoint, never between formal batches.
        before, budget = _read_ledger(activity, detail)
        explore_config, challenge_config = (dict(budget["count_configs"][i]) for i in (1, 2))
        latest = (formal_rows or initial_rows)[-1]
        if latest.new_currency <= 0:
            state = _persist_formal_progress(activity.id, initial_rows, formal_rows,
                status="unavailable", terminal_reason="zero_currency_yield")
            yield from context.go_scene(34)
            return {"status": "retained", "outcome": "pass", "achieved": False,
                    "formal": state, "message": "兽渊最新完整批次兑币收益为零；保留样本并停止外推，须调查真实收益条件"}
        reliable_timing = next((row for row in reversed([*initial_rows, *formal_rows])
                                if (row.duration_reliable or row.duration_is_upper_bound)
                                and row.native_batch_size == native_batch_size), None)
        plan = plan_beast_abyss_formal_batch(
            before, latest, _rebase_formal_exchange_plan(detail, before),
            timing_measurement=reliable_timing,
            now=datetime.now().astimezone(), activity_end_at=occurrence.end_at,
            native_batch_size=native_batch_size,
            # Until this mode has an actual sample, budget the 180-second
            # no-progress watchdog for each exploration. Do not borrow fast
            # mode timing. This may defer a whole tier to a longer safe slot.
            admission_seconds_per_explore=(180.0 if reliable_timing is None and latest.native_batch_size != native_batch_size else None),
            explore_item_automatic=int(explore_config.get("automatic") or 0),
            challenge_item_automatic=int(challenge_config.get("automatic") or 0),
            hierarchy_consume=int(budget["capacity"]["max_explore_cost"]),
            # 空闲研发可由调用方给出下一项工程作业的截止时间；只准入能
            # 完整结算的批次；另留300秒覆盖配置、结算及安全离场。
            # 补档批次不复查任务奖励，不再计入三页领奖预算。
            # 此预算不写成测速样本，也不截断或缩小已授权批次。
            available_seconds=max(0, min(occurrence.end_at.timestamp(),
                float(payload.get("yield_before_epoch") or float("inf")),
                datetime.now().astimezone().replace(hour=21, minute=0, second=0, microsecond=0).timestamp())
                - time.time() - 300))
        plan_payload = _jsonable_dataclass(plan)
        calibrating = (not prefer_fast_auto and bool(payload.get("calibrate_normal_mode"))
                       and reliable_timing is None
                       and plan.remaining_target_explores > 0
                       and plan.reason in ("next_batch", "time_insufficient")
                       and min(occurrence.end_at.timestamp(),
                               float(payload.get("yield_before_epoch") or float("inf"))) - time.time() >= 390
                       and plan.capacity >= 1)
        # Explicit R&D can accept one new, ordinary-mode exploration to learn
        # timing. It is a separate whole atomic batch, not truncation/replay
        # of an armed tier batch, and never completes the remaining tier.
        if calibrating:
            plan_payload.update(purpose="normal_mode_timing_probe", configured_explores=1)
        if plan.requested_explores <= 0 and not calibrating:
            supply_window = max(0, min(occurrence.end_at.timestamp(),
                float(payload.get('yield_before_epoch') or float('inf')),
                datetime.now().astimezone().replace(hour=21, minute=0, second=0, microsecond=0).timestamp())
                - time.time() - 300)
            if (plan.reason == 'resource_insufficient' and plan.remaining_target_explores > 0
                    and reliable_timing is not None
                    and reliable_timing.seconds_per_explore > 0
                    and (plan.remaining_target_explores + native_batch_size - 1) * reliable_timing.seconds_per_explore <= supply_window):
                supplied = yield from replenish_authorized_beast_explore_batch(
                    context, activity, detail, occurrence, payload,
                    explores=plan.remaining_target_explores + native_batch_size - 1)
                if supplied:
                    continue  # Re-read all facts and replan the whole tier.
            if plan.status == "deferred":
                state = _persist_formal_progress(activity.id, initial_rows, formal_rows,
                    status="deferred", terminal_reason=plan.reason, last_plan=plan_payload)
                if not payload.get("stay_in_activity"):
                    yield from context.go_scene(34)
                # This day's checkpoint is done; the occurrence is not. The
                # next day's formal checkpoint re-reads the wallet and sample.
                return {"status": "retained", "outcome": "deferred", "achieved": False,
                        "phase": "formal", "performed_actions": bool(results),
                        "message": f"兽渊最高档保留至活动最后一天（{plan.unlock_at}），今日逐档补足结束",
                        "plan": plan_payload, "formal": state, "batches": results}
            completed = plan.status == "completed"
            waiting = plan.reason in {"time_insufficient", "duration_unknown"}
            state = _persist_formal_progress(activity.id, initial_rows, formal_rows,
                status="completed" if completed else "pending" if waiting else "unavailable", terminal_reason=plan.reason, last_plan=plan_payload)
            if not payload.get("stay_in_activity"):
                yield from context.go_scene(34)
            return {"status": "completed" if completed else "unavailable", "outcome": plan.status,
                    "achieved": completed, "phase": "formal", "performed_actions": bool(results),
                    "message": ("兽渊全部有限兑换档次预算已满足" if completed else
                                f"兽渊下一档{plan.target_tier}：{plan.reason}；需{plan.remaining_target_explores}次，"
                                f"可用{plan.capacity}次，缺{plan.deficit}次，本轮pass"),
                    "plan": plan_payload, "formal": state, "batches": results}
        _persist_formal_progress(activity.id, initial_rows, formal_rows,
            status="in_progress", last_plan=plan_payload)
        request = BeastAbyssNativeAutoRequest(auto_use_explore_items=True, measurement=False,
            requested_explores=1 if calibrating else plan.requested_explores, maximum_explores=plan.explore_capacity,
            fast_auto=prefer_fast_auto,
            skip_animation=prefer_fast_auto,
            player_events=bool(payload.get("player_events", True)))
        try:
            native_seconds = (request.requested_explores + native_batch_size - 1) * (
                reliable_timing.seconds_per_explore if reliable_timing is not None else 180.0)

            def require_current_boundary(*, configuration_seconds: float = 0.0) -> None:
                # A scheduled attempt retains its own priority and excludes
                # itself. Manual AI research yields to every engineering job.
                admission = current_admission(native_seconds + configuration_seconds)
                if not admission['admitted']:
                    raise BeastAbyssBatchYield(admission)

            require_current_boundary(configuration_seconds=300.0)
            formal_rows = yield from _execute_or_recover_auto_batch(
                context, activity, detail, request, pending=None, state_key=BEAST_ABYSS_FORMAL_KEY,
                preflight=(before, budget), before_arm=require_current_boundary)
        except BeastAbyssBatchReplan as exc:
            yield from context.go_scene(34)
            return {'status': 'pending', 'achieved': False, 'phase': 'formal_replan',
                    'retry_at': datetime.fromtimestamp(time.time() + 30).astimezone().isoformat(),
                    'message': str(exc)}
        except BeastAbyssAutoStalled:
            # A dead boss can remain in the client's challenge queue. Seal the
            # partial batch first; only the exact unique zero-HP/no-CD event
            # may be reconciled. Replan from the live wallet, never replay n.
            if stale_event_recoveries >= 2:
                raise
            from .beast_abyss_native_auto import clear_stale_beast_monster_event
            from backend.core.fanxiu.instrumentation.beast_abyss_runtime import read_beast_abyss_auto_progress_snapshot
            from backend.core.fanxiu.data_annotation.kernel_scheduler_control import record_world_discovery
            live = read_beast_abyss_auto_progress_snapshot(include_events=True)
            ids = live.get('last_challenge_ids') or []
            marker = read_beast_abyss_challenge_state(occurrence)['formal'].get('pending_batch') or {}
            if len(ids) != 1 or not marker.get('batch_id'):
                raise
            aborted = yield from stop_stalled_beast_abyss_batch(
                context, str(activity.id), expected_batch_id=marker['batch_id'])
            recovered = yield from clear_stale_beast_monster_event(context, expected_event_id=int(ids[0]))
            record_world_discovery(f"beast-stale-event:{marker['batch_id']}",
                {**recovered, 'batch_id': marker['batch_id'], 'partial_batch': aborted})
            stale_event_recoveries += 1
            results.append({'partial_batch': aborted, 'stale_event_recovery': recovered})
            continue
        except BeastAbyssBatchYield as exc:
            state = _persist_formal_progress(activity.id, initial_rows, formal_rows,
                status="pending", terminal_reason="scheduler_yield", last_plan=plan_payload)
            yield from context.go_scene(34)
            return {"status": "pending", "outcome": "pass", "achieved": False,
                    "phase": "formal", "performed_actions": bool(results),
                    "yield_reason": "higher_priority_trigger",
                    "message": "下一兽渊整批覆盖工程实时触发时间，未启动并安全让位",
                    "admission": exc.admission, "retry_at": exc.admission['retry_at'],
                    "formal": state, "plan": plan_payload, "batches": results}
        except BeastAbyssBatchResourceInsufficient as exc:
            state = _persist_formal_progress(activity.id, initial_rows, formal_rows,
                status="unavailable", terminal_reason="resource_insufficient", last_plan=plan_payload)
            if not payload.get("stay_in_activity"):
                yield from context.go_scene(34)
            return {"status": "unavailable", "outcome": "pass", "achieved": False,
                    "message": str(exc), "formal": state, "plan": plan_payload}
        state = _persist_formal_progress(activity.id, initial_rows, formal_rows,
            status="in_progress", last_plan=plan_payload)
        results.append({"plan": plan_payload, "measurement": _jsonable_dataclass(formal_rows[-1])})
        if calibrating:
            yield from context.go_scene(34)
            return {"status": "retained", "outcome": "pass", "achieved": False,
                    "phase": "normal_mode_timing_probe", "formal": state, "batches": results,
                    "message": "普通模式单次原子批次已真实结算；下一档缺口仍待按新实测重算"}
    if not payload.get("stay_in_activity"):
        yield from context.go_scene(34)
    return {"status": "pending", "outcome": "pass", "achieved": False,
            "retry_at": datetime.fromtimestamp(time.time() + 30).astimezone().isoformat(),
            "message": "兽渊本次逐档轮数达到安全上限，保留完整批次后重规划"}


def execute_beast_abyss_auto_clear_checkpoint(
    runner: Any,
    ctx: dict[str, Any],
    payload: dict[str, Any],
    stop_event: threading.Event,
    *,
    occurrence: Any,
) -> Iterator[Any]:
    del payload
    now = datetime.now().astimezone(occurrence.end_at.tzinfo)
    cutover = now.replace(hour=21, minute=30, second=0, microsecond=0)
    state_key = f"beast_abyss_auto_clear:{now.date().isoformat()}"
    state = read_beast_abyss_challenge_state(occurrence)
    if any(state.get(key, {}).get("pending_batch") for key in ("initialization", "formal", "manual")):
        raise RuntimeError("兽渊存在其他未结探查批次，禁止穿插自动清理")
    clear_states = state.get("auto_clear", {})
    if any(value.get("pending_batch") for key, value in clear_states.items() if key != state_key):
        raise RuntimeError("兽渊存在其他日期未结的自动清理批次")
    pending = clear_states.get(state_key, {}).get("pending_batch")
    activity = _load_activity(occurrence)
    detail = _load_detail(activity.id)
    context = runner._behavior_tree_context(
        ctx,
        ctx.get("asset_tree_path"),
        stop_event=stop_event,
    )
    def require_window():
        if not occurrence.start_at <= datetime.now().astimezone() < min(cutover, occurrence.end_at):
            raise RuntimeError("兽渊自动挑战窗口已关闭，禁止启动新批次")

    if pending is None:
        require_window()
        yield from _enter_beast_abyss_occurrence_home(context, occurrence, label="兽渊20:45清理")
        yield from enter_beast_abyss_explore(context, DEFAULT_BEAST_ABYSS_NATIVE_AUTO_ASSETS)
    measurements = []
    for _ in range(8):
        preflight = None
        if pending is None:
            ledger, budget = _read_ledger(activity, detail)
            attempts = ledger.explore_points // int(budget["capacity"]["explore_cost"])
            if attempts == 0:
                yield from context.go_scene(34)
                return {"status": "completed", "phase": "auto_clear",
                        "performed_actions": bool(measurements), "remaining_points": ledger.explore_points,
                        "completed_explores": sum(m.completed_explores for m in measurements),
                        "message": "兽渊20:45自然体力清理已核验"}
            require_window()
            preflight = (ledger, budget)
            fast = attempts >= 10 and datetime.now().astimezone().hour < 21
            if fast:
                attempts -= attempts % 10
            before_items = ledger.explore_items
        else:
            attempts = int(pending["target_explores"])
            fast = bool(pending["settings"]["fast_auto"])
            if pending["settings"]["auto_use_explore_items"]:
                raise RuntimeError("兽渊自动清理未结批次的探查符设置不符")
            if not pending.get("start_click_intent_at"):
                require_window()
            before_items = int(pending["before"]["explore_items"])
        request = BeastAbyssNativeAutoRequest(
            auto_use_explore_items=False, measurement=False, requested_explores=attempts,
            fast_auto=fast, skip_animation=fast,
        )
        try:
            measurements = yield from _execute_or_recover_auto_batch(
                context, activity, detail, request, pending=pending, state_key=state_key,
                preflight=preflight, before_arm=require_window,
            )
        except BeastAbyssBatchResourceInsufficient:
            ledger, budget = _read_ledger(activity, detail)
            if ledger.explore_items < before_items or ledger.explore_points >= int(budget["capacity"]["explore_cost"]):
                raise
            yield from context.go_scene(34)
            return {"status": "completed", "phase": "auto_clear", "remaining_points": ledger.explore_points,
                    "message": "兽渊自动探查以体力耗尽结束，已核验无剩余可探查次数"}
        pending = None
    raise RuntimeError("兽渊自然体力清理超过有界批次，尚未完成")


def execute_beast_abyss_reward_checkpoint(runner, ctx, payload, stop_event, *, occurrence):
    """21:30只补查任务奖励；与探查及兑换档次独立。"""
    state = read_beast_abyss_challenge_state(occurrence)
    if (any(state.get(key, {}).get("pending_batch") for key in ("initialization", "formal"))
            or any(value.get("pending_batch") for value in state.get("auto_clear", {}).values())):
        raise RuntimeError("兽渊存在未结探查批次，先结算，不能穿插领奖")
    context = runner._behavior_tree_context(ctx, ctx.get("asset_tree_path"), stop_event=stop_event)
    yield from _enter_beast_abyss_occurrence_home(context, occurrence,
        label="兽渊21:30补查领奖", anchor=datetime.now().astimezone())
    rewards = yield from claim_beast_abyss_task_rewards(context, activity_id=occurrence.activity_id)
    if not rewards.get("checked") or rewards.get("remaining_claimable"):
        raise RuntimeError("兽渊21:30补查领奖未收敛")
    yield from context.go_scene(34)
    return {"status": "completed", "message": "兽渊21:30补查领奖完成", "rewards": rewards}


def execute_beast_abyss_manual_clear_checkpoint(
    runner: Any,
    ctx: dict[str, Any],
    payload: dict[str, Any],
    stop_event: threading.Event,
    *,
    occurrence: Any,
) -> Iterator[Any]:
    del payload
    activity = _load_activity(occurrence)
    context = runner._behavior_tree_context(
        ctx,
        ctx.get("asset_tree_path"),
        stop_event=stop_event,
    )
    from .beast_abyss_manual import clear_manual_exploration

    if (datetime.now().astimezone() >= occurrence.end_at
            or dict(activity.instance_data or {}).get("beast_abyss_manual_clear", {}).get("pending_action")):
        return (yield from clear_manual_exploration(context, occurrence, activity))
    yield from _enter_beast_abyss_occurrence_home(
        context, occurrence, label="兽渊21:50手动清理", anchor=datetime.now().astimezone())
    yield from enter_beast_abyss_explore(
        context,
        DEFAULT_BEAST_ABYSS_NATIVE_AUTO_ASSETS,
    )
    return (yield from clear_manual_exploration(context, occurrence, activity))


def store_beast_abyss_final_rankings(activity_id: str) -> dict[str, Any]:
    """Persist freshly loaded personal and team ranking facts for one occurrence."""

    from backend.core.fanxiu.activity.beast_abyss import (
        collect_and_store_beast_abyss_activity,
    )
    from backend.db import engine
    from backend.models import FanxiuExchangeActivity, FanxiuExchangeRanking

    with Session(engine) as session:
        detail = collect_and_store_beast_abyss_activity(
            session,
            activity_id=activity_id,
            collect_runtime_shop=False,
            collect_runtime_rank=True,
            collect_related_runtime_ranks=True,
        )
        session.flush()
        rows = session.exec(
            select(FanxiuExchangeRanking).where(
                FanxiuExchangeRanking.activity_id == activity_id
            )
        ).all()
        counts = {
            scope: sum(row.ranking_scope == scope for row in rows)
            for scope in ("personal", "team")
        }
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None:
            raise RuntimeError("兽渊收尾：最终榜单写入后无法回读活动实例")
        evidence = dict(activity.evidence or {})
        current_related = {
            str(value)
            for value in evidence.get("current_related_ranking_scopes") or []
        }
        refreshed_scopes = {
            str(value)
            for value in dict(evidence.get("refresh_status") or {}).get(
                "ranking_scopes"
            ) or []
        }
        if counts["personal"] <= 0 or "personal" not in refreshed_scopes:
            raise RuntimeError("兽渊收尾：最终个人榜没有成功更新")
        if (
            counts["team"] <= 0
            or "team" not in current_related
            or "team" not in refreshed_scopes
        ):
            raise RuntimeError("兽渊收尾：最终团队榜没有成功更新为本期事实")
        session.commit()
        return {
            "activity_id": activity_id,
            "personal_count": counts["personal"],
            "team_count": counts["team"],
            "captured_at": str(detail.captured_at or ""),
        }


def _refresh_beast_abyss_rank_tabs(
    context: Any,
    *,
    personal_rank_activity_id: int,
    team_rank_activity_id: int,
) -> Iterator[Any]:
    """Load both #537 tabs and read complete snapshots after each tab click."""

    from backend.core.fanxiu.instrumentation.activity_rank_runtime import (
        prepare_activity_rank_runtime,
        read_activity_rank_runtime_snapshot,
    )

    refreshed: dict[str, dict[str, Any]] = {}
    for scope, shape, rank_id in (
        ("personal", "个人", int(personal_rank_activity_id)),
        ("team", "团队", int(team_rank_activity_id)),
    ):
        before = read_activity_rank_runtime_snapshot(rank_id)
        before_object_identity = (
            str(before.get("runtime_object_identity") or "")
            if before.get("ok") and before.get("complete")
            else ""
        )
        context.click_shape_center(537, shape)
        snapshot = yield from _read_settled_activity_rank_snapshot(
            context,
            rank_id,
            require_personal_score=False,
            label=f"兽渊收尾：{shape}榜",
        )
        refreshed[scope] = {
            "rank_activity_id": rank_id,
            "before_runtime_object_identity": before_object_identity,
            "runtime_object_identity": str(
                snapshot.get("runtime_object_identity") or ""
            ),
            "runtime_object_reused": bool(
                before_object_identity
                and before_object_identity
                == str(snapshot.get("runtime_object_identity") or "")
            ),
            "self_ranking": dict(snapshot.get("self_ranking") or {}),
            "rank_list_size": int(snapshot.get("rank_list_size") or 0),
            "captured_at": str(snapshot.get("captured_at") or ""),
        }
    both_rank_ids = [
        int(personal_rank_activity_id),
        int(team_rank_activity_id),
    ]
    loaded = prepare_activity_rank_runtime(both_rank_ids)
    loaded_ids = {
        int(value) for value in loaded.get("loaded_activity_ids") or []
    }
    if not loaded.get("ok") or not set(both_rank_ids).issubset(loaded_ids):
        raise RuntimeError(
            str(loaded.get("reason") or "兽渊收尾：两个榜单无法同时保留到写入阶段")
        )
    for scope, rank_id in (
        ("personal", int(personal_rank_activity_id)),
        ("team", int(team_rank_activity_id)),
    ):
        retained = read_activity_rank_runtime_snapshot(rank_id)
        if (
            not retained.get("ok")
            or not retained.get("complete")
            or int(retained.get("rank_activity_id") or 0) != rank_id
        ):
            raise RuntimeError(f"兽渊收尾：{scope}榜在联合写入前已经失效")
        refreshed[scope]["retained_for_persistence"] = True
    return refreshed


def refresh_beast_abyss_final_rankings(
    context: Any,
    *,
    activity_id: str,
    personal_rank_activity_id: int,
    team_rank_activity_id: int,
) -> Iterator[Any]:
    """Load both #537 tabs before persisting the final occurrence snapshot."""

    yield from _refresh_beast_abyss_rank_tabs(
        context,
        personal_rank_activity_id=personal_rank_activity_id,
        team_rank_activity_id=team_rank_activity_id,
    )
    return store_beast_abyss_final_rankings(activity_id)


def execute_beast_abyss_rank_refresh_probe(
    runner: Any,
    ctx: dict[str, Any],
    stop_event: threading.Event,
    *,
    occurrence: Any,
) -> Iterator[Any]:
    """Refresh this occurrence's two rank tabs without challenge or persistence."""

    activity = _load_activity(occurrence)
    rank_identities = dict(
        dict(activity.evidence or {}).get("rank_scope_identities") or {}
    )
    personal_rank_activity_id = int(
        dict(rank_identities.get("personal") or {}).get("runtime_rank_activity_id")
        or 0
    )
    team_rank_activity_id = int(
        dict(rank_identities.get("team") or {}).get("runtime_rank_activity_id")
        or 0
    )
    if personal_rank_activity_id <= 0 or team_rank_activity_id <= 0:
        raise RuntimeError("兽渊榜单刷新探针：本期实例缺少个人榜或团队榜 Runtime 身份")

    context = runner._behavior_tree_context(
        ctx,
        ctx.get("asset_tree_path"),
        stop_event=stop_event,
    )
    try:
        home_scene_id = yield from _enter_beast_abyss_occurrence_home(
            context,
            occurrence,
            label="兽渊榜单刷新探针",
        )
        yield from context.wait_click_then_scene(
            home_scene_id,
            "兽渊榜",
            537,
            timeout=20.0,
            label="兽渊榜单刷新探针：进入榜单",
        )
        refreshed = yield from _refresh_beast_abyss_rank_tabs(
            context,
            personal_rank_activity_id=personal_rank_activity_id,
            team_rank_activity_id=team_rank_activity_id,
        )
    finally:
        try:
            yield from context.go_scene(34)
        except Exception as cleanup_error:
            runner._log(
                "warning",
                f"兽渊榜单刷新探针：返回世界失败：{cleanup_error}",
            )
    return {
        "status": "completed",
        "phase": "rank_refresh_probe",
        "activity_id": str(activity.id),
        "rankings": refreshed,
    }


def _enter_beast_abyss_occurrence_home(
    context: Any,
    occurrence: Any,
    *,
    label: str,
    anchor: datetime | None = None,
) -> Iterator[Any]:
    """Enter the exact persisted occurrence instead of today's default card."""

    from backend.core.fanxiu.data_annotation.schedule_navigation import (
        select_schedule_activity,
    )

    current_moment = datetime.now().astimezone()

    end_at = getattr(occurrence, "end_at", None)
    close_at = getattr(occurrence, "close_at", None)
    settlement = bool(
        end_at is not None
        and close_at is not None
        and end_at < current_moment < close_at
    )
    expected_home_scene_id = 696 if settlement else 535

    # A stopped purchase leaves the shared detail dialog open. Recognize it
    # explicitly so reentry uses its close/navigation Shapes, not the world
    # shortcut intended for an unrecognized world skin.
    _wait_scene_match = yield from context.wait_scene(scenes=[34, 535, 696, 536, 566, 66, 657, 658], wait=5.0, required=False)
    (scene_id, _score, frame) = (
        (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
        if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
    )
    if scene_id == expected_home_scene_id:
        return expected_home_scene_id
    if scene_id == 657 and not settlement:
        yield from context.wait_click_then_scene(
            657, "返回", 535, timeout=20.0,
            label=f"{label}：探查页返回兽渊封面",
        )
        return 535
    if scene_id != 66:
        if scene_id is None:
            # World skins and transient world overlays can hide #34's OCR
            # identity while its global schedule entry remains fixed.  The
            # click is safe only as a narrowly scoped recovery and #66 is
            # still required immediately afterwards.
            context.click_shape(34, "日程", frame_data_url=frame)
            yield from context.wait_action_settle(1.5)
            yield from context.wait_scene(
                [66],
                wait=30.0,
                label=f"{label}：等待日程页",
            )
        else:
            yield from context.go_scene(34)
            yield from context.go_scene(66)
    target_anchor = anchor or occurrence.end_at.replace(
        hour=12, minute=0, second=0, microsecond=0
    )
    day_offset = (target_anchor.date() - current_moment.date()).days
    if settlement:
        # Scoring endTime closes challenges, while closePanelTime still
        # authorizes this exact shop/ranking panel. The existing panel API
        # owns carousel and fresh GUI alignment; never spoof an earlier time
        # to get through the active-calendar selector.
        from backend.core.fanxiu.activity.runtime_schedule import read_fanxiu_activity_runtime_schedule
        from backend.core.fanxiu.activity.ranking_lifecycle import discover_ranking_occurrences
        from backend.core.fanxiu.data_annotation.schedule_cards import enter_schedule_occurrence_panel

        schedule = read_fanxiu_activity_runtime_schedule(allow_discovery=True, force_refresh=True)
        exact = [item for item in discover_ranking_occurrences(schedule)
                 if item.instance_key == occurrence.instance_key
                 and item.cross_count == occurrence.cross_count]
        if len(exact) != 1:
            raise RuntimeError(f"{label}：结算面板本期身份无法唯一回读")
        selected = yield from enter_schedule_occurrence_panel(
            context, schedule, activity_id=int(occurrence.activity_id),
            runtime_id=str(occurrence.runtime_id), now=current_moment,
        )
        if str(dict(selected.get("task") or {}).get("key") or "") != f"{occurrence.activity_id}:{occurrence.runtime_id}":
            raise RuntimeError(f"{label}：结算卡片回读身份与本期不一致")
    else:
        selected = yield from select_schedule_activity(
            context,
            r"兽渊探秘",
            day_offset=day_offset,
            enter=True,
            require_runtime_alignment=True,
            expected_activity_id=int(occurrence.activity_id),
            expected_runtime_id=str(occurrence.runtime_id),
            expected_cross_count=int(occurrence.cross_count),
            now=current_moment,
        )
        if not str(getattr(selected, "runtime_key", "") or ""):
            raise RuntimeError(f"{label}：#66 未回读精确 Runtime 实例标识")
    landing = yield from context.wait_scene(
        [expected_home_scene_id],
        wait=30.0,
        label=(
            f"{label}：等待兽渊结算主页"
            if settlement
            else f"{label}：等待兽渊活动主页"
        ),
    )
    if landing is None or int(landing.scene_id) != expected_home_scene_id:
        raise RuntimeError(f"{label}：尚未确认本期兽渊主页 #{expected_home_scene_id}")
    return expected_home_scene_id


def _collect_beast_abyss_occurrence_shop(
    context: Any, occurrence: Any, activity_id: str,
) -> Iterator[Any]:
    """Persist the exact shop without exchanging; the caller owns navigation out."""
    from backend.core.fanxiu.activity.beast_abyss import collect_and_store_beast_abyss_shop
    from backend.db import engine

    home_scene_id = yield from _enter_beast_abyss_occurrence_home(
        context, occurrence, label="兽渊宝阁采集",
    )
    match = yield from context.wait_click_then_scene(
        home_scene_id, "兑换宝阁", 536, timeout=20.0,
        label="兽渊宝阁采集：进入兑换宝阁",
    )
    if match.id != 536:
        raise RuntimeError("兽渊宝阁采集：未到达兑换宝阁，保留现场")
    with Session(engine) as session:
        detail = collect_and_store_beast_abyss_shop(session, activity_id=activity_id)
        _validate_initialization_detail(detail, activity_id)
        session.commit()
    return detail


def execute_beast_abyss_daily_reconcile_checkpoint(
    runner: Any,
    ctx: dict[str, Any],
    stop_event: threading.Event,
    *,
    occurrence: Any,
    captured_at: datetime,
    required_fact_watermark: datetime,
    stay_in_activity: bool = False,
) -> Iterator[Any]:
    """Collect the exact occurrence's shop after its gameplay entry opens.

    Shop collection is independent of rank-page loading. A previously saved
    complete shop covering this checkpoint is reusable; otherwise collect it
    before recording the shared reconciliation observation. Never challenge,
    exchange, or overwrite initialization state in this maintenance phase.
    """
    from backend.core.fanxiu.activity.exchange_event import list_exchange_activity_snapshot
    from backend.core.fanxiu.activity.ranking_reconcile import (
        reconcile_ranking_occurrence,
        seed_ranking_occurrence,
    )
    from backend.db import engine

    watermark = required_fact_watermark
    if watermark.tzinfo is None:
        watermark = watermark.astimezone()
    with Session(engine) as session:
        activity = seed_ranking_occurrence(
            session, occurrence, captured_at=captured_at.isoformat(timespec="seconds"),
        )
        activity_id = str(activity.id)
        detail = list_exchange_activity_snapshot(
            session, activity_type="beast-abyss", activity_id=activity_id,
        ).selected_activity
        snapshot_time = None
        try:
            snapshot_time = datetime.fromisoformat(str(detail.shop_snapshot_captured_at or ""))
            if snapshot_time.tzinfo is None:
                snapshot_time = snapshot_time.astimezone()
        except ValueError:
            pass
        shop_ready = bool(detail.shop_items and snapshot_time and snapshot_time >= watermark)
        session.commit()

    context = None
    if not shop_ready:
        context = runner._behavior_tree_context(
            ctx, ctx.get("asset_tree_path"), stop_event=stop_event,
        )
        yield from _collect_beast_abyss_occurrence_shop(context, occurrence, activity_id)
    with Session(engine) as session:
        result = reconcile_ranking_occurrence(
            session, occurrence,
            captured_at=captured_at.isoformat(timespec="seconds"),
            required_fact_watermark=watermark,
            collect_live_facts=False,
        )
        session.commit()
    if str(result.get("activity_id") or "") != activity_id:
        raise RuntimeError("兽渊宝阁采集：结果切换到其他活动实例")
    if context is not None and not stay_in_activity:
        yield from context.go_scene(34)
    return result


def execute_beast_abyss_exchange_tail_checkpoint(
    runner: Any,
    ctx: dict[str, Any],
    payload: dict[str, Any],
    stop_event: threading.Event,
    *,
    occurrence: Any,
    exchange_only: bool = False,
) -> Iterator[Any]:
    from backend.core.fanxiu.data_annotation.tasks.beast_abyss_exchange import (
        execute_beast_abyss_exchange,
    )

    if exchange_only:
        from backend.core.fanxiu.activity.ranking_lifecycle import occurrence_prayer_exchange_window_contains
        if not occurrence_prayer_exchange_window_contains(occurrence, datetime.now().astimezone()):
            raise RuntimeError('兽渊祈愿前置兑换不在周日22:30窗口')
    activity = _load_activity(occurrence)
    rank_identities = dict(
        dict(activity.evidence or {}).get("rank_scope_identities") or {}
    )
    personal_rank_activity_id = int(
        dict(rank_identities.get("personal") or {}).get("runtime_rank_activity_id")
        or 0
    )
    team_rank_activity_id = int(
        dict(rank_identities.get("team") or {}).get("runtime_rank_activity_id")
        or 0
    )
    if not exchange_only and (personal_rank_activity_id <= 0 or team_rank_activity_id <= 0):
        raise RuntimeError("兽渊尾日：旧实例缺少个人榜或团队榜 Runtime 身份")
    context = runner._behavior_tree_context(
        ctx,
        ctx.get("asset_tree_path"),
        stop_event=stop_event,
    )
    home_scene_id = yield from _enter_beast_abyss_occurrence_home(
        context,
        occurrence,
        label="兽渊尾日",
    )
    yield from context.wait_click_then_scene(
        home_scene_id,
        "兑换宝阁",
        536,
        timeout=20.0,
        label="兽渊尾日：进入兑换宝阁",
    )
    result = yield from execute_beast_abyss_exchange(
        runner,
        ctx,
        activity_id=str(activity.id),
        stop_event=stop_event,
    )
    if exchange_only:
        yield from context.go_scene(34)
        return {**dict(result), 'status': 'completed', 'phase': 'prayer_preclose'}
    yield from context.wait_click_then_scene(
        536,
        "兽渊榜",
        537,
        timeout=20.0,
        label="兽渊尾日：进入最终榜单",
    )
    final_rankings = yield from refresh_beast_abyss_final_rankings(
        context,
        activity_id=str(activity.id),
        personal_rank_activity_id=personal_rank_activity_id,
        team_rank_activity_id=team_rank_activity_id,
    )
    context.click_shape_center(537, "返回")
    landing = yield from context.wait_scene(
        [34],
        wait=20.0,
        label="兽渊尾日：榜单同步后返回世界",
    )
    if landing is None or int(landing.scene_id) != 34:
        raise RuntimeError("兽渊尾日：最终双榜已同步，但尚未确认返回世界，不能封存收尾")
    return {
        **dict(result),
        "status": "completed",
        "phase": "exchange_tail",
        "final_rankings": final_rankings,
        "final_scene_id": 34,
    }


__all__ = [
    "BEAST_ABYSS_FORMAL_KEY",
    "BEAST_ABYSS_INITIALIZATION_KEY",
    "execute_beast_abyss_auto_clear_checkpoint",
    "execute_beast_abyss_daily_reconcile_checkpoint",
    "execute_beast_abyss_exchange_tail_checkpoint",
    "execute_beast_abyss_formal_checkpoint",
    "execute_beast_abyss_initialization_checkpoint",
    "read_beast_abyss_initialization_state",
    "read_beast_abyss_challenge_state",
    "stop_stalled_beast_abyss_batch",
    "retire_beast_abyss_lost_session_batch",
    "execute_beast_abyss_manual_clear_checkpoint",
    "execute_beast_abyss_rank_refresh_probe",
    "refresh_beast_abyss_final_rankings",
    "store_beast_abyss_final_rankings",
    "validate_beast_abyss_occurrence",
]
