"""发图修复：超大图先缩小；发送前失败清草稿后重试，用尽也不冻结会话。"""
from PIL import Image
import pytest

from backend.core.messaging import wechat_media_delivery
from backend.core.messaging.wechat_agent_store import AgentStore
from backend.core.messaging.wechat_delivery import prepare_reply, deliver_reply
from backend.core.messaging.codex_results import record_codex_turn_result
from backend.core.messaging.wechat_vision import actions

HOOK = {'key': 'latex', 'account_id': 'wxid_robot', 'chat_id': '123@chatroom'}


def test_wide_image_is_scaled_to_1600_and_small_image_untouched(tmp_path):
    wide, small = tmp_path / 'wide.png', tmp_path / 'small.png'
    Image.new('RGB', (2470, 1784), 'white').save(wide)
    Image.new('RGB', (800, 600), 'white').save(small)
    scaled = wechat_media_delivery.sendable_image(wide)
    with Image.open(scaled) as image:
        assert image.size == (1600, 1156)
    assert wechat_media_delivery.sendable_image(wide) == scaled  # 同一原图同一副本，回读据此核对
    assert wechat_media_delivery.sendable_image(small) == small


@pytest.fixture
def store(tmp_path):
    store = AgentStore(tmp_path / 'events.sqlite')
    store.ensure_hook(key=HOOK['key'], account_id=HOOK['account_id'], chat_id=HOOK['chat_id'])
    store.subscribe_codex_thread('thread', HOOK['key'], [{'turn_id': 'old'}])
    return store


def _reply(store, tmp_path):
    image = tmp_path / 'cmp.png'
    Image.new('RGB', (10, 10), 'white').save(image)
    text = f'对比图\nCODECLAW_IMAGE: {image}'
    record_codex_turn_result({'thread_id': 'thread', 'turn_id': 'turn', 'text': text}, store=store)
    notification = store.pending_codex_notifications()[0]
    return notification, prepare_reply(text, [], private=False)


class PreviewMismatchContext:
    """粘贴后预览核对不通过；草稿清空后输入框为空。"""
    def __init__(self):
        from types import SimpleNamespace
        self.keys, self.draft = [], False
        self.windows = SimpleNamespace(main_hwnd=1, key=self.key)

    def key(self, hwnd, vk, ctrl=False):
        self.keys.append((vk, ctrl))
        self.draft = (vk, ctrl) == (ord('V'), True) or (self.draft and (vk, ctrl) != (0x2E, False))

    def observe(self):
        return []

    def click(self, *target):
        assert '发送按钮' not in target, '预览不符时不得点发送'

    def wait_for(self, *args, **kwargs):
        return None

    def wait_until(self, predicate, *, timeout=5.0, message=''):
        if predicate is actions.draft_is_empty and not self.draft:
            return True
        raise actions.SceneNotFound(message, [])


def _vision_sender(monkeypatch, failures):
    monkeypatch.setattr(actions, 'open_chat', lambda *args, **kwargs: None)
    contexts = []
    monkeypatch.setattr(actions, 'draft_is_empty', lambda ctx: not ctx.draft)

    def send(chat_id, path, *, sender_account_id, stop_event):
        if len(contexts) < failures:
            contexts.append(PreviewMismatchContext())
            actions.send_attachment(contexts[-1], '群', path, 'image', copy_to_clipboard=lambda paths: None)
        contexts.append(None)
        return {'verified': True}
    return send, contexts


def test_preview_mismatch_clears_draft_then_retry_succeeds(store, tmp_path, monkeypatch):
    notification, plan = _reply(store, tmp_path)
    send, contexts = _vision_sender(monkeypatch, failures=1)
    texts = []
    assert deliver_reply(store, HOOK, 0, notification['text'], plan, notification_id=notification['id'],
                         sender=lambda *a, **k: texts.append(a[1]) or {'ok': 1}, image_sender=send,
                         attachment_retry_delay=0) == 'sent'
    assert contexts[0].keys == [(ord('V'), True), (ord('A'), True), (0x2E, False)] and not contexts[0].draft
    assert contexts[1] is None and texts == ['对比图']
    assert store.hook('latex')['status'] != 'uncertain'


def test_unsent_attachment_never_freezes_hook_and_notifies_group(store, tmp_path, monkeypatch):
    notification, plan = _reply(store, tmp_path)
    send, contexts = _vision_sender(monkeypatch, failures=99)
    texts = []
    assert deliver_reply(store, HOOK, 0, notification['text'], plan, notification_id=notification['id'],
                         sender=lambda *a, **k: texts.append(a[1]) or {'ok': 1}, image_sender=send,
                         attachment_retry_delay=0) == 'sent'
    assert len(contexts) == 4  # 首次 + 重试 3 次
    assert texts == ['对比图', '图片 cmp.png 没发出去：微信界面没有按预期响应']
    assert store.hook('latex')['status'] != 'uncertain'
    assert store.codex_notifications_status()['notifications'][0]['status'] == 'sent'


def test_failure_after_send_click_is_still_uncertain(store, tmp_path):
    notification, plan = _reply(store, tmp_path)

    def clicked(*args, **kwargs):
        error = TimeoutError('草稿待发送 still visible')
        error.committed = True
        raise error
    assert deliver_reply(store, HOOK, 0, notification['text'], plan, notification_id=notification['id'],
                         sender=lambda *a, **k: {'ok': 1}, image_sender=clicked, attachment_retry_delay=0) == 'uncertain'
    assert store.hook('latex')['status'] == 'uncertain'
