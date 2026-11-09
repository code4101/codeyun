import json
import pytest
from backend.core.baidu_netdisk.directory_operations import DirectoryOperationStore


@pytest.mark.parametrize('change,allowed', [({}, True),
    ({'provider': {'status': 'blocked', 'reason': 'browser_lock_busy', 'steps': [{'status': 'submitted'}]}}, False),
    ({'provider': {'status': 'exception', 'steps': []}}, False),
    ({'target_id': '123'}, False), ({'last_check': {'reason': 'readback_blocked'}}, False)])
def test_retry_requires_absence_and_zero_action_refusal(tmp_path, monkeypatch, change, allowed):
    store = DirectoryOperationStore(tmp_path)
    record = {'operation_id': 'test-op', 'phase': 'submitted', 'intent': {'path': '/x'}, 'target_id': None,
              'provider': {'status': 'blocked', 'reason': 'browser_lock_busy', 'steps': []},
              'last_check': {'reason': 'target_missing'}, **change}
    path = tmp_path/'operations/test-op.json'
    path.parent.mkdir()
    path.write_text(json.dumps(record))
    calls = []
    monkeypatch.setattr(store, '_run_claimed', lambda *a: calls.append(a) or {'status': 'completed'})
    result = store.retry_not_submitted('test-op')
    assert bool(calls) == allowed
    if allowed:
        assert result['status'] == 'completed'
        assert json.loads(path.read_text())['refused_attempts'][0]['provider'] == record['provider']
        assert store.retry_not_submitted('test-op')['reason'] == 'not_proven_unsubmitted'
    else:
        assert result['reason'] == 'not_proven_unsubmitted'
        assert json.loads(path.read_text()) == record
