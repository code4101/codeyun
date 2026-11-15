"""Native QuestData ordering captured from GetRealTask/GetSortValue."""
import pytest

from backend.core.fanxiu.activity.beast_abyss_task_state import first_beast_task


def test_claimable_rows_precede_pending_and_claimed_rows():
    configs = [{'id': n, 'sort': n, 'name': f'row{n}'} for n in range(1, 4)]
    states = [dict(task_id=1, claimed=False, claimable=False),
              dict(task_id=2, claimed=True, claimable=False),
              dict(task_id=3, claimed=False, claimable=True)]
    assert first_beast_task(configs, states)['task_id'] == 3
    states[2] = dict(task_id=3, claimed=True, claimable=False)
    assert first_beast_task(configs, states)['task_id'] == 1
    with pytest.raises(RuntimeError, match='不完整'):
        first_beast_task(configs, states[:-1])
