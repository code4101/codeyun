"""祈愿周日收尾的时间与完成凭证纯契约，不模拟游戏操作。"""
from datetime import datetime

import pytest

from backend.core.fanxiu.data_annotation.tasks.prayer_sunday_closeout import (
    next_prayer_closeout_time,
    prayer_closeout_window_open,
)


@pytest.mark.parametrize("moment,expected", [
    ("2026-10-03 23:00:00", "2026-10-04 23:00:00"),
    ("2026-10-04 00:00:00", "2026-10-04 23:00:00"),
    ("2026-10-04 22:59:59", "2026-10-04 23:00:00"),
    ("2026-10-04 23:00:00", "2026-10-11 23:00:00"),
    ("2026-10-04 23:59:59", "2026-10-11 23:00:00"),
    ("2026-10-05 00:00:00", "2026-10-11 23:00:00"),
])
def test_next_daily_and_sunday_closeout_trigger(moment, expected):
    assert next_prayer_closeout_time(datetime.fromisoformat(moment)) == expected


@pytest.mark.parametrize("moment,expected", [
    ("2026-11-10T11:42:42+08:00", False),  # Delayed prior-week dispatch.
    ("2026-11-15T14:59:59+00:00", False),
    ("2026-11-15T15:00:00+00:00", True),
    ("2026-11-15T15:59:59+00:00", True),
    ("2026-11-15T16:00:00+00:00", False),
])
def test_closeout_only_runs_in_last_hour_of_actual_shanghai_week(moment, expected):
    assert prayer_closeout_window_open(datetime.fromisoformat(moment)) is expected


def test_stale_weekly_dispatch_reschedules_without_running_daily_prayer(monkeypatch):
    from backend.core.fanxiu.data_annotation import default_jobs
    from backend.core.fanxiu.data_annotation.jobs import get_fanxiu_data_annotation_task_cell_definition

    class TuesdayClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 11, 10, 11, 42, 42, tzinfo=tz)

    class ScheduleOnly:
        def _persist_scheduler_task_next_time(self, task_id, next_time):
            self.scheduled = (task_id, next_time)

    monkeypatch.setattr(default_jobs, "datetime", TuesdayClock)
    default_jobs.register_fanxiu_default_jobs()
    handler = get_fanxiu_data_annotation_task_cell_definition("daily_prayer_closeout").handler
    runner = ScheduleOnly()
    with pytest.raises(StopIteration) as ended:
        next(handler(runner, {}, {"prayer_box_closeout_enabled": True}, None))
    assert ended.value.value["outcome"] == "outside_window"
    assert ended.value.value["opened_count"] == 0
    assert runner.scheduled == ("daily-prayer-closeout", "2026-11-15 23:00:00")


def test_independent_closeout_registered_and_daily_prayer_remains_internal():
    from backend.core.fanxiu.data_annotation.default_jobs import register_fanxiu_default_jobs
    from backend.core.fanxiu.data_annotation.jobs import get_fanxiu_data_annotation_task_cell_definition
    from backend.core.fanxiu.data_annotation.kernel_scheduler_defaults import default_kernel_scheduler_tasks
    register_fanxiu_default_jobs()
    task = next(t for t in default_kernel_scheduler_tasks(datetime(2026, 10, 4, 16))
                if t['id'] == 'daily-prayer-closeout')
    assert task['next_time'] == '2026-10-04 23:00:00'
    assert task['label'] == '日常_祈愿周日收尾'
    assert get_fanxiu_data_annotation_task_cell_definition('daily_prayer_closeout').scheduler_supported
    assert not get_fanxiu_data_annotation_task_cell_definition('prayer_update').scheduler_supported
