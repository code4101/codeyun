import datetime as dt

import pytest

from backend.core.ai import quota_refresh as quota
from backend.api.routes.codex import codex_setup as api
from backend.core.jobs import scheduler
from pyxllib.prog.schedule_policy import compute_next_trigger_at


@pytest.fixture(autouse=True)
def no_provider_balances(monkeypatch):
    monkeypatch.setattr(quota, "collect_provider_balances", lambda: None)


def test_hourly_clock_aligned_schedule_without_retry():
    key = quota.AI_QUOTA_REFRESH_TASK_KEY
    spec = scheduler.get_background_task_spec(key)
    assert spec.default_visible
    assert key in scheduler.DEFAULT_ENABLED_TASK_KEYS
    policy = scheduler._default_background_task_schedule_policy(key)
    assert policy["trigger"] == {"type": "cron", "expression": "0 * * * *"}
    assert compute_next_trigger_at(policy, base_time=dt.datetime(2026, 9, 26, 10, 42)) == dt.datetime(2026, 9, 26, 11)
    assert compute_next_trigger_at(policy, base_time=dt.datetime(2026, 9, 26, 11, 7)) == dt.datetime(2026, 9, 26, 12)
    # A failed run waits for the next clock-aligned hourly slot.
    assert "outcome" not in policy


def test_deepseek_balance_collector_can_read_disabled_resource(monkeypatch):
    session = object()
    captured = {}

    def resolve(**kwargs):
        captured.update(kwargs)
        return {"api_key": "collector-key"}

    monkeypatch.setattr(quota, "resolve_system_ai_resource", resolve)
    assert quota.resolve_deepseek_key(session) == "collector-key"
    assert captured == {
        "session": session,
        "provider_id": quota.PROVIDER_ID,
        "include_disabled": True,
    }


@pytest.mark.parametrize("failure", ["exception", "payload", None])
def test_collection_attempts_every_provider_and_reports_failure(monkeypatch, failure):
    calls = []
    def codex():
        calls.append("codex")
        if failure == "exception":
            raise RuntimeError("offline")
        return {"groups": [{}], "observed_at": "now"}
    def opencode():
        calls.append("opencode")
        return {"payload": {"available": failure != "payload", "error": "offline" if failure == "payload" else ""}, "observed_at": "now"}
    def deepseek(key):
        assert key == "test-key"
        calls.append("deepseek")
        return {"payload": {"available": True}, "observed_at": "now"}
    monkeypatch.setattr(quota, "collect_codex_quota_snapshot", codex)
    monkeypatch.setattr(quota, "collect_opencode_usage_snapshot", opencode)
    monkeypatch.setattr(quota, "collect_deepseek_balance_snapshot", deepseek)
    monkeypatch.setattr(quota, "resolve_deepseek_key", lambda session: "test-key")
    def hahamodel():
        calls.append("hahamodel")
        return {"payload": {"configured": False, "available": False, "error": "未配置"}, "observed_at": "now"}
    monkeypatch.setattr(quota, "collect_hahamodel_usage_snapshot", hahamodel)
    if failure:
        with pytest.raises(RuntimeError, match="offline"):
            quota.collect_ai_quota_snapshots()
    else:
        assert len(quota.collect_ai_quota_snapshots()["observed_at"]) == 3
    assert calls == ["codex", "opencode", "deepseek"]


def test_hahamodel_has_its_own_midnight_schedule_without_retries():
    policy = scheduler._default_background_task_schedule_policy(quota.HAHAMODEL_BALANCE_TASK_KEY)
    assert policy['trigger'] == {'type': 'daily', 'time': '00:00'}
    assert 'outcome' not in policy
    assert compute_next_trigger_at(policy, base_time=dt.datetime(2026, 11, 8, 18, 30)) == dt.datetime(2026, 11, 9)


def test_hahamodel_daily_failure_is_attempted_once_and_expired_monitor_is_skipped(monkeypatch):
    calls = []
    def fail():
        calls.append(True)
        return {'payload': {'available': False, 'error': 'login expired'}}
    monkeypatch.setattr(quota, 'collect_hahamodel_usage_snapshot', fail)
    with pytest.raises(RuntimeError, match='login expired'):
        quota.collect_hahamodel_daily_balance()
    assert calls == [True]
    monkeypatch.setattr(quota, 'collect_hahamodel_usage_snapshot', lambda: {'skipped': True})
    assert quota.collect_hahamodel_daily_balance()['skipped']


@pytest.mark.parametrize('trigger,expected', [
    ({'type': 'cron', 'expression': '0 * * * *'}, dt.datetime(2026, 11, 8, 19)),
    ({'type': 'daily', 'time': '00:00'}, dt.datetime(2026, 11, 9)),
])
def test_failed_queued_run_without_retry_advances_to_regular_trigger(monkeypatch, trigger, expected):
    from types import SimpleNamespace
    key = 'test-no-retry'
    policy = scheduler._job_schedule_policy(trigger)
    monkeypatch.setattr(scheduler, '_is_task_enabled', lambda _: True)
    monkeypatch.setattr(scheduler, '_effective_background_task_schedule_policy', lambda *a, **kw: policy)
    spec = SimpleNamespace(start_time=None, retry_time=None, action=lambda: pytest.fail('already queued'))
    monkeypatch.setattr(scheduler, 'get_background_task_spec', lambda _: spec)
    runner = scheduler.BackgroundTaskRunner()
    monkeypatch.setattr(runner, '_wait_for_queue_task', lambda *a: (_ for _ in ()).throw(RuntimeError('billing schema failure')))
    ctx = SimpleNamespace(now=lambda: dt.datetime(2026, 11, 8, 18, 20), next_run_at=None,
                          runner=SimpleNamespace(state={'blackboard': {'background_task_pending_runs': {key: 'run-id'}}}))
    assert runner._run_task_if_enabled(ctx, key) == scheduler.Status.FAILURE
    assert ctx.next_run_at == expected
    assert key not in ctx.runner.state['blackboard']['background_task_pending_runs']


def test_explicit_retry_policy_still_reaches_retry_node(monkeypatch):
    from types import SimpleNamespace
    policy = scheduler._job_schedule_policy({'type': 'daily', 'time': '00:00'}, retry_minutes=10)
    monkeypatch.setattr(scheduler, '_is_task_enabled', lambda _: True)
    monkeypatch.setattr(scheduler, '_effective_background_task_schedule_policy', lambda *a, **kw: policy)
    monkeypatch.setattr(scheduler, 'get_background_task_spec', lambda _: SimpleNamespace(
        start_time=None, retry_time=None, action=lambda: (_ for _ in ()).throw(RuntimeError('retry me'))))
    ctx = SimpleNamespace(now=lambda: dt.datetime(2026, 11, 8, 18, 20), next_run_at=None,
                          runner=SimpleNamespace(state={}))
    with pytest.raises(RuntimeError, match='retry me'):
        scheduler.BackgroundTaskRunner()._run_task_if_enabled(ctx, 'explicit-retry')
    assert ctx.next_run_at is None


def test_failed_task_is_not_dispatched_again_on_each_minute_tick(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pyxllib.prog.behavior_tree import BehaviorTreeRunner, Root, DynamicTime, Action
    key = 'hourly-failed-probe'
    policy = scheduler._job_schedule_policy({'type': 'cron', 'expression': '0 * * * *'})
    calls = []
    def fail():
        calls.append(True)
        raise RuntimeError('schema failure')
    monkeypatch.setattr(scheduler, '_is_task_enabled', lambda _: True)
    monkeypatch.setattr(scheduler, '_effective_background_task_schedule_policy', lambda *a, **kw: policy)
    monkeypatch.setattr(scheduler, 'get_background_task_spec', lambda _: SimpleNamespace(start_time=None, retry_time=None, action=fail))
    clock = [dt.datetime(2026, 11, 8, 18, 20)]
    host = scheduler.BackgroundTaskRunner()
    node = DynamicTime(Action(host._run_task_if_enabled, key), label=key, persist=True,
                       default_next_time=lambda runner: runner.now())
    runner = BehaviorTreeRunner(Root(node), state_path=tmp_path / 'tree.json', now_func=lambda: clock[0])
    runner.run_once()
    for minute in range(21, 60):
        clock[0] = dt.datetime(2026, 11, 8, 18, minute)
        runner.run_once()
    assert calls == [True]
    clock[0] = dt.datetime(2026, 11, 8, 19)
    runner.run_once()
    assert calls == [True, True]


@pytest.mark.parametrize("provider", ["opencode", "deepseek"])
def test_empty_snapshot_get_never_collects(monkeypatch, provider):
    monkeypatch.setattr(api, "_ensure_codex_setup_access", lambda user: None)
    name = "opencode_usage" if provider == "opencode" else "deepseek_balance"
    monkeypatch.setattr(api, f"load_{name}_snapshot", lambda: {"payload": {}, "observed_at": ""})
    monkeypatch.setattr(api, f"collect_{name}_snapshot", lambda *a: pytest.fail("GET must not collect"))
    response = getattr(api, f"get_{name}")(current_user=None)
    assert response.observed_at == ""
