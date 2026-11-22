from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
import threading
import time
from pathlib import Path
from typing import Any, Callable

from filelock import FileLock, Timeout
from sqlmodel import Session

from pyxllib.prog.behavior_tree import Action, BehaviorTreeRunner, DynamicTime, IdleUntilNextWake, MemorySelector, NextWake, Root, Sequence, Status
from pyxllib.prog.schedule_policy import compute_next_trigger_at, schedule_policy_label

from backend.core.agents.contracts import AgentDispatch as CodexDispatch, AgentTaskRequest as CodexEscalationRequest
from backend.core.agents.dispatch import inspect_agent_dispatch as inspect_codex_dispatch
from backend.core.agents.dispatch import dispatch_agent_task as escalate_to_codex
from backend.core.ai.quota_refresh import AI_QUOTA_REFRESH_TASK_KEY, HAHAMODEL_BALANCE_TASK_KEY
from backend.core.ai.providers.origincoder_balance import (
    ORIGINCODER_BALANCE_JOB_TYPE, ORIGINCODER_BALANCE_TASK_KEY, ORIGINCODER_BALANCE_TIME,
)
from backend.core.runtime.desktop_layout import DESKTOP_LAYOUT_TASK_KEY, DESKTOP_LAYOUT_JOB_TYPE
from backend.core.jobs.executor import background_task_queue
from backend.core.jobs.local_runtime import find_active_local_job_run, submit_local_job
from backend.core.paper_research.references import REFERENCE_ENRICH_TASK_KEY, enrich_references_once
from backend.core.codex.weekly_quota import (
    CODEX_WEEKLY_QUOTA_RUN_TIME,
    CODEX_WEEKLY_QUOTA_TASK_KEY,
    collect_codex_weekly_quota_snapshot,
)
from backend.core.devices.dp_browser_tab_cleanup import (
    DP_BROWSER_TAB_CLEANUP_TASK_KEY,
    run_dp_browser_tab_cleanup,
)
from backend.core.attendance.course_completion import (
    COURSE_COMPLETION_RUN_TIME,
    COURSE_COMPLETION_TASK_KEY,
    enqueue_attendance_course_completion_job,
)
from backend.core.fanxiu.wechat_reminder import (
    FANXIU_WECHAT_BOSS_REMINDER_RUN_TIME,
    FANXIU_WECHAT_BOSS_REMINDER_TASK_KEY,
    FANXIU_WECHAT_SHENGZU_REMINDER_RUN_TIME,
    FANXIU_WECHAT_SHENGZU_REMINDER_TASK_KEY,
    FANXIU_WECHAT_SHENGZU_REMINDER_WEEKDAYS,
    enqueue_fanxiu_wechat_boss_reminder,
    enqueue_fanxiu_wechat_shengzu_reminder,
)
from backend.core.runtime.public_frontend_deploy import (
    PUBLIC_FRONTEND_DEPLOY_TASK_KEY,
    run_public_frontend_deploy_check,
)
from backend.core.resources.sealed_docs import SEALED_DOCS_CLEANUP_JOB_TYPE, SEALED_DOCS_CLEANUP_TASK_KEY
from backend.core.library.ruanyf_weekly_excerpt_book import (
    RUANYF_WEEKLY_EXCERPT_BOOK_RUN_TIME,
    RUANYF_WEEKLY_EXCERPT_BOOK_TASK_KEY,
    RUANYF_WEEKLY_EXCERPT_BOOK_WEEKDAYS,
    enqueue_ruanyf_weekly_excerpt_book_job,
)
from backend.core.library.x_archive import (
    TIBO_X_ARCHIVE_TASK_KEY,
    enqueue_tibo_x_archive_job,
)
from backend.core.settings import get_settings
from backend.core.messaging.wechat_unread_cleanup import TASK_KEY as WECHAT_UNREAD_TASK_KEY, RUN_TIME as WECHAT_UNREAD_RUN_TIME, enqueue_unread_cleanup
from backend.core.notes.weekly_scheduler import RUANYF_WEEKLY_TASK_NAME, enqueue_ruanyf_weekly_note_job
from backend.core.notes.maintenance import NOTE_MAINTENANCE_TASK_KEY, enqueue_note_maintenance
from backend.core.xiaoe.incremental_job import (
    XIAOE_INCREMENTAL_UPDATE_RUN_TIME,
    XIAOE_INCREMENTAL_UPDATE_TASK_KEY,
    XIAOE_INCREMENTAL_UPDATE_WEEKDAYS,
    enqueue_xiaoe_incremental_update_job,
)
from backend.models import AppSetting
from backend.core.reference_data.exchange_rates import TASK_KEY as EXCHANGE_RATES_TASK_KEY
from backend.core.plugins.extensions import plugin_values


TaskAction = Callable[[], Any]
from backend.core.video.chan_transcription import TASK_KEY as CHAN_TRANSCRIPTION_TASK_KEY, enqueue_chan_transcription
from backend.core.video.ocr_jobs import TASK_KEY as VIDEO_STUDY_OCR_TASK_KEY, enqueue_video_study_ocr
from backend.core.video.subscriptions import TASK_KEY as VIDEO_SUBSCRIPTIONS_TASK_KEY, enqueue_subscription_check
CODEX_DIARY_RUN_TIME = "00:10"
ATTENDANCE_SUMMARY_RUN_TIME = "00:00"
STORAGE_ANALYSIS_RUN_TIME = "01:00"
MARKET_QUOTE_REFRESH_TASK_KEY = "market_quote_refresh"
GIT_MAINTENANCE_TASK_KEY = "git_maintenance"
MARKET_INTRADAY_PERSIST_TASK_KEY = "market_intraday_persist"
MARKET_INTRADAY_PERSIST_RUN_TIME = "16:30"
HK_CONNECT_MOMENTUM_REVIEW_TASK_KEY = "hk_connect_momentum_review"
SKILLDEP_AUTO_FINALIZE_TASK_KEY = "skilldep_auto_finalize"
SKILLDEP_RESUME_TASK_KEY = "skilldep_resume"
SKILLDEP_MAINTENANCE_TASK_KEY = "skilldep_maintenance"
SKILLDEP_DELIVERY_WATCH_TASK_KEY = "skilldep_delivery_watch"
HK_CONNECT_MOMENTUM_REVIEW_RUN_TIME = "17:40"
WECHAT_ARCHIVE_INCREMENTAL_SYNC_TASK_KEY = "wechat_archive_incremental_sync"
WECHAT_MOMENTS_INCREMENTAL_SYNC_TASK_KEY = "wechat_moments_incremental_sync"
NOTE_SHEET_PAGE_SNAPSHOT_BACKFILL_TASK_KEY = "note_sheet_page_snapshot_backfill"
RIME_CONTEXT_REFRESH_TASK_KEY = "rime_context_refresh"
OBJECT_COMMIT_RETENTION_TASK_KEY = "object_commit_retention"
RIME_CONTEXT_LINT_TASK_KEY = "rime_context_lint"
RUANYF_WEEKLY_START_TIME = "06:00"
PUBLIC_FRONTEND_DEPLOY_INTERVAL_MINUTES = 5
SEALED_DOCS_CLEANUP_INTERVAL_MINUTES = 5
BACKGROUND_TASK_SCHEDULE_STATE_VERSION = 21
BACKGROUND_QUEUE_POLL_SECONDS = 1.0
BACKGROUND_TASK_AI_ESCALATION_POLL_SECONDS = 30
BACKGROUND_TASK_FAILURE_STATE_KEY = "background_task_failures"
SCHEDULE_VERSIONED_TASK_KEYS = {
    WECHAT_UNREAD_TASK_KEY,
    DESKTOP_LAYOUT_TASK_KEY,
    AI_QUOTA_REFRESH_TASK_KEY,
    "codex_diary_yesterday_import",
    CODEX_WEEKLY_QUOTA_TASK_KEY,
    RUANYF_WEEKLY_TASK_NAME,
    RUANYF_WEEKLY_EXCERPT_BOOK_TASK_KEY,
    TIBO_X_ARCHIVE_TASK_KEY,
    "attendance_summary_monthly_templates",
    COURSE_COMPLETION_TASK_KEY,
    "storage_analysis",
    MARKET_QUOTE_REFRESH_TASK_KEY,
    MARKET_INTRADAY_PERSIST_TASK_KEY,
    HK_CONNECT_MOMENTUM_REVIEW_TASK_KEY,
    FANXIU_WECHAT_BOSS_REMINDER_TASK_KEY,
    FANXIU_WECHAT_SHENGZU_REMINDER_TASK_KEY,
    WECHAT_ARCHIVE_INCREMENTAL_SYNC_TASK_KEY,
    WECHAT_MOMENTS_INCREMENTAL_SYNC_TASK_KEY,
    NOTE_SHEET_PAGE_SNAPSHOT_BACKFILL_TASK_KEY,
    OBJECT_COMMIT_RETENTION_TASK_KEY,
    SEALED_DOCS_CLEANUP_TASK_KEY,
    REFERENCE_ENRICH_TASK_KEY,
    RIME_CONTEXT_REFRESH_TASK_KEY,
    RIME_CONTEXT_LINT_TASK_KEY,
    DP_BROWSER_TAB_CLEANUP_TASK_KEY,
    SKILLDEP_AUTO_FINALIZE_TASK_KEY,
    SKILLDEP_RESUME_TASK_KEY,
    SKILLDEP_MAINTENANCE_TASK_KEY,
    SKILLDEP_DELIVERY_WATCH_TASK_KEY,
    PUBLIC_FRONTEND_DEPLOY_TASK_KEY,
    XIAOE_INCREMENTAL_UPDATE_TASK_KEY,
}


@dataclass(frozen=True)
class BackgroundTaskSpec:
    key: str
    title: str
    category: str
    description: str
    schedule_label: str
    retry_label: str
    action: TaskAction
    manual_warning: str = ""
    default_visible: bool = True
    # Job-owned absolute time decisions. Scheduler does not interpret business windows.
    start_time: Callable[[dt.datetime], dt.datetime] | None = None
    retry_time: Callable[[dt.datetime], dt.datetime] | None = None


DEFAULT_ENABLED_TASK_KEYS: set[str] = {
    EXCHANGE_RATES_TASK_KEY,
    VIDEO_SUBSCRIPTIONS_TASK_KEY,
    WECHAT_UNREAD_TASK_KEY,
    VIDEO_STUDY_OCR_TASK_KEY,
    NOTE_MAINTENANCE_TASK_KEY,
    AI_QUOTA_REFRESH_TASK_KEY,
    ORIGINCODER_BALANCE_TASK_KEY,
    OBJECT_COMMIT_RETENTION_TASK_KEY,
    SEALED_DOCS_CLEANUP_TASK_KEY,
    REFERENCE_ENRICH_TASK_KEY,
}


class _StoppableBehaviorTreeRunner(BehaviorTreeRunner):
    def __init__(
        self,
        *args: Any,
        stop_event: threading.Event,
        wake_event: threading.Event,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._stop_event = stop_event
        self._wake_event = wake_event

    def sleep(self, seconds: float) -> None:
        deadline = time.monotonic() + max(0.0, float(seconds))
        while not self._stop_event.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            wait_seconds = min(remaining, 1.0)
            self._wake_event.wait(wait_seconds)
            if self._wake_event.is_set():
                self._wake_event.clear()
                return


def _setting_key(task_key: str) -> str:
    return f"background_task.{task_key}.enabled"


def _deleted_setting_key(task_key: str) -> str:
    return f"background_task.{task_key}.deleted"


def _schedule_policy_setting_key(task_key: str) -> str:
    return f"background_task.{task_key}.schedule_policy"


def _retry_after_policy(minutes: int) -> dict[str, Any]:
    return {
        "on_failure": {"type": "retry_after", "minutes": minutes},
        "on_timeout": {"type": "retry_after", "minutes": minutes},
    }


def _job_schedule_policy(
    trigger: dict[str, Any],
    *,
    retry_minutes: int | None = None,
    escalate_after_failures: int | None = None,
) -> dict[str, Any]:
    policy: dict[str, Any] = {
        "enabled": True,
        "trigger": trigger,
        "action": {"type": "enqueue"},
        "concurrency": {"scope": "group", "policy": "queue"},
    }
    if retry_minutes:
        policy["outcome"] = _retry_after_policy(retry_minutes)
    if escalate_after_failures:
        policy["escalation"] = {
            "type": "codex",
            "after_consecutive_failures": max(1, int(escalate_after_failures)),
        }
    return policy


def _storage_analysis_schedule_policy() -> dict[str, Any]:
    cron = ""
    try:
        from apscheduler.triggers.cron import CronTrigger
        from backend.db import engine

        with Session(engine) as session:
            row = session.get(AppSetting, "storage.schedule")
            if row and isinstance(row.value, dict):
                cron = str(row.value.get("cron_expression") or "").strip()
        if cron:
            CronTrigger.from_crontab(cron)
    except Exception:
        cron = ""

    if cron:
        return _job_schedule_policy({"type": "cron", "expression": cron})
    return _job_schedule_policy({"type": "daily", "time": STORAGE_ANALYSIS_RUN_TIME})


def _default_background_task_schedule_policy(task_key: str) -> dict[str, Any] | None:
    if task_key == GIT_MAINTENANCE_TASK_KEY:
        return _job_schedule_policy({"type": "cron", "expression": "0 */2 * * *"})
    if task_key == EXCHANGE_RATES_TASK_KEY:
        return _job_schedule_policy({'type': 'weekly', 'weekdays': [1], 'time': '06:00'}, retry_minutes=1440)
    if task_key == VIDEO_SUBSCRIPTIONS_TASK_KEY:
        return _job_schedule_policy({'type': 'daily', 'time': '00:00'}, retry_minutes=30)
    if task_key == CHAN_TRANSCRIPTION_TASK_KEY:
        return _job_schedule_policy({'type': 'interval', 'minutes': 1, 'anchor': 'last_finish'})
    if task_key == VIDEO_STUDY_OCR_TASK_KEY:
        return _job_schedule_policy({'type': 'interval', 'minutes': 2, 'anchor': 'last_finish'})
    for policies in plugin_values("background_task_schedule_policies"):
        if task_key in policies:
            return policies[task_key]
    if task_key == DESKTOP_LAYOUT_TASK_KEY:
        return _job_schedule_policy({"type": "cron", "expression": "0 * * * *"}, retry_minutes=5)
    if task_key == AI_QUOTA_REFRESH_TASK_KEY:
        # Clock-aligned hourly probes. A failure waits for the next HH:00
        # trigger instead of retrying from the previous finish timestamp.
        return _job_schedule_policy({"type": "cron", "expression": "0 * * * *"})
    if task_key == 'hahamodel_daily_errors':
        return _job_schedule_policy({"type": "daily", "time": "00:00"}, retry_minutes=10)
    if task_key == HAHAMODEL_BALANCE_TASK_KEY:
        return _job_schedule_policy({'type': 'daily', 'time': '00:00'})
    if task_key == ORIGINCODER_BALANCE_TASK_KEY:
        return _job_schedule_policy({'type': 'daily', 'time': ORIGINCODER_BALANCE_TIME})
    if task_key == NOTE_MAINTENANCE_TASK_KEY:
        return _job_schedule_policy({"type": "daily", "time": "00:00"}, retry_minutes=10)
    if task_key == OBJECT_COMMIT_RETENTION_TASK_KEY:
        return _job_schedule_policy({"type": "daily", "time": "03:40"}, retry_minutes=30)
    if task_key == SEALED_DOCS_CLEANUP_TASK_KEY:
        return _job_schedule_policy(
            {"type": "interval", "minutes": SEALED_DOCS_CLEANUP_INTERVAL_MINUTES, "anchor": "last_finish"}
        )
    if task_key == CODEX_WEEKLY_QUOTA_TASK_KEY:
        return _job_schedule_policy(
            {"type": "daily", "time": CODEX_WEEKLY_QUOTA_RUN_TIME},
            retry_minutes=10,
            escalate_after_failures=3,
        )
    if task_key == "codex_diary_yesterday_import":
        return _job_schedule_policy({"type": "daily", "time": CODEX_DIARY_RUN_TIME}, retry_minutes=10)
    if task_key == RUANYF_WEEKLY_TASK_NAME:
        return _job_schedule_policy(
            {"type": "weekly", "weekdays": [5], "time": RUANYF_WEEKLY_START_TIME},
            retry_minutes=10,
        )
    if task_key == RUANYF_WEEKLY_EXCERPT_BOOK_TASK_KEY:
        return _job_schedule_policy(
            {
                "type": "weekly",
                "weekdays": list(RUANYF_WEEKLY_EXCERPT_BOOK_WEEKDAYS),
                "time": RUANYF_WEEKLY_EXCERPT_BOOK_RUN_TIME,
            },
            retry_minutes=10,
        )
    if task_key == TIBO_X_ARCHIVE_TASK_KEY:
        return _job_schedule_policy(
            {"type": "interval", "minutes": 60, "anchor": "last_finish"},
            retry_minutes=10,
        )
    if task_key == "attendance_summary_monthly_templates":
        return None  # 月末已由独立考勤行为树调度，保留手工补跑入口。
    if task_key == COURSE_COMPLETION_TASK_KEY:
        return _job_schedule_policy({"type": "daily", "time": COURSE_COMPLETION_RUN_TIME}, retry_minutes=10)
    if task_key == FANXIU_WECHAT_BOSS_REMINDER_TASK_KEY:
        return _job_schedule_policy({"type": "daily", "time": FANXIU_WECHAT_BOSS_REMINDER_RUN_TIME})
    if task_key == FANXIU_WECHAT_SHENGZU_REMINDER_TASK_KEY:
        return _job_schedule_policy(
            {
                "type": "weekly",
                "weekdays": list(FANXIU_WECHAT_SHENGZU_REMINDER_WEEKDAYS),
                "time": FANXIU_WECHAT_SHENGZU_REMINDER_RUN_TIME,
            }
        )
    if task_key == MARKET_QUOTE_REFRESH_TASK_KEY:
        return _job_schedule_policy({"type": "interval", "minutes": 60, "anchor": "last_finish"})
    if task_key == MARKET_INTRADAY_PERSIST_TASK_KEY:
        return _job_schedule_policy({"type": "daily", "time": MARKET_INTRADAY_PERSIST_RUN_TIME}, retry_minutes=10)
    if task_key == HK_CONNECT_MOMENTUM_REVIEW_TASK_KEY:
        return _job_schedule_policy({"type": "daily", "time": HK_CONNECT_MOMENTUM_REVIEW_RUN_TIME}, retry_minutes=10)
    if task_key == WECHAT_ARCHIVE_INCREMENTAL_SYNC_TASK_KEY:
        return _job_schedule_policy(
            {"type": "interval", "minutes": 120, "anchor": "last_finish"},
            retry_minutes=10,
        )
    if task_key == WECHAT_UNREAD_TASK_KEY:
        # GUI maintenance is one bounded daily attempt; account/window failures
        # must not hammer a newly logged-out account every ten minutes.
        return _job_schedule_policy({'type': 'daily', 'time': WECHAT_UNREAD_RUN_TIME})
    if task_key == WECHAT_MOMENTS_INCREMENTAL_SYNC_TASK_KEY:
        return _job_schedule_policy(
            {"type": "interval", "minutes": 360, "anchor": "last_finish"},
            retry_minutes=10,
        )
    if task_key == RIME_CONTEXT_REFRESH_TASK_KEY:
        return _job_schedule_policy({"type": "interval", "minutes": 360, "anchor": "last_finish"}, retry_minutes=10)
    if task_key == RIME_CONTEXT_LINT_TASK_KEY:
        return _job_schedule_policy({"type": "daily", "time": "03:20"}, retry_minutes=10)
    if task_key == DP_BROWSER_TAB_CLEANUP_TASK_KEY:
        return _job_schedule_policy({"type": "interval", "minutes": 60, "anchor": "last_finish"})
    if task_key == SKILLDEP_AUTO_FINALIZE_TASK_KEY:
        return _job_schedule_policy({"type": "interval", "minutes": 30, "anchor": "last_finish"})
    if task_key == SKILLDEP_MAINTENANCE_TASK_KEY:
        return _job_schedule_policy({"type": "cron", "expression": "*/30 * * * *"})
    if task_key == SKILLDEP_DELIVERY_WATCH_TASK_KEY:
        return _job_schedule_policy({"type": "cron", "expression": "*/30 * * * *"},
                                    escalate_after_failures=1)
    if task_key == SKILLDEP_RESUME_TASK_KEY:
        return _job_schedule_policy({"type": "interval", "minutes": 10, "anchor": "last_finish"})

    if task_key == REFERENCE_ENRICH_TASK_KEY:
        return _job_schedule_policy({'type': 'interval', 'minutes': 60, 'anchor': 'last_finish'}, retry_minutes=30)
    if task_key == PUBLIC_FRONTEND_DEPLOY_TASK_KEY:
        return _job_schedule_policy(
            {
                "type": "interval",
                "minutes": PUBLIC_FRONTEND_DEPLOY_INTERVAL_MINUTES,
                "anchor": "last_finish",
            },
            retry_minutes=5,
        )
    if task_key == XIAOE_INCREMENTAL_UPDATE_TASK_KEY:
        return _job_schedule_policy(
            {
                "type": "weekly",
                "weekdays": list(XIAOE_INCREMENTAL_UPDATE_WEEKDAYS),
                "time": XIAOE_INCREMENTAL_UPDATE_RUN_TIME,
            },
            retry_minutes=30,
        )
    if task_key == "storage_analysis":
        return _storage_analysis_schedule_policy()
    return None


def _read_background_task_schedule_policy(task_key: str, session: Session | None = None) -> dict[str, Any] | None:
    def _read(current_session: Session) -> dict[str, Any] | None:
        row = current_session.get(AppSetting, _schedule_policy_setting_key(task_key))
        if not row or not isinstance(row.value, dict):
            return None
        policy = row.value.get("policy")
        return dict(policy) if isinstance(policy, dict) else None

    if session is not None:
        return _read(session)

    from backend.db import engine

    with Session(engine) as current_session:
        return _read(current_session)


def _effective_background_task_schedule_policy(task_key: str, *, enabled: bool | None = None) -> dict[str, Any] | None:
    policy = _read_background_task_schedule_policy(task_key) or _default_background_task_schedule_policy(task_key)
    if policy is None:
        return None
    policy = dict(policy)
    policy["enabled"] = bool(_is_task_enabled(task_key) if enabled is None else enabled)
    return policy


def set_background_task_schedule_policy(task_key: str, policy: dict[str, Any] | None) -> None:
    from backend.db import engine

    with Session(engine) as session:
        row = session.get(AppSetting, _schedule_policy_setting_key(task_key))
        if policy:
            if row is None:
                row = AppSetting(key=_schedule_policy_setting_key(task_key))
            next_policy = dict(policy)
            next_policy["enabled"] = True
            row.value = {"policy": next_policy}
            row.updated_at = time.time()
            session.add(row)
        elif row is not None:
            session.delete(row)
        session.commit()


def _is_task_deleted(task_key: str, session: Session | None = None) -> bool:
    def _read(current_session: Session) -> bool:
        row = current_session.get(AppSetting, _deleted_setting_key(task_key))
        if row and isinstance(row.value, dict):
            return bool(row.value.get("deleted", False))
        spec = get_background_task_spec(task_key)
        return bool(spec and not spec.default_visible)

    if session is not None:
        return _read(session)

    from backend.db import engine

    with Session(engine) as current_session:
        return _read(current_session)


def _is_task_enabled(task_key: str) -> bool:
    from backend.db import engine

    with Session(engine) as session:
        if _is_task_deleted(task_key, session):
            return False
        row = session.get(AppSetting, _setting_key(task_key))
        if row and isinstance(row.value, dict):
            return bool(row.value.get("enabled", False))
        if task_key in DEFAULT_ENABLED_TASK_KEYS:
            return True
        if task_key == "storage_analysis":
            storage_row = session.get(AppSetting, "storage.schedule")
            if storage_row and isinstance(storage_row.value, dict):
                return bool(storage_row.value.get("schedule_enabled", False))
    return False


def is_background_task_enabled(task_key: str) -> bool:
    """Read the persisted switch for long-lived jobs that must honor UI disable."""
    return _is_task_enabled(task_key)


def set_background_task_enabled(task_key: str, enabled: bool) -> None:
    from backend.db import engine

    with Session(engine) as session:
        row = session.get(AppSetting, _setting_key(task_key))
        if row is None:
            row = AppSetting(key=_setting_key(task_key))
        row.value = {"enabled": bool(enabled)}
        row.updated_at = time.time()
        session.add(row)
        session.commit()


def set_background_task_deleted(task_key: str, deleted: bool = True) -> None:
    from backend.db import engine

    with Session(engine) as session:
        deleted_row = session.get(AppSetting, _deleted_setting_key(task_key))
        if deleted_row is None:
            deleted_row = AppSetting(key=_deleted_setting_key(task_key))
        deleted_row.value = {"deleted": bool(deleted)}
        deleted_row.updated_at = time.time()
        session.add(deleted_row)

        if deleted:
            enabled_row = session.get(AppSetting, _setting_key(task_key))
            if enabled_row is None:
                enabled_row = AppSetting(key=_setting_key(task_key))
            enabled_row.value = {"enabled": False}
            enabled_row.updated_at = time.time()
            session.add(enabled_row)

        session.commit()


def is_background_task_visible(task_key: str, session: Session | None = None) -> bool:
    return not _is_task_deleted(task_key, session)


def _enqueue_storage_analysis() -> str:
    from backend.core.jobs.management import enqueue_storage_analysis_job

    return enqueue_storage_analysis_job()


def _enqueue_attendance_summary() -> str:
    active = find_active_local_job_run("attendance.summary-templates")
    if active is not None:
        return active.id
    return submit_local_job(job_type="attendance.summary-templates", payload={}).id


def _enqueue_codex_diary() -> str | None:
    from backend.core.notes.diary_management import maybe_enqueue_codex_diary_yesterday_import

    return maybe_enqueue_codex_diary_yesterday_import(trigger_reason="scheduled")


def _enqueue_codex_weekly_quota_snapshot() -> str:
    task_id, _queued = background_task_queue.enqueue_once(
        CODEX_WEEKLY_QUOTA_TASK_KEY,
        collect_codex_weekly_quota_snapshot,
        resource_lock="resource:codex-cli",
    )
    return task_id


def _enqueue_ruanyf_weekly_note() -> str | None:
    return enqueue_ruanyf_weekly_note_job()


def _run_market_quote_refresh_job() -> None:
    from sqlmodel import select

    from backend.core.stock import refresh_market_quotes_from_akshare
    from backend.db import engine
    from backend.models import EastmoneyPositionSnapshot

    with Session(engine) as session:
        user_ids = sorted(
            {
                int(user_id)
                for user_id in session.exec(select(EastmoneyPositionSnapshot.user_id).distinct()).all()
                if user_id is not None
            }
        )
        if not user_ids:
            print("Market quote refresh skipped: no Eastmoney positions.")
            return

        refreshed_count = 0
        error_count = 0
        failures: list[str] = []
        for user_id in user_ids:
            try:
                result = refresh_market_quotes_from_akshare(session, user_id=user_id)
            except Exception as exc:
                failures.append(f"user={user_id}: {exc}")
                continue
            refreshed_count += result.refreshed_count
            error_count += result.error_count

    message = f"Market quote refresh completed: users={len(user_ids)} refreshed={refreshed_count} errors={error_count}"
    if failures:
        message += " failures=" + " | ".join(failures[:3])
    print(message)


def _enqueue_market_quote_refresh() -> str | None:
    active = find_active_local_job_run("stock.market-quote-refresh")
    if active is not None:
        return active.id
    return submit_local_job(job_type="stock.market-quote-refresh", payload={}).id


def _run_market_intraday_persist_job() -> dict:
    from backend.core.stock.market_queries import run_market_intraday_persist_snapshot_job

    payload = run_market_intraday_persist_snapshot_job()
    print(
        "Market intraday persist completed: "
        f"persisted={payload.get('persisted')} "
        f"failed={payload.get('failed')}"
    )
    return payload


def _enqueue_market_intraday_persist() -> str | None:
    active = find_active_local_job_run("stock.market-intraday-persist")
    if active is not None:
        return active.id
    return submit_local_job(job_type="stock.market-intraday-persist", payload={}).id


def _run_hk_connect_momentum_review_job() -> dict:
    from backend.core.stock.strategy_service import run_hk_connect_momentum_review_snapshot_job

    payload = run_hk_connect_momentum_review_snapshot_job()
    print(
        "HK connect momentum review completed: "
        f"signal_date={payload.get('signal_date')} "
        f"action={payload.get('action')} "
        f"selected={len(payload.get('selected') or [])}"
    )
    return payload


def _enqueue_hk_connect_momentum_review() -> str | None:
    active = find_active_local_job_run("stock.hk-connect-momentum-review")
    if active is not None:
        return active.id
    return submit_local_job(job_type="stock.hk-connect-momentum-review", payload={}).id


def _enqueue_wechat_archive_incremental_sync() -> str | None:
    from backend.core.messaging.wechat_archive_sync import _enqueue_wechat_db_live_sync

    try:
        return _enqueue_wechat_db_live_sync({
            "mode": "db_storage_live",
            "save_media": True,
        })
    except Exception as exc:
        if getattr(exc, "status_code", None) == 409:
            print("WeChat archive sync skipped: task already queued or running.")
            return None
        raise


def _enqueue_wechat_moments_incremental_sync() -> str | None:
    active = find_active_local_job_run("archive.wechat-moments")
    if active is not None:
        return active.id
    return submit_local_job(
        job_type="archive.wechat-moments",
        payload={"download_media": True, "media_preview_limit": 100},
    ).id


def _run_note_sheet_page_snapshot_backfill_job() -> dict[str, Any]:
    from backend.core.notes.sheet_read import backfill_default_sheet_page_snapshots
    from backend.db import engine

    with Session(engine) as session:
        result = backfill_default_sheet_page_snapshots(session)
    print(
        "Note sheet page snapshot backfill completed: "
        f"candidates={result.get('candidate_count')} "
        f"processed={len(result.get('processed') or [])} "
        f"created={result.get('created')} "
        f"refreshed={result.get('refreshed')} "
        f"skipped={len(result.get('skipped') or [])}"
    )
    return result


def _run_object_commit_retention_job() -> dict[str, Any]:
    from backend.core.collaboration.objects import prune_all_commits
    from backend.core.project_graph.document_refs import REFERENCE_MUTATION_PREFIX
    from backend.db import engine

    with Session(engine) as session:
        result = prune_all_commits(session, REFERENCE_MUTATION_PREFIX)
    print(f"Object commit retention: documents={result['documents']} removed={result['removed']}")
    return result


def _enqueue_object_commit_retention() -> str | None:
    active = find_active_local_job_run("collaboration.commit-retention")
    if active is not None:
        return active.id
    return submit_local_job(job_type="collaboration.commit-retention", payload={}).id


def _enqueue_sealed_docs_cleanup() -> str | None:
    active = find_active_local_job_run(SEALED_DOCS_CLEANUP_JOB_TYPE)
    if active is not None:
        return active.id
    return submit_local_job(job_type=SEALED_DOCS_CLEANUP_JOB_TYPE, payload={}).id


def _enqueue_note_sheet_page_snapshot_backfill() -> str | None:
    active = find_active_local_job_run("notes.sheet-page-snapshot-backfill")
    if active is not None:
        return active.id
    return submit_local_job(job_type="notes.sheet-page-snapshot-backfill", payload={}).id


def _run_rime_context_refresh_job() -> dict[str, Any]:
    from backend.core.ai.rime_context_prediction import refresh_rime_context_prediction_tree

    result = refresh_rime_context_prediction_tree(limit=50000, source="snapshot")
    print(
        "Rime context refresh completed: "
        f"available={result.get('available')} "
        f"status={result.get('status')} "
        f"nodes={len(result.get('nodes') or [])}"
    )
    return result


def _enqueue_rime_context_refresh() -> str | None:
    active = find_active_local_job_run("rime.context-refresh")
    if active is not None:
        return active.id
    return submit_local_job(job_type="rime.context-refresh", payload={}).id


def _run_rime_context_lint_job() -> dict[str, Any]:
    from backend.core.ai.rime_context_prediction import collect_rime_context_prediction_lint

    result = collect_rime_context_prediction_lint(source="all")
    print(
        "Rime context lint completed: "
        f"available={result.get('available')} "
        f"status={result.get('status')} "
        f"issues={len(result.get('issues') or [])}"
    )
    return result


def _enqueue_rime_context_lint() -> str | None:
    active = find_active_local_job_run("rime.context-lint")
    if active is not None:
        return active.id
    return submit_local_job(job_type="rime.context-lint", payload={}).id


def _enqueue_dp_browser_tab_cleanup() -> str | None:
    active = find_active_local_job_run("browser.dp-tab-cleanup")
    if active is not None:
        return active.id
    return submit_local_job(job_type="browser.dp-tab-cleanup", payload={}).id


def _enqueue_skilldep_auto_finalize() -> str | None:
    active = find_active_local_job_run("skilldep.auto-finalize")
    if active is not None:
        return active.id
    return submit_local_job(job_type="skilldep.auto-finalize", payload={}).id


def _enqueue_skilldep_maintenance() -> str | None:
    active = find_active_local_job_run("skilldep.maintenance")
    if active:
        return active.id
    return submit_local_job(job_type="skilldep.maintenance", payload={}).id


def _enqueue_skilldep_delivery_watch() -> str:
    from backend.core.jobs.local_runtime import submit_local_job_once
    run, _ = submit_local_job_once(job_type='skilldep.delivery-watch', payload={'continuous': True},
                                   dedup_key='skilldep-delivery-watch')
    return run.id


def _enqueue_skilldep_resume() -> str | None:
    active = find_active_local_job_run("skilldep.resume")
    if active is not None:
        return active.id
    return submit_local_job(job_type="skilldep.resume", payload={}).id


def _enqueue_public_frontend_deploy() -> str | None:
    active = find_active_local_job_run("frontend.public-deploy-check")
    if active is not None:
        return active.id
    return submit_local_job(job_type="frontend.public-deploy-check", payload={}).id


def _enqueue_ai_quota_refresh() -> str:
    active = find_active_local_job_run("ai.quota-refresh")
    if active is not None:
        return active.id
    return submit_local_job(job_type="ai.quota-refresh", payload={}).id


def _enqueue_git_maintenance() -> str:
    active = find_active_local_job_run("git.maintenance")
    return active.id if active else submit_local_job(job_type="git.maintenance", payload={}).id


def enqueue_hahamodel_errors() -> str:
    active = find_active_local_job_run('ai.hahamodel-errors')
    return active.id if active else submit_local_job(job_type='ai.hahamodel-errors', payload={}).id


def enqueue_hahamodel_balance() -> str:
    active = find_active_local_job_run('ai.hahamodel-balance')
    return active.id if active else submit_local_job(job_type='ai.hahamodel-balance', payload={}).id


def enqueue_origincoder_balance() -> str:
    active = find_active_local_job_run(ORIGINCODER_BALANCE_JOB_TYPE)
    return active.id if active else submit_local_job(job_type=ORIGINCODER_BALANCE_JOB_TYPE, payload={}).id


def enqueue_desktop_layout_alignment() -> str:
    """Submit one durable, deduplicated desktop check; lease ownership is execution-side."""
    active = find_active_local_job_run(DESKTOP_LAYOUT_JOB_TYPE)
    if active is not None:
        return active.id
    return submit_local_job(job_type=DESKTOP_LAYOUT_JOB_TYPE, payload={}).id


def enqueue_exchange_rates_refresh() -> str:
    active = find_active_local_job_run('reference.exchange-rates-refresh')
    return active.id if active else submit_local_job(job_type='reference.exchange-rates-refresh', payload={}).id


BACKGROUND_TASK_SPECS: tuple[BackgroundTaskSpec, ...] = (
    BackgroundTaskSpec(key=EXCHANGE_RATES_TASK_KEY, title='参考汇率周更', category='基础数据',
        description='更新 ECB 同日多币种参考汇率，供费用估算等模块复用；失败保留最后有效快照。',
        schedule_label='每周一 06:00', retry_label='失败后 24 小时重试', action=enqueue_exchange_rates_refresh),
    BackgroundTaskSpec(key=VIDEO_SUBSCRIPTIONS_TASK_KEY, title='视频工坊 UP 主更新', category='媒体',
        description='检查已订阅 UP 主的新投稿，增量导入视频工坊；保留当前观看位置和手工目录。',
        schedule_label='每天 00:00', retry_label='失败后 30 分钟重试', action=enqueue_subscription_check),
    BackgroundTaskSpec(key=CHAN_TRANSCRIPTION_TASK_KEY, title='禅课闲时字幕补齐', category='媒体',
        description='资源空闲时逐段识别禅课，120 秒音频一个检查点；保留人工修订，可禁用暂停。',
        schedule_label='每分钟检查资源', retry_label='失败后按队列退避', action=enqueue_chan_transcription),
    BackgroundTaskSpec(key=VIDEO_STUDY_OCR_TASK_KEY, title='闲时画面字幕校正', category='媒体',
        description='已有字幕的视频在资源空闲时全宽检测画面字幕；只对变化画面 OCR，高置信度自动校正，异常保留待复核。',
        schedule_label='每两分钟检查资源', retry_label='单视频失败后一小时退避，最多三次',
        action=enqueue_video_study_ocr),
    BackgroundTaskSpec(
        key=HAHAMODEL_BALANCE_TASK_KEY, title='hahamodel 每日余额检查', category='AI',
        description='每天 00:00 通过账户登录检查余额及停用后新增消耗；失败保留上次结果，次日再查，不连续重试。',
        schedule_label='每天 00:00', retry_label='失败后次日再查', action=enqueue_hahamodel_balance,
    ),
    BackgroundTaskSpec(
        key=ORIGINCODER_BALANCE_TASK_KEY, title='OriginCoder 每日余额检查', category='AI',
        description='每天读取 OriginCoder 美元钱包余额。查询失败时保留上次成功结果。',
        schedule_label=f'每天 {ORIGINCODER_BALANCE_TIME}', retry_label='失败后次日再查',
        action=enqueue_origincoder_balance,
    ),
    BackgroundTaskSpec(
        key='hahamodel_daily_errors', title='hahamodel 每日错误统计', category='AI',
        description='按上海时区每天 00:00 统计昨天 hahamodel 网站错误（含计费后的流式中断）及 CodeHub 全程已记录请求错误（含重试）；分别保留分类，来源可能重叠，不相加。',
        schedule_label='每天 00:00', retry_label='失败后 10 分钟重试', action=enqueue_hahamodel_errors,
    ),
    BackgroundTaskSpec(
        key=DESKTOP_LAYOUT_TASK_KEY,
        title="桌面布局对齐",
        category="本机维护",
        description="每小时按当前显示器工作区检查 Codex 左半屏；微信 code4102 固定为视觉执行器标准尺寸贴右半屏左上角，OpenCode、Tabby 共享右半屏并保留相互层级；模拟器保留自身尺寸贴右上角，TIM 和最大化浏览器置底。仅纠正偏移并保留工作窗口层级，未打开的应用与占用中的桌面跳过。",
        schedule_label="每个整点",
        retry_label="失败后 5 分钟重试",
        action=enqueue_desktop_layout_alignment,
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=AI_QUOTA_REFRESH_TASK_KEY,
        title="本机 AI 额度自动更新",
        category="AI",
        description="每小时整点采集 Codex、OpenCode Go、DeepSeek 和 OpenAI 实际账单余额。失败等待下一个整点正常调度，不进行分钟级重试。发现 Codex 额度重置时，由 code4102 发送提醒。",
        schedule_label="每个整点",
        retry_label="失败后下次调度重试",
        action=_enqueue_ai_quota_refresh,
    ),
    BackgroundTaskSpec(
        key=GIT_MAINTENANCE_TASK_KEY,
        title="Git 维护",
        category="本机维护",
        description="检查三个仓库的提交和推送，保存结果，新异常交由灵网维护会话处理。",
        schedule_label="每两个小时的整点",
        retry_label="下个整点复查",
        action=_enqueue_git_maintenance,
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=NOTE_MAINTENANCE_TASK_KEY,
        title="星图笔记每日整理",
        category="笔记",
        description="批量整理未删除笔记：根据内置规则和本地插件规则提升笔记隐私等级，保留更高等级。",
        schedule_label="每天 00:00",
        retry_label="失败后 10 分钟重试",
        action=enqueue_note_maintenance,
    ),
    BackgroundTaskSpec(
        key=CODEX_WEEKLY_QUOTA_TASK_KEY,
        title="Codex 每周余额记录",
        category="AI",
        description="每天零点通过本机 Codex app-server 读取每周使用限额，将剩余百分比作为当天初始额度记入星图日历，并替代当天的工作小时显示。",
        schedule_label=f"每天 {CODEX_WEEKLY_QUOTA_RUN_TIME}",
        retry_label="失败后 10 分钟重试",
        action=_enqueue_codex_weekly_quota_snapshot,
        manual_warning="读取当前 Codex 登录账户的限额元数据；发现额度重置时，由 code4102 向未来社微信分部群发送提醒。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=XIAOE_INCREMENTAL_UPDATE_TASK_KEY,
        title="小鹅通课程增量归档",
        category="考勤",
        description="每周按视频、音频、图文顺序检查小鹅通后台新增课程，并将新内容串行归档到本地资料库。",
        schedule_label=f"每周日 {XIAOE_INCREMENTAL_UPDATE_RUN_TIME}",
        retry_label="失败后 30 分钟重试",
        action=enqueue_xiaoe_incremental_update_job,
        manual_warning="会使用小鹅通后台登录态下载新增视频、音频和图文；已有全量任务未完成时跳过对应类别，全程不并行下载。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=PUBLIC_FRONTEND_DEPLOY_TASK_KEY,
        title="公网前端发布",
        category="部署",
        description=f"每 {PUBLIC_FRONTEND_DEPLOY_INTERVAL_MINUTES} 分钟检查前端源文件指纹，有变化才构建；只上传变化文件，校验后切换公网版本，最多保留当前和上一版。",
        schedule_label=f"每 {PUBLIC_FRONTEND_DEPLOY_INTERVAL_MINUTES} 分钟检查",
        retry_label="失败后 5 分钟重试",
        action=_enqueue_public_frontend_deploy,
        manual_warning="会构建前端并向 yun 增量上传变化文件，成功后切换版本、清理更早版本；失败保留当前公网版本。",
    ),
    BackgroundTaskSpec(
        key="codex_diary_yesterday_import",
        title="灵网任务日记",
        category="AI",
        description="每天按灵网个人分组和会话接替链，整理昨日各任务的进展。",
        schedule_label=f"每天 {CODEX_DIARY_RUN_TIME}",
        retry_label="失败后 10 分钟重试",
        action=_enqueue_codex_diary,
        manual_warning="调用日记模型整理昨日进展；日间预览会补齐，已完成的日报自动跳过。",
    ),
    BackgroundTaskSpec(
        key=RUANYF_WEEKLY_TASK_NAME,
        title="阮一峰周刊笔记",
        category="笔记",
        description="周五发布窗口轮询阮一峰科技爱好者周刊，发现新一期后复用现有周刊笔记模板写入星图笔记。",
        schedule_label=f"每周五 {RUANYF_WEEKLY_START_TIME}",
        retry_label="失败后 10 分钟重试",
        action=_enqueue_ruanyf_weekly_note,
        manual_warning="会访问 GitHub 上的 ruanyf/weekly 仓库；已写入过当前发布窗口的新一期会自动跳过。",
    ),
    BackgroundTaskSpec(
        key=RUANYF_WEEKLY_EXCERPT_BOOK_TASK_KEY,
        title="科技周刊摘抄入书",
        category="笔记",
        description="每周日凌晨扫描星图日记中的科技周刊摘抄，把书中尚缺的期数补入“我的科技周刊摘抄”；延期补写的旧期也会在后续扫描中补齐。",
        schedule_label=f"每周日 {RUANYF_WEEKLY_EXCERPT_BOOK_RUN_TIME}",
        retry_label="失败后 10 分钟重试",
        action=enqueue_ruanyf_weekly_excerpt_book_job,
        manual_warning="会读取星图日记并更新匹配的个人摘抄书；按期号去重，不会重复加入同一期。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=TIBO_X_ARCHIVE_TASK_KEY,
        title="Tibo X 消息摘录",
        category="图书馆",
        description="每小时从 X 原站公开主页增量采集 @thsottiaux 的消息，翻译后更新图书馆摘录；公开预览未覆盖已有归档时明确标记缺口，书内按时间倒序展示。",
        schedule_label="每小时检查",
        retry_label="失败后 10 分钟重试",
        action=enqueue_tibo_x_archive_job,
        manual_warning="会访问 X 原站公开主页；在线翻译失败时使用本机 AI 翻译，按消息 ID 去重更新专用摘录书。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key="attendance_summary_monthly_templates",
        title="考勤汇总模板",
        category="表格",
        description="手工补齐下月觉观、梵呗初阶；自动月末检查由独立考勤行为树负责。",
        schedule_label="独立考勤：月末 07:00",
        retry_label="失败后 10 分钟重试",
        action=_enqueue_attendance_summary,
    ),
    BackgroundTaskSpec(
        key=COURSE_COMPLETION_TASK_KEY,
        title="考勤课程自动收尾",
        category="考勤",
        description="每天扫描课程汇总页，只将结束日已过且统计已就绪的觉观、念住月课和梵呗课移动到已完成组。不处理禅宗/修道班、念住闯关或其他课程。",
        schedule_label=f"每天 {COURSE_COMPLETION_RUN_TIME}",
        retry_label="失败后 10 分钟重试",
        action=enqueue_attendance_course_completion_job,
        manual_warning="会修改工作簿 2 中到期的觉观、念住月课和梵呗汇总行；不处理禅宗/修道班、念住闯关或其他课程。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=FANXIU_WECHAT_BOSS_REMINDER_TASK_KEY,
        title="凡修魔狱封阵微信群提醒",
        category="凡修",
        description="每天在魔狱封阵前通过 CodeYun 微信 iLink 接入提醒三清道宗微信群。",
        schedule_label=f"每天 {FANXIU_WECHAT_BOSS_REMINDER_RUN_TIME}",
        retry_label="失败后下次调度重试",
        action=enqueue_fanxiu_wechat_boss_reminder,
        manual_warning="会通过已连接的微信 iLink 账号向三清道宗群发送 @所有人 提醒；需要配置接入账号和接收群。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=FANXIU_WECHAT_SHENGZU_REMINDER_TASK_KEY,
        title="凡修圣祖微信群提醒",
        category="凡修",
        description="每周在圣祖活动前通过本机考勤微信账号 code4102 提醒三清道宗微信群。",
        schedule_label=f"每周日 {FANXIU_WECHAT_SHENGZU_REMINDER_RUN_TIME}",
        retry_label="失败后下次调度重试",
        action=enqueue_fanxiu_wechat_shengzu_reminder,
        manual_warning="会通过考勤微信账号 code4102 向三清道宗群发送提醒；该账号须在线且本机进程发送 API 可用，失败不切换账号。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=MARKET_QUOTE_REFRESH_TASK_KEY,
        title="持仓行情刷新",
        category="股票",
        description="每小时通过免登录的东方财富公共行情刷新当前持仓现价，并写入本地行情缓存；页面打开时会额外按分钟刷新。",
        schedule_label="每小时刷新",
        retry_label="失败后下次调度重试",
        action=_enqueue_market_quote_refresh,
        manual_warning="会访问东方财富公共行情接口，仅刷新当前持仓现价缓存，不修改交易数据。",
    ),
    BackgroundTaskSpec(
        key=MARKET_INTRADAY_PERSIST_TASK_KEY,
        title="股票分时持久化",
        category="股票",
        description="每天收盘后审计股票量化分析标的最近交易日的 1 分钟分时缺口，按公开数据源可返回范围分批补齐并写入本地 market_intraday。",
        schedule_label=f"每天 {MARKET_INTRADAY_PERSIST_RUN_TIME}",
        retry_label="失败后 10 分钟重试",
        action=_enqueue_market_intraday_persist,
        manual_warning="会访问 AkShare/公开行情数据源并写入本地分时数据库；只保存行情，不修改交易数据。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=HK_CONNECT_MOMENTUM_REVIEW_TASK_KEY,
        title="港股通策略复盘",
        category="股票",
        description="每天港股收盘后刷新港股通大市值成交额动量策略快照，给出次日开盘买入或空仓建议；无信号也会写入复盘摘要。",
        schedule_label=f"每天 {HK_CONNECT_MOMENTUM_REVIEW_RUN_TIME}",
        retry_label="失败后 10 分钟重试",
        action=_enqueue_hk_connect_momentum_review,
        manual_warning="会访问东方财富和 AkShare 公共行情，刷新策略复盘缓存；只生成建议，不修改交易数据。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key="storage_analysis",
        title="存储清理",
        category="存储",
        description="按配置检查数据工作区总占用，超出上限时优先永久清理旧回收站资源。",
        schedule_label=f"每天 {STORAGE_ANALYSIS_RUN_TIME}",
        retry_label="无额外重试",
        action=_enqueue_storage_analysis,
    ),
    BackgroundTaskSpec(
        key=WECHAT_ARCHIVE_INCREMENTAL_SYNC_TASK_KEY,
        title="微信数据同步",
        category="微信",
        description="每 2 小时通过纯数据库通道同步本机微信新增消息和图片等资源，并按增量水位整理微信支付与聊天转账到 Freebill；不会操作微信 GUI，已有同步在队列中会自动跳过。",
        schedule_label="每 2 小时同步",
        retry_label="失败后 10 分钟重试",
        action=_enqueue_wechat_archive_incremental_sync,
        manual_warning="会只读复制本机微信数据库、解密快照并导出图片等资源；不会修改官方微信原始数据，也不会操作微信窗口。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=WECHAT_UNREAD_TASK_KEY,
        title='微信未读红点清理',
        category='微信',
        description='按机器人配置的主号分批点击未读会话，含公众号与折叠聊天；归档回读确认清理结果，未完成明确失败。',
        schedule_label=f'每天 {WECHAT_UNREAD_RUN_TIME}',
        retry_label='失败后 10 分钟重试',
        action=enqueue_unread_cleanup,
        manual_warning='会占用桌面逐个打开未读会话并标为已读，不发送消息。',
    ),
    BackgroundTaskSpec(
        key=WECHAT_MOMENTS_INCREMENTAL_SYNC_TASK_KEY,
        title="微信朋友圈增量归档",
        category="微信",
        description="每 6 小时只读同步并解密本机微信朋友圈数据库，按动态 ID 将正文、作者、时间、媒体索引、点赞和评论增量写入 CodeYun；已归档内容不会因好友后续改为三天可见而删除。",
        schedule_label="每 6 小时增量归档",
        retry_label="失败后 10 分钟重试",
        action=_enqueue_wechat_moments_incremental_sync,
        manual_warning="会读取你当前微信账号本来可见的朋友圈缓存，并把完整 XML 版本和可下载的图片预览保存到微信逆向数据目录；不会绕过可见性、修改微信数据或操作微信窗口。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=OBJECT_COMMIT_RETENTION_TASK_KEY,
        title="协作提交日志清理",
        category="协作",
        description="对象存储协作文档（导图）的提交日志：每个文档保留最近 2000 条与 30 天内的提交，更早的删除；文档引用变更记录始终保留。落后于清理线的客户端重连时改读完整快照。",
        schedule_label="每天 03:40",
        retry_label="失败后 30 分钟重试",
        action=_enqueue_object_commit_retention,
    ),
    BackgroundTaskSpec(
        key=SEALED_DOCS_CLEANUP_TASK_KEY,
        title="密件过期资源清理",
        category="本机维护",
        description="每 5 分钟删除过期、作废或历史已用取件码；密件没有仍有效的取件码时，同时删除正文和全部关联数据。成功兑换与作废最后一个有效码时会立即清理，不等待定时任务。",
        schedule_label=f"每 {SEALED_DOCS_CLEANUP_INTERVAL_MINUTES} 分钟检查",
        retry_label="失败后下次调度重试",
        action=_enqueue_sealed_docs_cleanup,
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=NOTE_SHEET_PAGE_SNAPSHOT_BACKFILL_TASK_KEY,
        title="星云表格快照补齐",
        category="表格",
        description="扫描历史普通分页表，为默认第一页生成轻量页面快照，避免首次打开大 JSON 表时再同步读取完整 document_json。",
        schedule_label="未配置自动触发",
        retry_label="失败后下次手动重试",
        action=_enqueue_note_sheet_page_snapshot_backfill,
        manual_warning="会读取历史普通分页表并写入 sheetpagesnapshot 缓存；跳过考勤表，不改原始表格数据。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=RIME_CONTEXT_REFRESH_TASK_KEY,
        title="Rime 预测索引刷新",
        category="输入法",
        description="按周期合并 Rime 输入历史和语料文章，重建上下文预测索引、运行时 TSV、热词表和英文学习词典。",
        schedule_label="每 6 小时刷新",
        retry_label="失败后 10 分钟重试",
        action=_enqueue_rime_context_refresh,
        manual_warning="会读写本机 Rime 用户目录中的上下文预测文件；不会启动或操作 Rime 程序。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=RIME_CONTEXT_LINT_TASK_KEY,
        title="Rime 语料质量检查",
        category="输入法",
        description="按周期扫描 Rime 输入历史和导入语料，生成错别字、重复片段、异常英文 token 等质量检查结果。",
        schedule_label="每天 03:20",
        retry_label="失败后 10 分钟重试",
        action=_enqueue_rime_context_lint,
        manual_warning="只读取本机 Rime 上下文预测语料并生成检查结果；不会启动或操作 Rime 程序。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=DP_BROWSER_TAB_CLEANUP_TASK_KEY,
        title="DP 浏览器重复标签页清理",
        category="自动化",
        description="每小时清理托管 DP 浏览器的所有域名重复页，每个域名保留一个；最近一小时有交互、焦点切换、导航或网络工作的页面，以及播放媒体和忙碌页面受到保护。首次观测等待一小时，关闭前再次复核。",
        schedule_label="每小时扫描",
        retry_label="失败后下次调度重试",
        action=_enqueue_dp_browser_tab_cleanup,
        manual_warning="只连接托管 DP 浏览器；登录验证页、最近一小时活动页和活动探测失败的页面不关闭。iframe 与浏览器内部页不参与域名去重。",
        default_visible=False,
    ),
    BackgroundTaskSpec(
        key=SKILLDEP_AUTO_FINALIZE_TASK_KEY,
        title="SkillDep 自动整理队列",
        category="自动化",
        description="每 30 分钟按 CodeHub 页面“待整理”（progress stage=organize）口径拉取 SkillDep 素材，每次只整理 1 个：有 finalizer 直接跑脚本，其余由固定原生文档流程整理，内容判断直接调用集中配置的 OpenAI API，不启动 agent；已有整理链在跑时跳过，单素材失败 3 次标记 needs_attention 并在 CodeHub 显示“整理卡住”。",
        schedule_label="每 30 分钟扫描",
        retry_label="失败后下次调度重试",
        action=_enqueue_skilldep_auto_finalize,
        manual_warning="会改写本机 SkillDep 素材包并向 CodeHub 登记 local finalization；accepted 素材不处理。",
    ),
    BackgroundTaskSpec(
        key=SKILLDEP_MAINTENANCE_TASK_KEY,
        title="SkillDep 半小时巡检",
        category="自动化",
        description="每半小时记录下载字节、正文判断和整理完成增量，补调度下载及整理队列；90 分钟无增量、达到重试上限的素材写入巡检结果，不重置访问限制与失败预算。",
        schedule_label="每小时 00、30 分",
        retry_label="下个半小时重试",
        action=_enqueue_skilldep_maintenance,
    ),
    BackgroundTaskSpec(
        key=SKILLDEP_DELIVERY_WATCH_TASK_KEY,
        title="SkillDep 交付半小时巡检",
        category="自动化",
        description="每半小时检查交付 Worker、ZIP 实际增长和官方客户端上传进度；中断后保留证据续跑，异常升级本机 Codex 维护。全部远端核验完成后自动关闭。",
        schedule_label="每30分钟巡检；调度器保活",
        retry_label="异常立即进入 Codex 维护",
        action=_enqueue_skilldep_delivery_watch,
        manual_warning="仅管理已冻结的交付批次；不改已验收原件，不重复提交结果不明的上传，不操作网盘全部开始或全部删除。",
    ),
    BackgroundTaskSpec(
        key=SKILLDEP_RESUME_TASK_KEY,
        title="SkillDep 续采队列",
        category="自动化",
        description="每 10 分钟按 CodeHub“下载中”（progress stage=downloading）口径续采首轮只取样本的 SkillDep 素材：同一站点同时只跑 1 个、沿用各爬虫原有请求间隔，不同站点并行（全局并发默认 8，见数据目录 skilldep-resume/config.json）；有 listing_crawl 配置的去掉样本上限续跑，没有续采爬虫的标记待研发，不启动 agent，需登录/付费/验证码的登记 failed；单素材上限 20GB，站点熔断中跳过；无存活进程的 downloading 登记改为 partial/failed。",
        schedule_label="每 10 分钟调度",
        retry_label="失败后下次调度重试",
        action=_enqueue_skilldep_resume,
        manual_warning="会启动后台爬虫进程并向 CodeHub 登记 acquisition；完成后由 SkillDep 自动整理队列接手。",
    ),
    BackgroundTaskSpec(
        key=REFERENCE_ENRICH_TASK_KEY,
        title="论文参考文献摘要补全",
        category="论文",
        description="每小时扫描论文库中缺少摘要或中文译文的参考文献，重复引用先去重，每次最多查询 48 篇；按已有 arXiv/DOI、原文网页/PDF、Semantic Scholar、OpenAlex、Crossref 的顺序核对，严格校验题名、年份和第一作者，结果持久缓存并原子写回；人工内容不覆盖。",
        schedule_label="每小时检查，每次最多查询 48 篇",
        retry_label="失败或服务限流后 30 分钟重试",
        action=enrich_references_once,
    ),
)


BACKGROUND_TASK_SPECS += tuple(
    spec for specs in plugin_values("background_task_specs") for spec in specs
)


def get_background_task_spec(task_key: str) -> BackgroundTaskSpec | None:
    normalized = task_key.strip()
    return next((spec for spec in BACKGROUND_TASK_SPECS if spec.key == normalized), None)


def _task_ai_escalation_threshold(policy: dict[str, Any] | None) -> int | None:
    escalation = (policy or {}).get("escalation") or {}
    if str(escalation.get("type") or "").lower() != "codex":
        return None
    try:
        threshold = int(escalation.get("after_consecutive_failures") or 0)
    except (TypeError, ValueError):
        return None
    return threshold if threshold > 0 else None


def _background_task_failure_states(runner: BehaviorTreeRunner) -> dict[str, dict[str, Any]]:
    blackboard = runner.state.setdefault("blackboard", {})
    states = blackboard.get(BACKGROUND_TASK_FAILURE_STATE_KEY)
    if not isinstance(states, dict):
        states = {}
        blackboard[BACKGROUND_TASK_FAILURE_STATE_KEY] = states
    return states


def _background_task_failure_state(
    runner: BehaviorTreeRunner,
    task_key: str,
    *,
    create: bool = False,
) -> dict[str, Any] | None:
    states = _background_task_failure_states(runner)
    state = states.get(task_key)
    if isinstance(state, dict):
        return state
    if not create:
        return None
    state = {}
    states[task_key] = state
    return state


def _clear_background_task_failure_state(runner: BehaviorTreeRunner, task_key: str) -> bool:
    states = _background_task_failure_states(runner)
    if task_key not in states:
        return False
    states.pop(task_key, None)
    return True


def _build_background_task_escalation_request(
    *,
    spec: BackgroundTaskSpec,
    failure_state: dict[str, Any],
    state_path: Path | None,
) -> CodexEscalationRequest:
    failures = tuple(
        f"{item.get('failed_at')}: {item.get('error')}"
        for item in failure_state.get("recent_failures") or []
        if isinstance(item, dict)
    )
    evidence = [
        f"工程任务：{spec.key}（{spec.title}）",
        f"调度：{spec.schedule_label}；{spec.retry_label}",
        *failures,
    ]
    if state_path is not None:
        evidence.extend(
            (
                f"Scheduler 状态：{state_path}",
                f"Scheduler 日志：{state_path.with_name('background_tasks.log')}",
            )
        )
    return CodexEscalationRequest(
        business=('fanxiu' if ('fanxiu' in spec.key or '凡修' in spec.title) else
                  'attendance' if ('attendance' in spec.key or '考勤' in spec.title) else ''),
        mode='maintenance',
        title=f"工程任务连续失败：{spec.title}",
        problem=(
            f"CodeYun 工程任务 {spec.key} 已连续失败 "
            f"{int(failure_state.get('consecutive_failures') or 0)} 次，达到 AI 升级阈值。"
            "机械重试已经熔断，当前任务不会在 Agent 研究期间再次执行。"
        ),
        objective=(
            "研究并修复导致该工程任务连续失败的真实根因，把新认知收敛回正式代码、"
            "契约和测试，使任务恢复为不依赖 AI 的确定性工程能力。"
        ),
        suggested_focus=(
            "先读取 Scheduler 状态、最近三次失败和任务公共入口",
            "从最早可证伪边界复现，不用整单反复重跑代替诊断",
            "区分调用错误、实现缺陷、外部页面或环境变化",
        ),
        evidence=tuple(evidence),
        attempted_actions=(
            f"工程调度已按正式入口连续执行 {int(failure_state.get('consecutive_failures') or 0)} 次",
            "每次失败均由既有恢复策略重新调度，但错误仍未消失",
        ),
        recovery_instructions=(
            f"修复后运行聚焦测试，并通过任务 {spec.key} 的正式工程入口完成真实验证。"
            "如运行中的 CodeYun 需要重载才能使用新代码，应完成重载和状态恢复。"
            "本 Agent 正常结束后 Scheduler 会自动解除本次熔断并再执行一次工程入口；"
            "不要恢复失败 attempt 的中间状态。"
        ),
        completion_criteria=(
            "连续失败的真实根因已经定位并修复",
            "修复进入正式代码、配置或明确的外部条件处理，不留下提示词旁路",
            "聚焦测试和正式工程入口验证均通过",
            "同类输入再次出现时不需要 Agent 重新研究",
        ),
        constraints=(
            "保留现有第一现场、日志和状态文件，不先清理或覆盖证据",
            "控制权不扩大原任务的外部副作用和用户授权边界",
            "只修改与根因及其工程化收敛直接相关的范围",
        ),
    )


class BackgroundTaskRunner:
    def __init__(self) -> None:
        scheduler_dir = get_settings().data_dir / "scheduler"
        self.state_path = scheduler_dir / "background_tasks.state.json"
        self.log_path = scheduler_dir / "background_tasks.log"
        self.lock_path = scheduler_dir / "background_tasks.lock"
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._runner: _StoppableBehaviorTreeRunner | None = None
        self._last_error: str | None = None

    def start(self) -> None:
        if get_settings().is_test:
            return
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._wake_event.clear()
            self._thread = threading.Thread(target=self._run_thread, name="codeyun-background-task-runner", daemon=True)
            self._thread.start()

    def shutdown(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=5)

    def is_running(self) -> bool:
        thread = self._thread
        return bool(thread and thread.is_alive() and not self._stop_event.is_set())

    def _run_thread(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        runner = None
        lock = FileLock(str(self.lock_path))
        try:
            with lock.acquire(timeout=0):
                runner = self.build_runner()
                with self._lock:
                    self._runner = runner
                    self._last_error = None
                recovery_delay = 5
                while not self._stop_event.is_set():
                    try:
                        status = runner.run_once()
                    except Exception as exc:
                        self._last_error = str(exc)
                        # 保留运行器及内存中的重试状态。过去每 5 秒重建会反复
                        # 注册日志输出，并使未处理异常不断重复执行、放大日志。
                        # 此处仅为未被任务 Retry 接管的异常兜底，最长等 5 分钟；
                        # 任务正常返回后恢复初始等待，停止信号可立即中断等待。
                        self._stop_event.wait(recovery_delay)
                        recovery_delay = min(recovery_delay * 2, 300)
                        continue
                    recovery_delay = 5
                    self._last_error = None
                    if status != Status.RUNNING:
                        self._stop_event.wait(1)
        except Timeout:
            self._last_error = f"后台任务行为树已在运行：{self.lock_path}"
        except Exception as exc:  # pragma: no cover - runner must not crash app startup.
            self._last_error = str(exc)
        finally:
            if runner is not None:
                runner.close()
            with self._lock:
                self._runner = None

    def build_runner(self, *, trace: int = 1) -> _StoppableBehaviorTreeRunner:
        runner = _StoppableBehaviorTreeRunner(
            self.build_tree(),
            self.state_path,
            trace=trace,
            log_path=self.log_path,
            log_retention_days=90,
            stop_event=self._stop_event,
            wake_event=self._wake_event,
        )
        self._ensure_schedule_state_version(runner)
        return runner

    def _ensure_schedule_state_version(self, runner: BehaviorTreeRunner) -> None:
        blackboard = runner.state.setdefault("blackboard", {})
        # Retired automatic schedules must not reuse persisted due times.
        retired = {spec.key for spec in BACKGROUND_TASK_SPECS
                   if _effective_background_task_schedule_policy(spec.key) is None}
        changed = False
        for path, state in runner.state.setdefault("nodes", {}).items():
            if isinstance(state, dict) and any(_path_matches_task(path, key) for key in retired):
                changed = state.pop("next_run_at", None) is not None or changed
        if changed:
            runner.save_state()
        if blackboard.get("schedule_version") == BACKGROUND_TASK_SCHEDULE_STATE_VERSION:
            return
        nodes = runner.state.setdefault("nodes", {})
        active_task_keys = {spec.key for spec in BACKGROUND_TASK_SPECS}
        for path, state in list(nodes.items()):
            if path.startswith("Root/MemorySelector/") and not any(
                _path_matches_task(path, task_key) for task_key in active_task_keys
            ):
                nodes.pop(path, None)
                continue
            if not isinstance(state, dict) or "next_run_at" not in state:
                continue
            if any(_path_matches_task(path, task_key) for task_key in SCHEDULE_VERSIONED_TASK_KEYS):
                state.pop("next_run_at", None)
        blackboard["schedule_version"] = BACKGROUND_TASK_SCHEDULE_STATE_VERSION
        runner.save_state()

    def build_tree(self) -> Root:
        def scheduled(spec: BackgroundTaskSpec) -> DynamicTime:
            return self._build_scheduled_task(spec)

        return Root(
            MemorySelector(
                *(scheduled(spec) for spec in BACKGROUND_TASK_SPECS),
                Sequence(
                    Action(self._record_idle_summary),
                    IdleUntilNextWake(ratio=0.8, min_seconds=1, max_seconds=300),
                ),
            )
        )

    def _build_scheduled_task(self, spec: BackgroundTaskSpec) -> DynamicTime:
        task_key = spec.key

        def default_next_time(runner: BehaviorTreeRunner):
            policy = _effective_background_task_schedule_policy(task_key)
            return compute_next_trigger_at(policy, base_time=runner.now())

        node = DynamicTime(
            Action(self._run_task_if_enabled, task_key),
            label=task_key,
            persist=True,
            default_next_time=default_next_time,
            enabled=_is_task_enabled(task_key) and _effective_background_task_schedule_policy(task_key) is not None,
        )
        retry_policy = ((_effective_background_task_schedule_policy(task_key) or {}).get("outcome") or {}).get("on_failure") or {}
        if spec.retry_time is None and str(retry_policy.get("type") or "").lower() == "retry_after":
            minutes = int(retry_policy.get("minutes") or max(1, round(int(retry_policy.get("seconds") or 600) / 60)))
            node.retry(minutes=minutes)
        return node

    def _run_task_if_enabled(self, ctx, task_key: str):
        if not _is_task_enabled(task_key):
            return
        spec = get_background_task_spec(task_key)
        if spec is None:
            return
        policy = _effective_background_task_schedule_policy(task_key, enabled=True)
        if spec.start_time is not None:
            now = ctx.now()
            allowed_at = spec.start_time(now)
            if allowed_at > now:
                return NextWake(allowed_at)
        escalation_threshold = _task_ai_escalation_threshold(policy)
        failure_state = _background_task_failure_state(ctx.runner, task_key)
        dispatch_payload = (failure_state or {}).get("dispatch")
        if escalation_threshold and isinstance(dispatch_payload, dict):
            dispatch_id = str(dispatch_payload.get("dispatch_id") or "").strip()
            if dispatch_id:
                try:
                    dispatch_status = inspect_codex_dispatch(dispatch_id)
                except Exception as exc:
                    failure_state["agent_status"] = "inspect_failed"
                    failure_state["agent_error"] = f"{type(exc).__name__}: {exc}"
                    return NextWake(
                        ctx.now() + dt.timedelta(seconds=BACKGROUND_TASK_AI_ESCALATION_POLL_SECONDS)
                    )
                failure_state["agent_status"] = dispatch_status.status
                failure_state["agent_thread_id"] = dispatch_status.thread_id
                failure_state["agent_url"] = dispatch_status.codex_url
                failure_state["agent_last_message"] = dispatch_status.last_message
                failure_state["agent_error"] = dispatch_status.error
                if dispatch_status.status in {"starting", "running"}:
                    return NextWake(
                        ctx.now() + dt.timedelta(seconds=BACKGROUND_TASK_AI_ESCALATION_POLL_SECONDS)
                    )
                if dispatch_status.status == "failed":
                    failure_state["status"] = "agent_failed"
                    return NextWake(ctx.now() + dt.timedelta(minutes=10))
                failure_state["status"] = "verifying_engineering_path"
                failure_state["consecutive_failures"] = 0
                failure_state["last_dispatch"] = failure_state.pop("dispatch")

        # Persist the execution receipt, not a running generator. Waiting for a
        # worker must release MemorySelector so unrelated jobs can be dispatched.
        pending = ctx.runner.state.setdefault("blackboard", {}).setdefault("background_task_pending_runs", {})
        try:
            queue_task_id = pending.get(task_key)
            if not queue_task_id:
                action_result = spec.action()
                queue_task_id = _queue_task_id_from_action_result(action_result)
                run_result = action_result
                if queue_task_id:
                    pending[task_key] = queue_task_id
                    ctx.runner.state["blackboard"].setdefault("background_task_last_runs", {})[task_key] = queue_task_id
            if queue_task_id:
                run_result = self._wait_for_queue_task(ctx, queue_task_id)
                if isinstance(run_result, NextWake):
                    ctx.next_run_at = run_result.run_at
                    return Status.SKIP  # Scan later jobs even when this poll is due every tick.
                pending.pop(task_key, None)
        except Exception as exc:
            pending.pop(task_key, None)
            if spec.retry_time is not None:
                # Preserve the failed attempt; only the next absolute time is delegated.
                next_run = spec.retry_time(ctx.now())
                ctx.next_run_at = next_run
                print(f"Background task {task_key} failed; next run {next_run}: {exc}")
                return Status.FAILURE
            if not escalation_threshold:
                print(f"Background task {task_key} failed: {exc}")
                retry = ((policy or {}).get('outcome') or {}).get('on_failure') or {}
                if retry.get('type') != 'retry_after':
                    next_run = compute_next_trigger_at(policy, base_time=ctx.now())
                    if next_run is not None:
                        # No retry policy means the next regular trigger. An
                        # uncaught exception otherwise uses the runner's short
                        # error recovery interval and repeatedly opens browsers.
                        ctx.next_run_at = next_run
                        return Status.FAILURE
                # An explicitly configured Retry node handles exceptions.
                raise
            failure_state = _background_task_failure_state(ctx.runner, task_key, create=True)
            failure_count = int(failure_state.get("consecutive_failures") or 0) + 1
            failure_state["consecutive_failures"] = failure_count
            failure_state["status"] = "retrying" if failure_count < escalation_threshold else "escalating"
            recent_failures = [
                dict(item)
                for item in failure_state.get("recent_failures") or []
                if isinstance(item, dict)
            ]
            recent_failures.append(
                {
                    "failed_at": ctx.now().isoformat(),
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            failure_state["recent_failures"] = recent_failures[-escalation_threshold:]
            if failure_count < escalation_threshold:
                print(f"Background task {task_key} failed (attempt {failure_count}/{escalation_threshold}): {exc}")
                raise
            request = _build_background_task_escalation_request(
                spec=spec,
                failure_state=failure_state,
                state_path=Path(ctx.runner.state_path) if ctx.runner.state_path is not None else None,
            )
            try:
                dispatch: CodexDispatch = escalate_to_codex(request)
            except Exception as dispatch_exc:
                failure_state["status"] = "dispatch_failed"
                failure_state["dispatch_error"] = f"{type(dispatch_exc).__name__}: {dispatch_exc}"
                print(f"Background task {task_key} escalation failed: {dispatch_exc}")
                raise
            failure_state["status"] = "agent_running"
            failure_state["dispatch"] = dispatch.model_dump()
            failure_state.pop("dispatch_error", None)
            return NextWake(
                ctx.now() + dt.timedelta(seconds=BACKGROUND_TASK_AI_ESCALATION_POLL_SECONDS)
            )

        if escalation_threshold:
            _clear_background_task_failure_state(ctx.runner, task_key)
        next_run_at = _next_run_at_from_action_result(run_result)
        if next_run_at is not None:
            return NextWake(next_run_at)
        next_run_at = compute_next_trigger_at(policy, base_time=ctx.now())
        if next_run_at is not None:
            return NextWake(next_run_at)
        # A manual/retired schedule is consumed once. DynamicTime otherwise
        # retains its old due time and repeatedly runs the same successful job.
        set_background_task_enabled(task_key, False)
        set_background_task_next_run_at(task_key, None)
        refresh_background_task_schedule_states(task_key)

    def _wait_for_queue_task(self, ctx, queue_task_id: str):
        queue_task = _find_queue_task_by_id(background_task_queue.snapshot(), queue_task_id)
        if queue_task is None:
            raise RuntimeError(f"后台队列任务丢失：{queue_task_id}")
        status = str(queue_task.get("status") or "")
        if status in {"pending", "running"}:
            return NextWake(ctx.now() + dt.timedelta(seconds=BACKGROUND_QUEUE_POLL_SECONDS))
        if status == "completed":
            return queue_task.get("result")
        error_message = queue_task.get("error_message") or f"后台队列任务失败：{queue_task_id}"
        raise RuntimeError(str(error_message))

    def _record_idle_summary(self) -> None:
        return None

    def refresh_enabled_states(self, task_key: str | None = None) -> None:
        with self._lock:
            runner = self._runner
            if runner is not None:
                _sync_runner_enabled_states(runner, task_key=task_key)
                self.reset_task(task_key) if task_key else None
            self._wake_event.set()

    def snapshot(self) -> dict[str, Any]:
        runner = self._runner or self.build_runner(trace=0)
        enabled_by_key = _build_enabled_by_key()
        _sync_runner_enabled_states(runner, enabled_by_key=enabled_by_key)
        next_wake = runner.next_wake()
        node_states = runner.state.get("nodes", {}) if isinstance(runner.state, dict) else {}
        failure_states = _background_task_failure_states(runner)
        last_runs = runner.state.get("blackboard", {}).get("background_task_last_runs", {})
        queue = background_task_queue.snapshot()
        tasks: dict[str, dict[str, Any]] = {}
        for spec in BACKGROUND_TASK_SPECS:
            if _is_task_deleted(spec.key):
                continue
            enabled = bool(enabled_by_key.get(spec.key))
            tasks[spec.key] = _background_task_schedule_status(
                spec,
                node_states,
                enabled=enabled,
                failure_state=failure_states.get(spec.key),
            )
            receipt = last_runs.get(spec.key)
            if receipt:
                latest_run = _find_queue_task_by_id(queue, receipt)
                tasks[spec.key]["latest_run"] = latest_run
                tasks[spec.key]["active"] = bool(latest_run and latest_run.get("status") in {"pending", "running"})

        return {
            "runner_running": self.is_running(),
            "next_wake_at": _format_datetime(next_wake),
            "state_path": str(self.state_path),
            "log_path": str(self.log_path),
            "last_error": self._last_error,
            "tasks": tasks,
        }

    def reset_task(self, task_key: str) -> bool:
        runner = self._runner or self.build_runner(trace=0)
        changed = _clear_background_task_failure_state(runner, task_key)
        nodes = runner.state.setdefault("nodes", {})
        for path, state in list(nodes.items()):
            if not isinstance(state, dict):
                continue
            if _path_matches_task(path, task_key) and "next_run_at" in state:
                state.pop("next_run_at", None)
                changed = True
        if changed:
            runner.save_state()
        return changed

    def set_task_next_run_at(self, task_key: str, next_run_at: Any) -> str | None:
        runner = self._runner or self.build_runner(trace=0)
        formatted = _format_datetime(_parse_datetime(next_run_at))
        nodes = runner.state.setdefault("nodes", {})
        changed = False
        matched = False
        for path, state in list(nodes.items()):
            if not isinstance(state, dict) or not _path_matches_task(path, task_key):
                continue
            matched = True
            if formatted:
                state["next_run_at"] = formatted
            else:
                state.pop("next_run_at", None)
            changed = True

        if not matched:
            state = nodes.setdefault(f"Root/MemorySelector/{task_key}", {})
            if formatted:
                state["next_run_at"] = formatted
            else:
                state.pop("next_run_at", None)
            changed = True

        if changed:
            runner.save_state()
        with self._lock:
            self._wake_event.set()
        return formatted


def _format_datetime(value: dt.datetime | None) -> str | None:
    if value is None:
        return None
    return value.replace(microsecond=0).isoformat()


def _parse_datetime(value: Any) -> dt.datetime | None:
    if not value:
        return None
    if isinstance(value, dt.datetime):
        return value.replace(microsecond=0)
    try:
        return dt.datetime.fromisoformat(str(value)).replace(microsecond=0)
    except ValueError:
        try:
            return dt.datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None


def _queue_task_id_from_action_result(value: Any) -> str | None:
    if isinstance(value, str):
        return value or None
    if isinstance(value, dict):
        queue_task_id = value.get("queue_task_id") or value.get("task_id")
        return str(queue_task_id) if queue_task_id else None
    return None


def _next_run_at_from_action_result(value: Any) -> dt.datetime | None:
    if isinstance(value, dict):
        return _parse_datetime(value.get("next_run_at") or value.get("next_trigger_at"))
    return _parse_datetime(getattr(value, "next_run_at", None))


def _path_matches_task(path: str, task_key: str) -> bool:
    return any(part == task_key or part.startswith(f"{task_key}[") for part in str(path).split("/"))


def _iter_tree_nodes(node: Any):
    yield node
    for child in getattr(node, "children", []) or []:
        yield from _iter_tree_nodes(child)


def _build_enabled_by_key() -> dict[str, bool]:
    return {spec.key: _is_task_enabled(spec.key) and _effective_background_task_schedule_policy(spec.key) is not None
            for spec in BACKGROUND_TASK_SPECS if not _is_task_deleted(spec.key)}


def _sync_runner_enabled_states(
    runner: BehaviorTreeRunner,
    *,
    task_key: str | None = None,
    enabled_by_key: dict[str, bool] | None = None,
) -> None:
    enabled_by_key = dict(enabled_by_key or _build_enabled_by_key())
    task_keys = [task_key] if task_key else list(enabled_by_key)
    for node in _iter_tree_nodes(runner.root):
        if not hasattr(node, "enabled"):
            continue
        for key in task_keys:
            if _path_matches_task(getattr(node, "path", ""), key):
                setattr(node, "enabled", bool(enabled_by_key.get(key)))
                break


def _find_task_next_run(node_states: dict[str, Any], task_key: str) -> dt.datetime | None:
    values: list[dt.datetime] = []
    for path, state in node_states.items():
        if not isinstance(state, dict) or not _path_matches_task(path, task_key):
            continue
        parsed = _parse_datetime(state.get("next_run_at"))
        if parsed is not None:
            values.append(parsed)
    return min(values) if values else None


def _background_task_schedule_status(
    spec: BackgroundTaskSpec,
    node_states: dict[str, Any],
    *,
    enabled: bool,
    failure_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    policy = _effective_background_task_schedule_policy(spec.key, enabled=enabled)
    return {
        "next_run_at": _format_datetime(_find_task_next_run(node_states, spec.key)) if enabled else None,
        "enabled": enabled,
        "schedule_policy": policy,
        "schedule_label": schedule_policy_label(policy) or spec.schedule_label,
        "retry_label": spec.retry_label,
        "ai_escalation": dict(failure_state) if isinstance(failure_state, dict) else None,
    }


def _find_queue_task_by_id(queue: dict[str, Any], queue_task_id: str) -> dict[str, Any] | None:
    normalized_id = str(queue_task_id or "").strip()
    if not normalized_id:
        return None

    running = queue.get("running")
    if isinstance(running, dict) and running.get("id") == normalized_id:
        return running

    for section in ("pending", "recent"):
        for item in queue.get(section) or []:
            if isinstance(item, dict) and item.get("id") == normalized_id:
                return item

    from backend.core.jobs.local_runtime import get_local_job_run

    local_run = get_local_job_run(normalized_id)
    if local_run is not None:
        status_map = {
            "queued": "pending",
            "running": "running",
            "succeeded": "completed",
            "failed": "failed",
            "cancelled": "failed",
            "interrupted": "failed",
        }
        return {
            "id": local_run.id,
            "name": local_run.job_type,
            "status": status_map.get(local_run.status, local_run.status),
            "queued_at": local_run.queued_at,
            "started_at": local_run.started_at,
            "finished_at": local_run.finished_at,
            "error_message": local_run.error_message,
            "metadata": {"resource_lock": local_run.resource_key},
            "resource_lock": local_run.resource_key,
            "result": local_run.result_json or {},
        }

    return None


background_task_runner = BackgroundTaskRunner()


def init_background_task_runner() -> None:
    background_task_runner.start()


def shutdown_background_task_runner() -> None:
    background_task_runner.shutdown()


def get_background_task_runner_snapshot() -> dict[str, Any]:
    return background_task_runner.snapshot()


def refresh_background_task_schedule_states(task_key: str | None = None) -> None:
    background_task_runner.refresh_enabled_states(task_key)


def reset_background_task_schedule(task_key: str) -> bool:
    return background_task_runner.reset_task(task_key)


def set_background_task_next_run_at(task_key: str, next_run_at: Any) -> str | None:
    return background_task_runner.set_task_next_run_at(task_key, next_run_at)


def is_background_task_deleted(task_key: str) -> bool:
    return _is_task_deleted(task_key)


