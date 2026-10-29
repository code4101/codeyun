"""附件发送异常上的 committed 信息：只附加属性，控制流与返回值不变。"""
from pathlib import Path

import pytest

from backend.core.messaging import wechat_media_delivery
from backend.core.messaging.wechat_vision import actions


class Context:
    def __init__(self, click_error=None):
        self.click_error, self.clicks = click_error, []

    def click(self, *target):
        self.clicks.append(target)
        if self.click_error:
            raise self.click_error

    def wait_for(self, *args, **kwargs):
        return None


def test_vision_failure_before_send_click_is_not_committed(monkeypatch):
    def fail(*args):
        raise RuntimeError('「群」输入框已有草稿，未粘贴、未发送')
    monkeypatch.setattr(actions, '_prepare_attachment_draft', fail)
    context = Context()
    with pytest.raises(RuntimeError) as caught:
        actions.send_attachment(context, '群', Path('C:/a.png'), 'image', copy_to_clipboard=lambda paths: None)
    assert caught.value.committed is False and context.clicks == []


def test_vision_failure_at_or_after_send_click_is_committed(monkeypatch):
    monkeypatch.setattr(actions, '_prepare_attachment_draft', lambda *args: 88)
    context = Context(click_error=TimeoutError('草稿待发送 still visible'))
    with pytest.raises(TimeoutError) as caught:
        actions.send_attachment(context, '群', Path('C:/a.png'), 'image', copy_to_clipboard=lambda paths: None)
    assert caught.value.committed is True


def test_vision_success_return_unchanged(monkeypatch):
    monkeypatch.setattr(actions, '_prepare_attachment_draft', lambda *args: 91)
    result = actions.send_attachment(Context(), '群', Path('C:/a.png'), 'image', copy_to_clipboard=lambda paths: None)
    assert result == {'transport': 'wechat-vision', 'chat_name': '群', 'kind': 'image', 'path': str(Path('C:/a.png')),
                      'preview_similarity': 91}


def test_media_delivery_validation_failure_is_pre_stage_not_committed():
    with pytest.raises(ValueError) as caught:
        wechat_media_delivery.send_attachment('1@chatroom', 'relative.png', sender_account_id='wxid_bot01', kind='image')
    assert caught.value.committed is False and caught.value.send_stage == 'pre'
    with pytest.raises(ValueError) as caught:
        wechat_media_delivery.send_attachment('1@chatroom', 'C:/x.png', sender_account_id='wxid_bot01', kind='video')
    assert caught.value.committed is False  # 旧行为不变：仍抛同样的 ValueError
