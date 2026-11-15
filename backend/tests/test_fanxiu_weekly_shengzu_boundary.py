"""Clock and same-period completion evidence; no simulated game flow."""
from datetime import datetime

import pytest

from backend.core.fanxiu.data_annotation.tasks.weekly_shengzu import (
    _weekly_shengzu_in_window, weekly_shengzu_boss_is_finished,
)


@pytest.mark.parametrize("hour,minute,allowed", [(19, 59, False), (20, 0, True),
                                                (20, 10, True), (20, 31, False)])
def test_real_activity_window_allows_recovery(hour, minute, allowed):
    assert _weekly_shengzu_in_window(datetime(2026, 11, 15, hour, minute)) is allowed


@pytest.mark.parametrize("patch,finished", [({}, True), ({"hp": 1}, False),
                                          ({"complete": False}, False),
                                          ({"next_refresh_epoch_ms": 0}, False)])
def test_dead_cache_needs_current_period_and_complete_native_evidence(patch, finished):
    snapshot = {"complete": True, "is_big_boss": True, "is_dead": True, "hp": 0,
                "next_refresh_epoch_ms": int(datetime(2026, 11, 22, 20).timestamp() * 1000)}
    assert weekly_shengzu_boss_is_finished({**snapshot, **patch}, datetime(2026, 11, 15, 20, 17)) is finished
