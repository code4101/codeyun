from types import SimpleNamespace
from unittest.mock import Mock
import pytest

from backend.core.messaging.wechat_direct.worker import select_relay


def test_codex_selection_never_uses_dot_when_codex_adapter_is_missing():
    cx, dot = object(), Mock()
    assert select_relay({'cx': cx, 'dot': dot}, {'agent': 'cx'}) is cx
    assert select_relay({'cx': cx, 'dot': dot}, {}) is cx
    with pytest.raises(RuntimeError, match='cx 不可用'):
        select_relay({'dot': dot}, {'agent': 'cx'})
    dot.assert_not_called()


def test_peer_missing_or_binding_failure_never_falls_back_to_local():
    local = Mock()
    chat = {'agent': 'cx', 'peer': 'configured-device'}
    with pytest.raises(RuntimeError, match='远端适配器不可用'):
        select_relay({'cx': local}, chat)
    peer = SimpleNamespace(bind=Mock(side_effect=TimeoutError('remote unavailable')))
    with pytest.raises(TimeoutError, match='remote unavailable'):
        select_relay({'cx': local, 'peer': peer}, chat)
    peer.bind.assert_called_once_with('configured-device', 'cx')
    local.assert_not_called()
