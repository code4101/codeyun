from types import SimpleNamespace

import pytest

from backend.core.messaging import wechat_media_delivery as media
from backend.core.messaging.wechat_vision import actions


def row(local_id, local_type, server_id, text=''):
    return {'local_id': local_id, 'local_type': local_type, 'server_id': server_id, 'message_text': text}


def test_recall_proof_notice_same_server_id():
    rows = [row(60, 10000, '9', '你撤回了一条消息')]
    assert media.recall_proof(rows, '9', {'9'})['local_type'] == 10000


def test_recall_proof_new_notice_row():
    rows = [row(61, '10000', '10', '你撤回了一条消息 重新编辑'), row(60, 1, '9', 'x')]
    assert media.recall_proof(rows, '9', {'9'})['local_id'] == 61


def test_recall_proof_ignores_old_notice_and_waits():
    rows = [row(60, 1, '9', 'x'), row(50, 10000, '5', '你撤回了一条消息')]
    assert media.recall_proof(rows, '9', {'9', '5'}) is None


def test_recall_proof_original_gone():
    assert media.recall_proof([row(59, 1, '8', 'y')], '9', {'8', '9'})['local_id'] is None


def test_recall_message_without_menu_is_not_committed(monkeypatch):
    calls = []
    monkeypatch.setattr(actions, 'open_chat', lambda ctx, name, timeout: calls.append(('open', name)))
    hit = {'text': 'K1 撤回素材', 'x': 1, 'y': 1, 'w': 2, 'h': 2}
    monkeypatch.setattr(actions, 'locate_latest', lambda ctx, locate: (SimpleNamespace(hwnd=1), None, hit))
    monkeypatch.setattr(actions, '_wait_popup', lambda ctx, pred, timeout: None)
    monkeypatch.setattr(actions, 'close_popups', lambda ctx: calls.append('close'))
    context = SimpleNamespace(windows=SimpleNamespace(click=lambda *a, **k: calls.append('right')), frames=[])
    with pytest.raises(actions.SceneNotFound) as info:
        actions.recall_message(context, '三机互联', 'K1')
    assert info.value.committed is False
    assert calls == [('open', '三机互联'), 'right', 'close']
