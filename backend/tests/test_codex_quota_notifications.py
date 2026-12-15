import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.core.codex import quota_notifications as notices, weekly_quota


def snapshot(at, reset, remaining=20, minutes=300):
    return {"observed_at": at, "groups": [{"id": "codex", "name": "通用使用限额", "windows": [{
        "window_minutes": minutes, "label": "5 小时", "reset_at": reset,
        "remaining_percent": remaining,
    }]}]}


def multi_window_snapshot(at, *, five_hour, five_reset, weekly, weekly_reset):
    return {"observed_at": at, "groups": [{"id": "codex", "name": "通用使用限额", "windows": [
        {"window_minutes": 300, "label": "5 小时", "reset_at": five_reset,
         "remaining_percent": five_hour},
        {"window_minutes": 10080, "label": "每周", "reset_at": weekly_reset,
         "remaining_percent": weekly},
    ]}]}


BEFORE = snapshot("2026-10-07T00:00:00+00:00", "2026-10-07T01:00:00+00:00")
AFTER = snapshot("2026-10-07T02:00:00+00:00", "2026-10-07T06:30:00+00:00", 90)


def test_first_read_is_baseline_and_reset_sent_once(tmp_path):
    path = tmp_path / "notices.json"
    calls = []
    def sender(*args, **kwargs):
        calls.append((args, kwargs))
        return {"result": 1}
    notices.notify_codex_quota_resets(BEFORE, path=path, sender=sender)
    assert not calls
    notices.notify_codex_quota_resets(AFTER, path=path, sender=sender)
    notices.notify_codex_quota_resets(AFTER, path=path, sender=sender)
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args[0] == "44812733824@chatroom"
    assert kwargs == {"sender_account_id": "wxid_gxgjjgft1oj722"}
    assert args[1] == "通用使用限额 · 5 小时：20% ->额度重置"
    status = notices.read_codex_quota_notification_status(path=path)
    event = status["last_delivery"]["events"][0]
    assert event["previous_remaining_percent"] == 20
    assert event["previous_observed_at"] == BEFORE["observed_at"]


def test_reset_previous_balance_uses_same_bucket_and_window(tmp_path):
    path = tmp_path / "notices.json"
    previous = snapshot(BEFORE["observed_at"], BEFORE["groups"][0]["windows"][0]["reset_at"], 18)
    current = snapshot(AFTER["observed_at"], AFTER["groups"][0]["windows"][0]["reset_at"], 100)
    for value, remaining in ((previous, 73), (current, 100)):
        reserve = snapshot(value["observed_at"], value["groups"][0]["windows"][0]["reset_at"], remaining)["groups"][0]
        reserve.update(id="gpt-reserve", name="gpt-reserve")
        value["groups"].append(reserve)
    calls = []
    notices.notify_codex_quota_resets(current, previous_snapshot=previous, path=path,
        sender=lambda *a, **k: calls.append(a))
    events = notices.read_codex_quota_notification_status(path=path)["last_delivery"]["events"]
    assert {event["window"]: event["previous_remaining_percent"] for event in events} == {
        "codex:300": 18, "gpt-reserve:300": 73,
    }
    assert "gpt-reserve · 5 小时：73% ->额度重置" in calls[0][1]


def test_notification_status_absent_and_legacy(tmp_path):
    path = tmp_path / "notices.json"
    assert notices.read_codex_quota_notification_status(path=path)["windows"] == {}
    legacy = {"version": 1, "windows": {}, "pending": [], "last_delivery": {"events": [{"remaining_percent": 100}]}}
    path.write_text(json.dumps(legacy), encoding="utf-8")
    assert notices.read_codex_quota_notification_status(path=path) == legacy


def test_false_alarm_review_preserves_receipt_and_unknown_evidence(tmp_path):
    path = tmp_path / "notices.json"
    state = {"windows": {}, "pending": [], "last_delivery": {
        "text": "old sent message", "receipt": {"result": 1},
        "events": [{"previous_remaining_percent": 100, "remaining_percent": 100},
                   {"remaining_percent": 100}],
    }}
    path.write_text(json.dumps(state), encoding="utf-8")
    reviewed = notices.review_codex_quota_reset_delivery(path=path)
    assert reviewed["receipt"] == {"result": 1} and reviewed["text"] == "old sent message"
    assert reviewed["events"][0]["review"]["classification"] == "false_alarm"
    assert "review" not in reviewed["events"][1]
    assert notices.review_codex_quota_reset_delivery(path=path) == reviewed
    assert notices.read_codex_quota_notification_status(path=path)["pending"] == []


def test_pending_survives_failure_and_process_restart(tmp_path):
    path = tmp_path / "notices.json"
    def failed(*args, **kwargs):
        raise RuntimeError("offline")
    with pytest.raises(RuntimeError, match="微信提醒发送失败"):
        notices.notify_codex_quota_resets(AFTER, previous_snapshot=BEFORE, path=path, sender=failed)
    assert len(json.loads(path.read_text(encoding="utf-8"))["pending"]) == 1
    calls = []
    notices.notify_codex_quota_resets(AFTER, path=path, sender=lambda *a, **k: calls.append(a))
    notices.notify_codex_quota_resets(AFTER, path=path, sender=lambda *a, **k: calls.append(a))
    assert len(calls) == 1
    assert json.loads(path.read_text(encoding="utf-8"))["pending"] == []


def test_expired_marker_notifies_once_even_before_first_use(tmp_path):
    path = tmp_path / "notices.json"
    calls = []
    sender = lambda *a, **k: calls.append(a)
    idle = snapshot("2026-10-07T02:00:00+00:00", BEFORE["groups"][0]["windows"][0]["reset_at"], 100)
    notices.notify_codex_quota_resets(idle, previous_snapshot=BEFORE, path=path, sender=sender)
    notices.notify_codex_quota_resets(AFTER, path=path, sender=sender)
    assert len(calls) == 1


@pytest.mark.parametrize("at,reset,expected", [
    ("2026-10-07T00:30:00+00:00", "2026-10-07T01:00:30+00:00", 0),
    # Early new cycle began at 00:15, before the old 01:00 deadline.
    ("2026-10-07T00:30:00+00:00", "2026-10-07T05:15:00+00:00", 1),
    # A marker correction whose inferred cycle starts before the last sample.
    ("2026-10-07T00:30:00+00:00", "2026-10-07T04:00:00+00:00", 0),
])
def test_drift_and_early_reset(tmp_path, at, reset, expected):
    calls = []
    notices.notify_codex_quota_resets(snapshot(at, reset, remaining=100), previous_snapshot=BEFORE,
        path=tmp_path / "notices.json", sender=lambda *a, **k: calls.append(a))
    assert len(calls) == expected


def test_unused_reserve_sliding_weekly_deadline_never_announces(tmp_path):
    path = tmp_path / "notices.json"
    calls = []
    # Actual 08:00 -> 09:00 pattern: deadline is always observation + one week.
    for hour in range(4):
        at = dt.datetime(2026, 10, 8, hour, 0, 8, tzinfo=dt.timezone.utc)
        value = snapshot(at.isoformat(), (at + dt.timedelta(days=7)).isoformat(), 100, 10080)
        notices.notify_codex_quota_resets(value, path=path, sender=lambda *a, **k: calls.append(a))
    assert calls == []
    # Even crossing an old deadline restores nothing when both balances are full.
    full = snapshot("2026-10-07T00:00:00+00:00", "2026-10-07T01:00:00+00:00", 100)
    notices.notify_codex_quota_resets(AFTER, previous_snapshot=full,
        path=tmp_path / "full.json", sender=lambda *a, **k: calls.append(a))
    assert calls == []


def test_short_window_rollover_while_weekly_still_binds_is_silent(tmp_path):
    path = tmp_path / "notices.json"
    calls = []
    before = multi_window_snapshot(
        "2026-12-15T15:00:00+08:00",
        five_hour=92, five_reset="2026-12-15T15:30:51+08:00",
        weekly=16, weekly_reset="2026-12-19T12:03:09+08:00",
    )
    after = multi_window_snapshot(
        "2026-12-15T16:00:00+08:00",
        five_hour=100, five_reset="2026-12-15T21:00:08+08:00",
        weekly=16, weekly_reset="2026-12-19T12:03:09+08:00",
    )
    notices.notify_codex_quota_resets(before, path=path, sender=lambda *a, **k: calls.append(a))
    notices.notify_codex_quota_resets(after, path=path, sender=lambda *a, **k: calls.append(a))
    assert calls == []


def test_tiny_short_window_rollover_is_silent_even_when_weekly_is_full(tmp_path):
    calls = []
    before = multi_window_snapshot(
        BEFORE["observed_at"], five_hour=92, five_reset="2026-10-07T00:30:00+00:00",
        weekly=100, weekly_reset="2026-10-14T00:00:00+00:00",
    )
    after = multi_window_snapshot(
        AFTER["observed_at"], five_hour=100, five_reset="2026-10-07T06:30:00+00:00",
        weekly=100, weekly_reset="2026-10-14T00:00:00+00:00",
    )
    notices.notify_codex_quota_resets(before, path=tmp_path / "notices.json",
        sender=lambda *a, **k: calls.append(a))
    notices.notify_codex_quota_resets(after, previous_snapshot=before,
        path=tmp_path / "notices.json", sender=lambda *a, **k: calls.append(a))
    assert calls == []


def test_weekly_reset_announces_even_when_short_window_is_lower(tmp_path):
    calls = []
    before = multi_window_snapshot(
        "2026-10-07T00:00:00+00:00", five_hour=10, five_reset="2026-10-07T03:00:00+00:00",
        weekly=16, weekly_reset="2026-10-07T01:00:00+00:00",
    )
    after = multi_window_snapshot(
        "2026-10-07T02:00:00+00:00", five_hour=10, five_reset="2026-10-07T03:00:00+00:00",
        weekly=100, weekly_reset="2026-10-14T01:00:00+00:00",
    )
    notices.notify_codex_quota_resets(before, path=tmp_path / "notices.json",
        sender=lambda *a, **k: calls.append(a))
    notices.notify_codex_quota_resets(after, path=tmp_path / "notices.json",
        sender=lambda *a, **k: calls.append(a))
    assert len(calls) == 1 and "每周：16% ->额度重置" in calls[0][1]


def test_short_window_reset_announces_when_it_unblocks_tightest_quota(tmp_path):
    calls = []
    before = multi_window_snapshot(
        "2026-10-07T00:00:00+00:00", five_hour=0, five_reset="2026-10-07T01:00:00+00:00",
        weekly=16, weekly_reset="2026-10-12T00:00:00+00:00",
    )
    after = multi_window_snapshot(
        "2026-10-07T02:00:00+00:00", five_hour=100, five_reset="2026-10-07T06:30:00+00:00",
        weekly=16, weekly_reset="2026-10-12T00:00:00+00:00",
    )
    notices.notify_codex_quota_resets(before, path=tmp_path / "notices.json",
        sender=lambda *a, **k: calls.append(a))
    notices.notify_codex_quota_resets(after, path=tmp_path / "notices.json",
        sender=lambda *a, **k: calls.append(a))
    assert len(calls) == 1 and "5 小时：0% ->额度重置" in calls[0][1]


def test_marker_shift_without_balance_recovery_does_not_announce(tmp_path):
    notices.notify_codex_quota_resets(
        snapshot("2026-10-07T00:30:00+00:00", "2026-10-07T05:15:00+00:00", 20),
        previous_snapshot=BEFORE, path=tmp_path / "notices.json",
        sender=lambda *a, **k: pytest.fail("unchanged balance marker shift is not a reset"),
    )


def test_concurrent_collections_do_not_duplicate(tmp_path):
    path = tmp_path / "notices.json"
    calls = []
    def collect(_):
        return notices.notify_codex_quota_resets(AFTER, previous_snapshot=BEFORE,
            path=path, sender=lambda *a, **k: calls.append(a))
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(collect, range(2)))
    assert len(calls) == 1


def test_missing_window_preserves_baseline(tmp_path):
    path = tmp_path / "notices.json"
    notices.notify_codex_quota_resets({"groups": [], "observed_at": AFTER["observed_at"]},
        previous_snapshot=BEFORE, path=path)
    calls = []
    notices.notify_codex_quota_resets(AFTER, path=path, sender=lambda *a, **k: calls.append(a))
    assert len(calls) == 1


def test_all_buckets_combined_and_next_reset_is_announced(tmp_path):
    path = tmp_path / "notices.json"
    previous = snapshot(BEFORE["observed_at"], BEFORE["groups"][0]["windows"][0]["reset_at"])
    current = snapshot(AFTER["observed_at"], AFTER["groups"][0]["windows"][0]["reset_at"], remaining=90)
    for value in (previous, current):
        value["groups"].append({**value["groups"][0], "id": "model", "name": "模型额度"})
    calls = []
    sender = lambda *a, **k: calls.append(a)
    notices.notify_codex_quota_resets(current, previous_snapshot=previous, path=path, sender=sender)
    assert len(calls) == 1 and "模型额度" in calls[0][1]
    notices.notify_codex_quota_resets(
        snapshot("2026-10-07T08:00:00+00:00", "2026-10-07T12:00:00+00:00", remaining=100),
        path=path, sender=sender,
    )
    assert len(calls) == 2


def test_manual_collector_persists_before_notification_failure(monkeypatch):
    saved = []
    monkeypatch.setattr(weekly_quota, "read_codex_quota_groups", lambda: AFTER["groups"])
    monkeypatch.setattr(weekly_quota, "load_codex_quota_snapshot", lambda: BEFORE)
    monkeypatch.setattr(weekly_quota, "save_codex_quota_snapshot", lambda groups, at: saved.append(groups) or AFTER)
    monkeypatch.setattr(weekly_quota, "record_codex_general_quota", lambda *a, **k: True)
    def notify(snapshot, **kwargs):
        assert saved and kwargs["previous_snapshot"] == BEFORE
        raise RuntimeError("notification failed")
    monkeypatch.setattr(notices, "notify_codex_quota_resets", notify)
    with pytest.raises(RuntimeError, match="notification failed"):
        weekly_quota.collect_codex_quota_snapshot(now=dt.datetime.fromisoformat(AFTER["observed_at"]))


def test_page_keeps_balance_when_notification_fails(monkeypatch):
    from backend.api.routes.codex import codex_setup
    monkeypatch.setattr(codex_setup, "_ensure_codex_setup_access", lambda user: None)
    monkeypatch.setattr(codex_setup, "load_codex_quota_snapshot", lambda: AFTER)
    monkeypatch.setattr(codex_setup, "list_codex_weekly_quota_snapshots", lambda: [])
    def failed():
        raise notices.CodexQuotaNotificationError("微信提醒发送失败")
    monkeypatch.setattr(codex_setup, "collect_codex_quota_snapshot", failed)
    response = codex_setup.refresh_codex_quota(current_user=None)
    assert response.groups[0].windows[0].remaining_percent == 90
    assert response.error == "微信提醒发送失败"
