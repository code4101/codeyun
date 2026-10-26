"""Atomic acknowledgement of one item claim; no simulated game flow."""
import pytest

from backend.core.fanxiu.data_annotation.tasks.xianyuan_gift_gui import verify_single_npc_reward_delta


def test_waiting_is_not_acknowledged():
    assert verify_single_npc_reward_delta({4777: 2, 4778: 1}, {4777: 2, 4778: 1}) is False


def test_only_selected_pending_key_can_become_claimed():
    assert verify_single_npc_reward_delta({4777: 2, 4778: 1}, {4777: 2, 4778: 2}) is True


@pytest.mark.parametrize('current', [
    {4777: 2}, {4777: 2, 4778: 2, 9999: 2},
    {4777: 0, 4778: 1}, {4777: 2, 4778: 0},
    {4777: 1, 4778: 2},
])
def test_unrelated_or_incomplete_changes_fail_closed(current):
    with pytest.raises(RuntimeError):
        verify_single_npc_reward_delta({4777: 2, 4778: 1}, current)
