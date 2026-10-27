import io
import json

import pytest

from backend.core.task_pool import cli
from backend.core.task_pool.attempt_state import AttemptFenced


def run(tmp_path, *args, record, manifest=None):
    path = tmp_path / 'manifest.json'
    path.write_text(json.dumps(manifest or {'taskId': 't1', 'attempt': 2, 'nonce': 'SECRET-NONCE'}), encoding='utf-8')
    out = io.StringIO()
    code = cli.main(['checkpoint', '--manifest', str(path), *args], record=record, out=out)
    text = out.getvalue()
    assert 'SECRET-NONCE' not in text
    return code, json.loads(text)


def standing(allowed=True, **kw):
    return {'operationId': 'op1', 'kind': 'external', 'state': 'intent', 'allowed': allowed, 'appended': allowed,
            'pending': True, **kw}


def test_delegates_to_public_record_checkpoint_with_evidence(tmp_path):
    calls = []
    (tmp_path / 'ev.txt').write_text('回执 #42', encoding='utf-8')

    def record(*args, **kw):
        calls.append((args, kw))
        return standing(state='succeeded', pending=False)
    code, payload = run(tmp_path, '--operation-id', 'op1', '--kind', 'external', '--phase', 'receipt',
                        '--status', 'succeeded', '--evidence-file', str(tmp_path / 'ev.txt'), record=record)
    assert code == 0 and payload['ok'] and payload['taskId'] == 't1' and payload['state'] == 'succeeded'
    assert calls == [(('t1', 2, 'SECRET-NONCE', 'op1'),
                      {'kind': 'external', 'phase': 'receipt', 'status': 'succeeded', 'evidence': '回执 #42'})]


def test_not_allowed_external_intent_fenced_and_invalid_are_nonzero(tmp_path):
    args = ('--operation-id', 'op1', '--kind', 'external', '--phase', 'intent')
    code, payload = run(tmp_path, *args, record=lambda *a, **k: standing(allowed=False, state='unknown'))
    assert code == cli.EXIT_NOT_ALLOWED and payload['allowed'] is False and payload['ok'] is False

    def fenced(*a, **k):
        raise AttemptFenced('t1')
    assert run(tmp_path, *args, record=fenced) == (cli.EXIT_FENCED, {'ok': False, 'error': 'fenced'})

    def invalid(*a, **k):
        raise ValueError('已有最终回执，不能降级或改写')
    code, payload = run(tmp_path, *args, record=invalid)
    assert code == cli.EXIT_INVALID and payload['message'] == '已有最终回执，不能降级或改写'

    def boom(*a, **k):
        raise RuntimeError('UPDATE task_pool_items SET ... password=hunter2')
    code, payload = run(tmp_path, *args, record=boom)
    assert code == cli.EXIT_INTERNAL and 'hunter2' not in json.dumps(payload)


@pytest.mark.parametrize('manifest', [{'taskId': 't1', 'attempt': True, 'nonce': 'SECRET-NONCE'},
                                      {'taskId': 't1', 'attempt': 1}])
def test_bad_manifest_never_reaches_provider(tmp_path, manifest):
    def record(*a, **k):
        raise AssertionError('provider must not be called')
    code, payload = run(tmp_path, '--operation-id', 'op1', '--kind', 'local', '--phase', 'intent',
                        record=record, manifest=manifest)
    assert code == cli.EXIT_INVALID and payload['error'] == 'invalid'
