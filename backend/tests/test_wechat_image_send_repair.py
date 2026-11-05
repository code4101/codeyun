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
    """粘贴后草稿没有出现（例如剪贴板未生效）：确定未发出，也没有可删的草稿。"""
    def __init__(self):
        from types import SimpleNamespace
        self.keys, self.draft = [], False
        self.windows = SimpleNamespace(main_hwnd=1, key=self.key)

    def key(self, hwnd, vk, ctrl=False):
        self.keys.append((vk, ctrl))

    def observe(self):
        return []

    def click(self, *target):
        assert '发送按钮' not in target, '没有草稿时不得点发送'

    def wait_for(self, *args, **kwargs):
        if '草稿待发送' in args and not kwargs.get('absent'):
            raise actions.SceneNotFound('粘贴后界面没有出现待发送附件', [])

    def wait_until(self, predicate, *, timeout=5.0, message=''):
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


def test_missing_draft_is_unsent_then_retry_succeeds(store, tmp_path, monkeypatch):
    notification, plan = _reply(store, tmp_path)
    send, contexts = _vision_sender(monkeypatch, failures=1)
    texts = []
    assert deliver_reply(store, HOOK, 0, notification['text'], plan, notification_id=notification['id'],
                         sender=lambda *a, **k: texts.append(a[1]) or {'ok': 1}, image_sender=send,
                         attachment_retry_delay=0) == 'sent'
    assert contexts[0].keys == [(ord('V'), True)]  # nothing pasted, nothing deleted
    assert contexts[1] is None and texts == ['对比图']
    assert store.hook('latex')['status'] != 'uncertain'


def test_unsent_attachment_never_freezes_hook_and_notifies_owner_not_group(store, tmp_path, monkeypatch):
    notification, plan = _reply(store, tmp_path)
    send, contexts = _vision_sender(monkeypatch, failures=99)
    texts = []
    assert deliver_reply(store, {**HOOK, 'name': 'latex'}, 0, notification['text'], plan,
                         notification_id=notification['id'],
                         sender=lambda *a, **k: texts.append(a[:2]) or {'ok': 1}, image_sender=send,
                         attachment_retry_delay=0) == 'sent'
    assert len(contexts) == 4  # 首次 + 重试 3 次
    owner_text = ('群「latex」有附件交付异常（群里未提示）：图片 cmp.png 没发出去：微信界面没有按预期响应。'
                  '已自动重试 3 次仍未发出，需要人工补发')
    assert texts == [('123@chatroom', '对比图'), ('wxid_m1cd4f5aahut22', owner_text)]  # 群里只有正文
    assert store.hook('latex')['status'] != 'uncertain'
    status = store.codex_notifications_status()['notifications'][0]
    assert status['status'] == 'sent'
    import json, sqlite3
    with sqlite3.connect(store.path) as conn:
        part = json.loads(conn.execute("select result from outbox where status='sent'").fetchone()[0])['parts'][1]
    assert part['notice_to'] == 'owner-private' and part['notice'] == owner_text and 'SceneNotFound' in part['error']


def test_unsent_attachment_owner_notice_failure_does_not_freeze_group(store, tmp_path, monkeypatch):
    notification, plan = _reply(store, tmp_path)
    send, _ = _vision_sender(monkeypatch, failures=99)
    texts = []

    def sender(chat_id, text, **kwargs):
        if chat_id != HOOK['chat_id']:
            raise RuntimeError('owner chat unavailable')
        texts.append(text)
        return {'ok': 1}
    assert deliver_reply(store, HOOK, 0, notification['text'], plan, notification_id=notification['id'],
                         sender=sender, image_sender=send, attachment_retry_delay=0) == 'sent'
    assert texts == ['对比图'] and store.hook('latex')['status'] != 'uncertain'


def test_owner_private_unsent_attachment_notice_stays_in_place(store, tmp_path, monkeypatch):
    notification, plan = _reply(store, tmp_path)
    send, _ = _vision_sender(monkeypatch, failures=99)
    texts = []
    hook = {**HOOK, 'kind': 'owner_private', 'chat_id': 'wxid_m1cd4f5aahut22'}
    assert deliver_reply(store, hook, 0, notification['text'], plan, notification_id=notification['id'],
                         sender=lambda *a, **k: texts.append(a[:2]) or {'ok': 1}, image_sender=send,
                         attachment_retry_delay=0) == 'sent'
    assert texts == [('wxid_m1cd4f5aahut22', '对比图'),
                     ('wxid_m1cd4f5aahut22', '图片 cmp.png 没发出去：微信界面没有按预期响应')]


def test_failure_after_send_click_is_still_uncertain(store, tmp_path):
    notification, plan = _reply(store, tmp_path)

    def clicked(*args, **kwargs):
        error = TimeoutError('草稿待发送 still visible')
        error.committed = True
        raise error
    assert deliver_reply(store, HOOK, 0, notification['text'], plan, notification_id=notification['id'],
                         sender=lambda *a, **k: {'ok': 1}, image_sender=clicked, attachment_retry_delay=0) == 'uncertain'
    assert store.hook('latex')['status'] == 'uncertain'
