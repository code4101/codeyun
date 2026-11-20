from __future__ import annotations

import sys
import inspect
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest


def test_watch_snapshot_retries_reader_lock_and_publishes_atomically(monkeypatch, tmp_path):
    target = tmp_path / 'heartbeat.json'
    target.write_text('{"old":true}', encoding='utf-8')
    original = Path.replace
    attempts = []

    def replace(source, destination):
        attempts.append(source)
        if len(attempts) <= 3:
            assert json.loads(target.read_text(encoding='utf-8')) == {'old': True}
            raise PermissionError('reader temporarily denies delete sharing')
        return original(source, destination)

    monkeypatch.setattr(Path, 'replace', replace)
    monkeypatch.setattr(fanxiu_bt.time, 'sleep', lambda _: None)
    fanxiu_bt._write_doctor_watch_snapshot(target, {'new': True})
    assert len(attempts) == 4
    assert json.loads(target.read_text(encoding='utf-8')) == {'new': True}
    assert not list(tmp_path.glob('*.tmp'))


def test_watch_snapshot_persistent_lock_preserves_last_complete_value(monkeypatch, tmp_path):
    target = tmp_path / 'heartbeat.json'
    target.write_text('{"old":true}', encoding='utf-8')
    attempts = []

    def denied(source, destination):
        attempts.append(source)
        raise PermissionError('persistent lock')

    monkeypatch.setattr(Path, 'replace', denied)
    monkeypatch.setattr(fanxiu_bt.time, 'sleep', lambda _: None)
    with pytest.raises(PermissionError):
        fanxiu_bt._write_doctor_watch_snapshot(target, {'new': True})
    assert len(attempts) == 8
    assert json.loads(target.read_text(encoding='utf-8')) == {'old': True}
    assert not list(tmp_path.glob('*.tmp'))

from scripts.fanxiu import fanxiu_bt


def _file_fingerprint(path):
    payload = path.read_bytes()
    return hashlib.sha256(payload).hexdigest(), path.stat().st_mtime_ns, len(payload)


@pytest.mark.parametrize("in_progress", [False, True])
def test_heartbeat_preserves_dispatch_start_before_batch_finishes(monkeypatch, tmp_path, in_progress):
    heartbeat = tmp_path / "heartbeat.json"
    monkeypatch.setattr(fanxiu_bt, "_doctor_watch_heartbeat_path", lambda: heartbeat)
    event = {
        "iteration_started_at": "2026-10-13T00:00:00.010+08:00",
        "dispatch_started_at": "2026-10-13T00:00:00.520+08:00" if in_progress else None,
        "dispatch_in_progress": in_progress,
        "stage_timings_seconds": {"report_build": 0.51, "dispatch_batch": None, "iteration": None},
    }
    fanxiu_bt._write_doctor_watch_heartbeat(
        output_path=tmp_path / "watch.ndjson", latest_path=tmp_path / "latest.json",
        stable_latest_path=tmp_path / "stable.json", iteration=1,
        event=event, code_signature="test",
    )
    saved = json.loads(heartbeat.read_text(encoding="utf-8"))
    for key, value in event.items():
        assert saved[key] == value
    assert not heartbeat.with_suffix(".json.tmp").exists()


def test_doctor_report_keeps_scheduler_execution_and_world_state_byte_exact(monkeypatch, tmp_path):
    from backend.core.fanxiu.data_annotation import kernel_scheduler_control

    scheduler_path = tmp_path / "scheduler_tasks.json"
    execution_path = tmp_path / "execution_state.json"
    world_facts_path = tmp_path / "world_facts.json"
    scheduler_path.write_text('[{"id":"legacy"}]', encoding="utf-8")
    execution_path.write_text('{"status":"success"}', encoding="utf-8")
    world_facts_path.write_text('{"seed":1}', encoding="utf-8")
    paths = (scheduler_path, execution_path, world_facts_path)
    before = tuple(_file_fingerprint(path) for path in paths)

    monkeypatch.setattr(
        kernel_scheduler_control,
        "consolidate_arena_scheduler_instances",
        lambda raw, **_kwargs: (raw, True),
    )

    def fake_repair(raw, _defaults, facts, **_kwargs):
        facts["derived"] = True
        return raw, True

    monkeypatch.setattr(kernel_scheduler_control, "repair_kernel_scheduler_tasks", fake_repair)
    monkeypatch.setattr(kernel_scheduler_control, "default_kernel_scheduler_tasks", lambda: [])
    monkeypatch.setattr(
        kernel_scheduler_control,
        "read_scheduler_settings",
        lambda **_kwargs: {"job_group_enabled": True, "time_sequence": {}},
    )
    monkeypatch.setattr(kernel_scheduler_control, "scheduler_tasks_for_dispatch", lambda tasks, **_kwargs: tasks)
    monkeypatch.setattr(kernel_scheduler_control, "behavior_tree_executor_status", lambda: {})
    monkeypatch.setattr(
        kernel_scheduler_control,
        "build_kernel_scheduler_plan",
        lambda *_args, **_kwargs: {"next_action": "idle", "message": "idle"},
    )
    monkeypatch.setattr(fanxiu_bt, "fanxiu_kernel_manager_status", lambda: {"entry_id": "entry"})
    monkeypatch.setattr(
        fanxiu_bt,
        "fanxiu_kernel_scheduler_status",
        lambda: json.loads(execution_path.read_text(encoding="utf-8")),
    )
    monkeypatch.setattr(fanxiu_bt, "resolve_fanxiu_entry", lambda _entry_id: object())
    monkeypatch.setattr(fanxiu_bt, "data_annotation_asset_tree_path", lambda _entry_id: None)
    monkeypatch.setattr(
        fanxiu_bt,
        "build_scheduler_plan",
        lambda **_kwargs: kernel_scheduler_control.build_scheduler_plan(
            scheduler_state_path=scheduler_path,
            world_facts_path=world_facts_path,
            include_blocking_overlays=False,
        ),
    )
    monkeypatch.setattr(
        fanxiu_bt,
        "read_scheduler_tasks",
        lambda: kernel_scheduler_control.read_scheduler_tasks(
            scheduler_state_path=scheduler_path,
            world_facts_path=world_facts_path,
        ),
    )
    monkeypatch.setattr(fanxiu_bt, "_doctor_relevant_logs", lambda _limit: [])
    monkeypatch.setattr(fanxiu_bt, "_build_maintenance_summary", lambda _report: {})

    report = fanxiu_bt._build_doctor_report(log_limit=1, include_screenshot=False)

    assert report["scheduler"]["next_action"] == "idle"
    assert tuple(_file_fingerprint(path) for path in paths) == before


def test_background_doctor_watch_does_not_capture_screenshots_by_default():
    from backend.core.fanxiu.data_annotation.kernel_scheduler_control import ensure_doctor_watch_background

    assert inspect.signature(ensure_doctor_watch_background).parameters["include_screenshot"].default is False


def test_ai_control_does_not_block_doctor_watch_recovery(monkeypatch, tmp_path):
    from backend.core.fanxiu.data_annotation import kernel_scheduler_control as control

    monkeypatch.setattr(control, "read_scheduler_settings", lambda: {"job_group_enabled": False})
    monkeypatch.setattr(control, "read_doctor_watch_heartbeat", lambda **_kwargs: {"active": False})
    monkeypatch.setattr(control, "codeyun_temp_root", lambda *parts: tmp_path.joinpath(*parts))
    spawned = []
    monkeypatch.setattr(control, "popen_python_script_service",
                        lambda *args, **kwargs: spawned.append(args) or type("P", (), {"pid": 7})())

    result = control.ensure_doctor_watch_background()

    assert result["ok"] is True and result["started"] is True and result["pid"] == 7
    assert len(spawned) == 1 and "watch-doctor" in spawned[0]


@pytest.mark.parametrize(("enabled", "owner"), [(False, "ai"), (True, "engineering")])
def test_watch_loop_stays_resident_and_dispatches_only_for_engineering(monkeypatch, tmp_path, enabled, owner):
    from backend.core.fanxiu.data_annotation import kernel_scheduler_control as control

    heartbeat = tmp_path / "heartbeat.json"
    screenshots: list[bool] = []
    batches: list[dict] = []
    monkeypatch.setattr(control, "read_scheduler_settings", lambda: {"job_group_enabled": enabled})
    monkeypatch.setattr(fanxiu_bt, "_doctor_watch_heartbeat_path", lambda: heartbeat)
    monkeypatch.setattr(fanxiu_bt, "_stable_doctor_watch_latest_path", lambda: tmp_path / "stable.json")
    monkeypatch.setattr(fanxiu_bt, "prune_fanxiu_watch", lambda *args, **kwargs: None)
    monkeypatch.setattr(fanxiu_bt, "_build_doctor_report", lambda **kwargs: screenshots.append(
        kwargs["include_screenshot"]) or {"maintenance": {"severity": "ok"}, "scheduler": {}})
    monkeypatch.setattr(fanxiu_bt, "_watch_should_auto_run_due", lambda report: True)
    monkeypatch.setattr(fanxiu_bt, "_watch_auto_run_due_batch",
                        lambda report, **kwargs: batches.append(report) or report)

    code = fanxiu_bt._run_doctor_watch(
        interval_seconds=60.0, duration_seconds=0.0, max_iterations=1, log_limit=1,
        include_screenshot=True, screenshot_every=1, output_path=tmp_path / "watch.ndjson",
        latest_json_path=None, stop_on_blocked=False, stop_on_ok_no_due=False,
        auto_run_due_wait_timeout_seconds=1.0,
    )

    saved = json.loads(heartbeat.read_text(encoding="utf-8"))
    assert code == 0 and saved["iteration"] == 1 and saved["dispatch_owner"] == owner
    assert screenshots == [enabled]
    assert len(batches) == int(enabled)


def test_ensure_watch_doctor_has_no_second_dispatch_mode(monkeypatch, capsys):
    captured: dict = {}
    monkeypatch.setattr(sys, "argv", ["fanxiu_bt.py", "ensure-watch-doctor"])
    monkeypatch.setattr(
        fanxiu_bt,
        "_ensure_doctor_watch_background",
        lambda **kwargs: captured.update(kwargs) or {"started": False},
    )

    assert fanxiu_bt.main() == 0
    assert "auto_run_due" not in captured
    assert '"started": false' in capsys.readouterr().out.lower()


@pytest.mark.parametrize(
    ("kernel_state", "execution_running"),
    [("busy", False), ("idle", True)],
)
def test_ensure_watch_doctor_defers_code_replacement_while_dispatch_is_active(
    monkeypatch,
    kernel_state,
    execution_running,
):
    terminated: list[dict] = []
    monkeypatch.setattr(
        fanxiu_bt,
        "_read_doctor_watch_heartbeat",
        lambda: {
            "pid": 123,
            "age_seconds": 1.0,
            "scheduler_consistent": True,
            "code_signature": "old",
        },
    )
    monkeypatch.setattr(fanxiu_bt, "doctor_watch_code_signature", lambda: "new")
    monkeypatch.setattr(
        fanxiu_bt,
        "fanxiu_kernel_manager_status",
        lambda: {"alive": True, "execution_state": kernel_state},
    )
    monkeypatch.setattr(
        fanxiu_bt,
        "fanxiu_kernel_scheduler_status",
        lambda: {"running": execution_running, "current_task_id": "task", "phase": "scheduler_task"},
    )
    monkeypatch.setattr(
        fanxiu_bt,
        "_terminate_stale_doctor_watch",
        lambda heartbeat: terminated.append(heartbeat) or {"terminated": True},
    )

    result = fanxiu_bt._ensure_doctor_watch_background(
        interval_seconds=60.0,
        duration_seconds=0.0,
        log_limit=80,
        include_screenshot=False,
        screenshot_every=10,
        stale_after_seconds=180.0,
    )

    assert result["started"] is False
    assert result["reason"] == "replacement_deferred_active_execution"
    assert terminated == []


def test_doctor_report_defers_expensive_blocking_overlay_check_to_real_dispatch(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        fanxiu_bt,
        "fanxiu_kernel_manager_status",
        lambda: {"alive": True, "execution_state": "idle", "entry_id": "entry"},
    )
    monkeypatch.setattr(fanxiu_bt, "fanxiu_kernel_scheduler_status", lambda: {})
    monkeypatch.setattr(fanxiu_bt, "resolve_fanxiu_entry", lambda _entry_id: object())
    monkeypatch.setattr(fanxiu_bt, "data_annotation_asset_tree_path", lambda _entry_id: None)
    monkeypatch.setattr(
        fanxiu_bt,
        "build_scheduler_plan",
        lambda **kwargs: captured.update(kwargs) or {
            "next_action": "idle",
            "message": "idle",
            "job_group_enabled": True,
        },
    )
    monkeypatch.setattr(fanxiu_bt, "read_scheduler_tasks", lambda: [])
    monkeypatch.setattr(fanxiu_bt, "_doctor_relevant_logs", lambda _limit: [])
    monkeypatch.setattr(fanxiu_bt, "_build_maintenance_summary", lambda _report: {})

    fanxiu_bt._build_doctor_report(log_limit=1, include_screenshot=False)

    assert captured["include_blocking_overlays"] is False


def test_doctor_report_reuses_kernel_snapshot_from_execution_status(monkeypatch):
    direct_kernel_calls = []
    execution_kernel = {
        "alive": True,
        "execution_state": "idle",
        "entry_id": "entry-from-execution",
    }
    monkeypatch.setattr(
        fanxiu_bt,
        "fanxiu_kernel_manager_status",
        lambda: direct_kernel_calls.append(True) or {"entry_id": "duplicate-probe"},
    )
    monkeypatch.setattr(
        fanxiu_bt,
        "fanxiu_kernel_scheduler_status",
        lambda: {"kernel": execution_kernel},
    )
    resolved_entry_ids = []
    monkeypatch.setattr(
        fanxiu_bt,
        "resolve_fanxiu_entry",
        lambda entry_id: resolved_entry_ids.append(entry_id) or object(),
    )
    monkeypatch.setattr(fanxiu_bt, "data_annotation_asset_tree_path", lambda _entry_id: None)
    monkeypatch.setattr(
        fanxiu_bt,
        "build_scheduler_plan",
        lambda **_kwargs: {
            "next_action": "idle",
            "message": "idle",
            "job_group_enabled": True,
        },
    )
    monkeypatch.setattr(fanxiu_bt, "read_scheduler_tasks", lambda: [])
    monkeypatch.setattr(fanxiu_bt, "_doctor_relevant_logs", lambda _limit: [])
    monkeypatch.setattr(fanxiu_bt, "_build_maintenance_summary", lambda _report: {})

    report = fanxiu_bt._build_doctor_report(log_limit=1, include_screenshot=False)

    assert report["kernel"] == execution_kernel
    assert resolved_entry_ids == ["entry-from-execution"]
    assert direct_kernel_calls == []


def test_external_patrol_calls_game_runtime_probe_without_kernel_cell_or_payload(monkeypatch):
    from backend.core.fanxiu.data_annotation import inspection_service

    calls = []
    monkeypatch.setattr(inspection_service.control, "read_scheduler_tasks", lambda: [])
    monkeypatch.setattr(inspection_service.control, "reconcile_stale_scheduler_attempts", lambda tasks: None)
    monkeypatch.setattr(
        "backend.core.fanxiu.data_annotation.game_state_inspection.inspect_game_state_once",
        lambda **kwargs: calls.append(kwargs) or {
            "status": "running",
            "due_task_ids": ["daily-redpacket"],
        },
    )

    result = inspection_service.inspect_runtime_once()

    assert result["due_task_ids"] == ["daily-redpacket"]
    assert calls == [{"asynchronous_recovery": True}]


def test_game_state_inspection_is_not_a_kernel_task_cell():
    from backend.core.fanxiu.data_annotation.default_jobs import (
        _DEFAULT_BEHAVIOR_TREE_JOB_TYPES,
    )

    assert "game_state_inspection" not in _DEFAULT_BEHAVIOR_TREE_JOB_TYPES


@pytest.mark.parametrize(
    "argv",
    [
        ["fanxiu_bt.py", "watch-doctor", "--auto-run-due"],
        ["fanxiu_bt.py", "watch-doctor", "--auto-run-due-min-interval-seconds", "300"],
        ["fanxiu_bt.py", "ensure-watch-doctor", "--auto-run-due"],
        ["fanxiu_bt.py", "ensure-watch-doctor", "--no-auto-run-due"],
    ],
)
def test_scheduler_cli_rejects_removed_second_mode_switches(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", argv)

    with pytest.raises(SystemExit, match="2"):
        fanxiu_bt.main()


def _report(*task_ids: str) -> dict:
    return {
        "kernel": {"entry_id": "entry", "execution_state": "idle"},
        "execution": {"status": "idle"},
        "maintenance": {"severity": "attention", "automation_safe": True},
        "scheduler": {
            "next_action": "run_due",
            "due_tasks": [{"id": task_id, "next_time": "2026-07-24 05:00:00"} for task_id in task_ids],
        },
    }


def test_watch_due_batch_does_not_let_failed_first_task_starve_later_tasks(monkeypatch):
    reports = iter((_report("mail", "boss"), _report("mail", "boss"), _report("mail")))
    dispatched: list[str] = []

    def fake_auto_run(_report, *, exclude_task_ids, **_kwargs):
        selected = next(task_id for task_id in ("mail", "boss") if task_id not in exclude_task_ids)
        dispatched.append(selected)
        return {
            "triggered": True,
            "status": "error" if selected == "mail" else "success",
            "dispatched_task_id": selected,
        }

    monkeypatch.setattr(fanxiu_bt, "_watch_auto_run_due", fake_auto_run)
    monkeypatch.setattr(
        fanxiu_bt,
        "_watch_wait_for_failure_cleanup",
        lambda report, **_kwargs: report,
    )
    monkeypatch.setattr(
        fanxiu_bt,
        "_build_doctor_report",
        lambda **_kwargs: deepcopy(next(reports)),
    )

    report = fanxiu_bt._watch_auto_run_due_batch(
        _report("mail", "boss"),
        log_limit=20,
        include_screenshot=False,
        take_screenshot=False,
    )

    assert dispatched == ["mail", "boss"]
    assert report["auto_run_due"]["run_count"] == 2
    assert report["auto_run_due_batch_exhausted"] == ["boss", "mail"]


def test_watch_waits_for_transient_failure_cleanup_without_starting_a_new_batch(monkeypatch):
    cleanup = _report("mail", "boss")
    cleanup["kernel"]["execution_state"] = "idle"
    cleanup["execution"] = {"status": "running", "phase": "scheduler_failure_cleanup"}
    cleanup["scheduler"]["due_tasks"][0].update({
        "last_result": "running",
        "attempt_id": "attempt-mail",
    })
    ready = _report("mail", "boss")
    reports = iter((cleanup, ready))
    monkeypatch.setattr(
        fanxiu_bt,
        "_build_doctor_report",
        lambda **_kwargs: deepcopy(next(reports)),
    )
    monkeypatch.setattr(fanxiu_bt.time, "sleep", lambda _seconds: None)

    result = fanxiu_bt._watch_wait_for_failure_cleanup(
        cleanup,
        log_limit=20,
        take_screenshot=False,
        timeout_seconds=30,
    )

    assert result["execution"]["status"] == "idle"
    assert fanxiu_bt._watch_should_auto_run_due(result) is True


def test_watch_does_not_wait_after_scheduler_has_recorded_terminal_failure(monkeypatch):
    terminal = _report("level-one")
    terminal["kernel"]["execution_state"] = "idle"
    terminal["execution"] = {"status": "running", "phase": "scheduler_failure_cleanup"}
    terminal["scheduler"]["due_tasks"][0].update({
        "last_result": "error",
        "attempt_id": None,
    })
    monkeypatch.setattr(
        fanxiu_bt,
        "_build_doctor_report",
        lambda **_kwargs: pytest.fail("终态失败已完成 Cell 收尾，不应再等待或重读"),
    )

    result = fanxiu_bt._watch_wait_for_failure_cleanup(
        terminal,
        log_limit=20,
        take_screenshot=False,
        timeout_seconds=30,
    )

    assert result is terminal


def test_plain_business_error_does_not_become_annotation_blocker():
    report = {
        "execution": {
            "status": "error",
            "message": "邮件_选择性领取：分红发放点击后未完成可靠的领取闭环",
        },
        "scheduler": {
            "next_action": "run_due",
            "due_tasks": [{"id": "mail", "label": "邮件_选择性领取"}],
            "scheduled_tasks": [
                {
                    "id": "mail",
                    "label": "邮件_选择性领取",
                    "last_result": "error",
                    "next_time": "2026-08-07 01:13:11",
                }
            ],
        },
    }

    maintenance = fanxiu_bt._build_maintenance_summary(report)

    assert maintenance["blocked_due_count"] == 0
    assert maintenance["needs_human_annotation"] is False
    assert maintenance["automation_safe"] is True


def test_maintenance_summary_reports_real_running_attempt_instead_of_missing_dispatch():
    report = _report("mail", "boss")
    report["execution"] = {
        "running": True,
        "status": "running",
        "current_task": "日常_玄荒",
        "task_type": "daily_xuanhuang",
    }

    maintenance = fanxiu_bt._build_maintenance_summary(report)

    assert maintenance["summary"] == "日常_玄荒正在执行，另有 1 个到期任务排队"
    assert maintenance["action_required"] == ["日常_玄荒正在执行，其余到期任务等待资源仲裁"]


def test_explicit_missing_annotation_error_blocks_only_its_job():
    report = {
        "execution": {
            "status": "error",
            "message": "邮件_选择性领取：缺少可靠标注，请人工补标/修标",
        },
        "scheduler": {
            "next_action": "run_due",
            "due_tasks": [{"id": "mail", "label": "邮件_选择性领取"}],
            "scheduled_tasks": [
                {
                    "id": "mail",
                    "label": "邮件_选择性领取",
                    "last_result": "error",
                    "next_time": "2026-08-07 01:13:11",
                }
            ],
        },
    }

    maintenance = fanxiu_bt._build_maintenance_summary(report)

    assert maintenance["blocked_due_ids"] == ["mail"]
    assert maintenance["needs_human_annotation"] is True
    assert maintenance["automation_safe"] is False


def test_stale_failure_cleanup_does_not_block_when_kernel_is_idle():
    report = _report("mail", "boss")
    report["kernel"]["execution_state"] = "idle"
    report["execution"] = {"status": "running", "phase": "scheduler_failure_cleanup"}

    assert fanxiu_bt._watch_should_auto_run_due(report) is True


def test_stale_scheduler_execution_does_not_block_when_kernel_is_idle():
    report = _report("mail", "boss")
    report["kernel"]["execution_state"] = "idle"
    report["execution"] = {"status": "running", "phase": "scheduler_task"}
    report["scheduler"]["scheduled_tasks"] = [
        {"id": "redpacket", "last_result": "success", "attempt_id": None},
    ]

    assert fanxiu_bt._watch_should_auto_run_due(report) is True


def test_real_running_attempt_still_blocks_when_kernel_is_idle():
    report = _report("mail", "boss")
    report["kernel"]["execution_state"] = "idle"
    report["execution"] = {"status": "running", "phase": "scheduler_task"}
    report["scheduler"]["scheduled_tasks"] = [
        {"id": "redpacket", "last_result": "running", "attempt_id": "attempt-redpacket"},
    ]

    assert fanxiu_bt._watch_should_auto_run_due(report) is False


def test_watch_due_batch_immediately_retries_failed_zero_delay_job(monkeypatch):
    initial = _report("daily-lingquan")
    initial["scheduler"]["due_tasks"][0].update({
        "last_result": "error",
        "last_run_at": "2026-07-24 20:30:00",
        "finished_at": "2026-07-24 20:30:05",
        "dispatch_level": 1,
        "window": ["20:30", "20:43"],
    })
    first_retry = _report("daily-lingquan")
    first_retry["scheduler"]["due_tasks"][0].update({
        "last_result": "error",
        "last_run_at": "2026-07-24 20:30:10",
        "finished_at": "2026-07-24 20:30:20",
        "dispatch_level": 1,
        "window": ["20:30", "20:43"],
    })
    completed = _report()
    completed["scheduler"]["next_action"] = "idle"
    reports = iter((first_retry, completed))
    dispatched: list[set[str]] = []

    def fake_auto_run(_report, *, exclude_task_ids, **_kwargs):
        dispatched.append(set(exclude_task_ids))
        return {
            "triggered": True,
            "status": "error" if len(dispatched) == 1 else "success",
            "dispatched_task_id": "daily-lingquan",
        }

    monkeypatch.setattr(fanxiu_bt, "_watch_auto_run_due", fake_auto_run)
    monkeypatch.setattr(
        fanxiu_bt,
        "_watch_wait_for_failure_cleanup",
        lambda report, **_kwargs: report,
    )
    monkeypatch.setattr(
        fanxiu_bt,
        "_build_doctor_report",
        lambda **_kwargs: deepcopy(next(reports)),
    )

    report = fanxiu_bt._watch_auto_run_due_batch(
        initial,
        log_limit=20,
        include_screenshot=False,
        take_screenshot=False,
    )

    assert dispatched == [set(), set()]
    assert report["auto_run_due"]["run_count"] == 2


def test_watch_due_batch_failed_immediate_retry_does_not_starve_later_job(monkeypatch):
    initial = _report("daily-mozu", "boss")
    for item in initial["scheduler"]["due_tasks"]:
        if item["id"] == "daily-mozu":
            item.update({
                "last_result": "error",
                "dispatch_level": 1,
                "next_time": "2026-07-24 20:30:00",
            })
        else:
            item["next_time"] = "2026-07-24 20:31:00"
    after_retry = deepcopy(initial)
    next(item for item in after_retry["scheduler"]["due_tasks"] if item["id"] == "daily-mozu")[
        "next_time"
    ] = "2026-07-24 20:32:00"
    completed = _report()
    completed["scheduler"]["next_action"] = "idle"
    reports = [after_retry, completed]
    dispatched: list[str] = []

    def fake_auto_run(_report, *, exclude_task_ids, **_kwargs):
        candidates = [
            item
            for item in _report["scheduler"]["due_tasks"]
            if item["id"] not in exclude_task_ids
        ]
        selected = min(candidates, key=lambda item: item["next_time"])["id"]
        dispatched.append(selected)
        return {
            "triggered": True,
            "status": "error" if selected == "daily-mozu" else "success",
            "dispatched_task_id": selected,
        }

    monkeypatch.setattr(fanxiu_bt, "_watch_auto_run_due", fake_auto_run)
    monkeypatch.setattr(
        fanxiu_bt,
        "_watch_wait_for_failure_cleanup",
        lambda report, **_kwargs: report,
    )
    monkeypatch.setattr(
        fanxiu_bt,
        "_build_doctor_report",
        lambda **_kwargs: deepcopy(reports.pop(0)),
    )

    report = fanxiu_bt._watch_auto_run_due_batch(
        initial,
        log_limit=20,
        include_screenshot=False,
        take_screenshot=False,
    )

    assert dispatched == ["daily-mozu", "boss"]
    assert report["auto_run_due"]["run_count"] == 2


def test_maintenance_summary_flags_today_missed_window_noop():
    from datetime import datetime

    report = _report()
    report["scheduler"]["due_tasks"] = []
    today = datetime.now().strftime("%Y-%m-%d")
    report["scheduler"]["scheduled_tasks"] = [
        {
            "id": "daily-lingquan",
            "label": "日常_灵泉",
            "last_result": "success",
            "last_run_at": f"{today} 21:15:29",
            "next_time": "2026-09-17 20:30:00",
            "last_message": "日常_灵泉：当前不在 20:30:00-20:40:59 入场/答题窗口，未执行游戏操作",
        }
    ]

    maintenance = fanxiu_bt._build_maintenance_summary(report)

    assert maintenance["missed_window_count"] == 1
    assert maintenance["missed_window_ids"] == ["daily-lingquan"]
    assert maintenance["severity"] == "attention"
    assert "日常_灵泉" in maintenance["summary"]


def test_maintenance_summary_does_not_treat_absent_activity_as_missed_dispatch():
    from datetime import datetime

    report = _report()
    report["scheduler"]["due_tasks"] = []
    today = datetime.now().strftime("%Y-%m-%d")
    report["scheduler"]["scheduled_tasks"] = [{
        "id": "legacy-daily-mozu", "label": "日常_魔祖",
        "last_result": "success", "last_run_at": f"{today} 12:30:11",
        "last_message": "日常_魔祖：已逐页核对日程活动卡，今日没有覆盖当前时点的魔祖活动，未执行游戏操作",
    }]
    maintenance = fanxiu_bt._build_maintenance_summary(report)
    assert maintenance["missed_window_count"] == 0
    assert maintenance["missed_window_ids"] == []


def test_maintenance_summary_ignores_yesterday_missed_window():
    from datetime import datetime, timedelta

    report = _report()
    report["scheduler"]["due_tasks"] = []
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    report["scheduler"]["scheduled_tasks"] = [
        {
            "id": "daily-lingquan",
            "label": "日常_灵泉",
            "last_result": "success",
            "last_run_at": f"{yesterday} 21:15:29",
            "next_time": "2026-09-16 20:30:00",
            "last_message": "日常_灵泉：当前不在 20:30:00-20:40:59 入场/答题窗口，未执行游戏操作",
        }
    ]

    maintenance = fanxiu_bt._build_maintenance_summary(report)

    assert maintenance["missed_window_count"] == 0


@pytest.mark.parametrize('complete,days_ago,confirmed', [(True,0,True),(False,0,False),(True,1,False)])
def test_missed_dispatch_keeps_actual_business_completion_separate(complete, days_ago, confirmed):
    from datetime import datetime, timedelta
    now = datetime.now()
    report = _report()
    report['scheduler']['due_tasks'] = []
    report['scheduler']['scheduled_tasks'] = [dict(
        id='daily-lingquan', label='日常_灵泉', last_result='success',
        last_run_at=now.replace(hour=0,minute=0,second=0).strftime('%Y-%m-%d %H:%M:%S'),
        last_message='窗口外，未执行游戏操作')]
    report['scheduler']['daily_audit'] = dict(
        updated_at=(now-timedelta(days=days_ago)).timestamp(), scan_complete=complete,
        mapped_completed=[dict(task_id='daily-lingquan',done=True,row_complete=True)])
    result = fanxiu_bt._build_maintenance_summary(report)
    assert result['missed_window_count'] == 1
    assert result['missed_window_tasks'][0]['business_confirmed_complete'] is confirmed
    assert ('日常页已确认完成' in result['summary']) is confirmed


def test_maintenance_summary_ignores_stale_daily_audit_snapshot():
    from datetime import datetime, timedelta

    report = _report()
    report["scheduler"]["due_tasks"] = []
    report["scheduler"]["daily_audit"] = {
        "updated_at": (datetime.now() - timedelta(days=3)).timestamp(),
        "mapped_incomplete": [{"task_id": "daily-boss", "title": "击败首领"}],
        "unmapped_incomplete": [{"task_id": "", "title": "参与宗门祈福"}],
    }
    report["scheduler"]["scheduled_tasks"] = [
        {"id": "daily-boss", "label": "日常_首领", "last_result": "success"},
    ]

    maintenance = fanxiu_bt._build_maintenance_summary(report)

    assert maintenance["daily_audit_stale"] is True
    assert maintenance["visual_incomplete_count"] == 0
    assert maintenance["visual_unmapped_incomplete_count"] == 0
    assert maintenance["severity"] == "ok"
    assert any("复核快照已过期" in item for item in maintenance["action_required"])


def test_maintenance_summary_uses_fresh_daily_audit_snapshot():
    from datetime import datetime

    report = _report()
    report["scheduler"]["due_tasks"] = []
    report["scheduler"]["daily_audit"] = {
        "updated_at": datetime.now().timestamp(),
        "mapped_incomplete": [],
        "unmapped_incomplete": [{"task_id": "", "title": "参与宗门祈福"}],
    }

    maintenance = fanxiu_bt._build_maintenance_summary(report)

    assert maintenance["daily_audit_stale"] is False
    assert maintenance["visual_unmapped_incomplete_count"] == 1
    assert maintenance["severity"] == "attention"


@pytest.mark.parametrize("days_ago,complete,expected", [(0,False,1),(1,False,0),(0,True,0)])
def test_runtime_business_deficit_survives_successful_trigger(days_ago,complete,expected):
    from datetime import datetime, timedelta
    now = datetime.now()
    report = _report()
    report['scheduler']['due_tasks'] = []
    report['scheduler']['scheduled_tasks'] = [dict(id='daily-xuanhuang',label='日常_玄荒',
        last_result='success',last_run_at=now.replace(hour=0,minute=0,second=0).strftime('%Y-%m-%d %H:%M:%S'))]
    report['business_facts'] = [dict(scheduler_task_id='daily-xuanhuang',business_complete=complete,
        reason='奖励次数耗尽，日常目标未满',updated_at=(now-timedelta(days=days_ago)).timestamp())]
    result = fanxiu_bt._build_maintenance_summary(report)
    assert result['business_incomplete_count'] == expected
    assert ('业务目标未完成：日常_玄荒' in result['summary']) is bool(expected)
