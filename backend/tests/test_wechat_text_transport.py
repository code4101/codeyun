import json
import subprocess

import pytest

from backend.core.messaging import wechat_text_transport as transport


def test_text_sender_bounds_native_call_without_repeating_an_uncertain_send(monkeypatch):
    calls = []

    def stuck(command, **kwargs):
        calls.append((command, kwargs))
        raise subprocess.TimeoutExpired(command, kwargs['timeout'])

    monkeypatch.setattr(transport, 'run_quiet_tree_safe', stuck)
    with pytest.raises(transport.TextTransportError, match='送达待核验') as outcome:
        transport.send_text('group@chatroom', '回答', sender_account_id='wxid_bot')
    assert outcome.value.committed is None
    (command, options), = calls
    assert command[-1] == 'backend.core.messaging.wechat_text_transport'
    assert 0 < options['timeout'] < 300
    assert json.loads(options['input']) == {'recipient': 'group@chatroom', 'text': '回答', 'sender_account_id': 'wxid_bot'}


@pytest.mark.parametrize('response, committed', [
    ({'error': 'invalid target', 'committed': False}, False),
    ({'error': 'lost receipt', 'committed': None}, None),
])
def test_text_sender_preserves_provider_delivery_evidence(monkeypatch, response, committed):
    monkeypatch.setattr(transport, 'run_quiet_tree_safe', lambda command, **kwargs:
                        subprocess.CompletedProcess(command, 0, transport._RESULT + json.dumps(response), ''))
    with pytest.raises(transport.TextTransportError) as outcome:
        transport.send_text('group@chatroom', '回答', sender_account_id='wxid_bot')
    assert outcome.value.committed is committed
