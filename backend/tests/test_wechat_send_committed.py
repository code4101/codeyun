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


def _preview_context(source, region_size=(280, 600), at=(12, 15)):
    import cv2
    import numpy as np
    from types import SimpleNamespace
    frame = np.full((region_size[0], region_size[1], 3), 250, np.uint8)
    h, w = 145, round(145 * source.shape[1] / source.shape[0])
    frame[at[0]:at[0] + h, at[1]:at[1] + w] = cv2.resize(source, (w, h), interpolation=cv2.INTER_AREA)
    return SimpleNamespace(main_frame=SimpleNamespace(image=frame, size=(region_size[1], region_size[0])),
                           shape=lambda *names: names, _shape_box=lambda shape, size: (0, 0, size[0], size[1]))


def _light_canvas(seed):
    import numpy as np
    image = np.full((400, 560, 3), 235, np.uint8)  # 浅灰底：与白色输入框只差 ~15 级
    rng = np.random.default_rng(seed)
    for _ in range(40):
        y, x = rng.integers(20, 360), rng.integers(20, 500)
        image[y:y + 24, x:x + 50] = rng.integers(0, 200, 3)
    return image


def test_image_preview_similarity_locates_light_canvas_preview(tmp_path):
    import cv2
    expected, other = _light_canvas(1), _light_canvas(2)
    cv2.imencode('.png', expected)[1].tofile(str(tmp_path / 'a.png'))
    cv2.imencode('.png', other)[1].tofile(str(tmp_path / 'b.png'))
    context = _preview_context(expected)
    assert actions.image_preview_similarity(context, tmp_path / 'a.png') >= 95
    assert actions.image_preview_similarity(context, tmp_path / 'b.png') < actions.image_preview_similarity(
        context, tmp_path / 'a.png')


class DraftContext:
    def __init__(self):
        from types import SimpleNamespace
        self.keys, self.discarded = [], False
        self.windows = SimpleNamespace(main_hwnd=1, key=self.key)

    def key(self, hwnd, vk, ctrl=False):
        self.keys.append((vk, ctrl))
        if (vk, ctrl) == (0x2E, False):
            self.discarded = True

    def observe(self):
        return []

    def click(self, *target):
        pass

    def wait_for(self, *args, **kwargs):
        return None

    def wait_until(self, predicate, *, timeout=5.0, message=''):
        if predicate is actions.draft_is_empty and self.discarded:
            return True
        raise actions.SceneNotFound(message, [])


def test_preview_mismatch_is_only_logged_and_draft_is_sent(monkeypatch):
    monkeypatch.setattr(actions, 'open_chat', lambda *args, **kwargs: None)
    monkeypatch.setattr(actions, 'draft_is_empty', lambda ctx: True)
    monkeypatch.setattr(actions, 'chat_title', lambda ctx: '群')
    monkeypatch.setattr(actions, 'image_preview_similarity', lambda ctx, path: 12.0)
    context = DraftContext()
    clicks = []
    context.click = lambda *target: clicks.append(target)
    result = actions.send_attachment(context, '群', Path('C:/a.png'), 'image', copy_to_clipboard=lambda paths: None)
    assert result['preview_similarity'] == 12.0
    assert context.keys == [(ord('V'), True)] and not context.discarded  # no Ctrl+A / Delete
    assert clicks.count(('草稿待发送', '发送按钮')) == 1


def test_changed_chat_after_paste_is_not_sent(monkeypatch):
    monkeypatch.setattr(actions, 'open_chat', lambda *args, **kwargs: None)
    monkeypatch.setattr(actions, 'draft_is_empty', lambda ctx: True)
    monkeypatch.setattr(actions, 'chat_title', lambda ctx: '别的群')
    context = DraftContext()
    context.frames = []
    clicks = []
    context.click = lambda *target: clicks.append(target)
    with pytest.raises(actions.SceneNotFound) as caught:
        actions.send_attachment(context, '群', Path('C:/a.zip'), 'file', copy_to_clipboard=lambda paths: None)
    assert caught.value.committed is False and ('草稿待发送', '发送按钮') not in clicks


def test_reply_delivery_retries_only_definitely_unsent_attachment():
    from backend.core.messaging.wechat_delivery import _send_attachment_part
    hook = {'chat_id': '1@chatroom', 'account_id': 'wxid_bot01'}
    calls = []

    def flaky(chat_id, path, *, sender_account_id, stop_event):
        calls.append(path)
        if len(calls) == 1:
            error = actions.SceneNotFound('待发送图片预览与指定图片不一致', [])
            error.committed = False
            raise error
        return {'verified': True}

    assert _send_attachment_part(flaky, hook, 'C:/a.png', None, 0) == {'verified': True} and len(calls) == 2

    def maybe_sent(chat_id, path, *, sender_account_id, stop_event):
        calls.append(path)
        error = TimeoutError('草稿待发送 still visible')
        error.committed = True
        raise error

    calls.clear()
    with pytest.raises(TimeoutError):
        _send_attachment_part(maybe_sent, hook, 'C:/a.png', None, 0)
    assert len(calls) == 1


def test_group_with_remark_title_is_sent(monkeypatch):
    # d13: a group with a 备注 titles as 「备注(N)群名」; the archive name is the 备注.
    monkeypatch.setattr(actions, 'open_chat', lambda *args, **kwargs: None)
    monkeypatch.setattr(actions, 'draft_is_empty', lambda ctx: True)
    monkeypatch.setattr(actions, 'image_preview_similarity', lambda ctx, path: 0.0)
    monkeypatch.setattr(actions, 'chat_title', lambda ctx: '觉观网课-义工群(224)山中薪教室义工群（网课班委群）')
    context = DraftContext()
    clicks = []
    context.click = lambda *target: clicks.append(target)
    actions.send_attachment(context, '觉观网课-义工群', Path('C:/a.png'), 'image', copy_to_clipboard=lambda paths: None)
    assert clicks.count(('草稿待发送', '发送按钮')) == 1
