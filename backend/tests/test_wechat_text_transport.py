import io
import json
import subprocess
import sys
from types import ModuleType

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


def test_text_child_loads_independent_engine_before_calling_native_sender(monkeypatch, capsys):
    from backend.core.attendance import independent_engine_adapter

    calls = []
    package = ModuleType('xlproject')
    package.loadenv = ModuleType('xlproject.loadenv')
    native = ModuleType('pyxllib.autogui.weixin4_instrumentation')

    def make_importable():
        calls.append('bootstrap')
        monkeypatch.setitem(sys.modules, 'xlproject', package)
        monkeypatch.setitem(sys.modules, 'xlproject.loadenv', package.loadenv)

    def send(**payload):
        calls.append(payload)
        return {'ok': True}

    monkeypatch.delitem(sys.modules, 'xlproject', raising=False)
    monkeypatch.delitem(sys.modules, 'xlproject.loadenv', raising=False)
    monkeypatch.setitem(sys.modules, native.__name__, native)
    monkeypatch.setattr(native, 'send_text', send, raising=False)
    monkeypatch.setattr(independent_engine_adapter, 'ensure_attendance_engine_importable', make_importable)
    payload = {'recipient': 'group@chatroom', 'text': '回答', 'sender_account_id': 'wxid_bot'}
    monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps(payload)))

    transport.main()

    assert calls == ['bootstrap', payload]
    assert json.loads(capsys.readouterr().out.removeprefix(transport._RESULT)) == {'result': {'ok': True}}


def test_text_child_reports_bootstrap_failure_as_definitely_unsent(monkeypatch, capsys):
    from backend.core.attendance import independent_engine_adapter

    def unavailable():
        raise ModuleNotFoundError('xlproject')

    monkeypatch.setattr(independent_engine_adapter, 'ensure_attendance_engine_importable', unavailable)
    transport.main()

    receipt = json.loads(capsys.readouterr().out.removeprefix(transport._RESULT))
    assert receipt['committed'] is False
    assert 'xlproject' in receipt['error']
