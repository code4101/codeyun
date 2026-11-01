"""一次粘贴多图：只点一次发送；预览只记录；回读按粘贴顺序逐张 md5 对应。"""
import hashlib
from pathlib import Path

import pytest

from backend.core.messaging import wechat_media_delivery
from backend.core.messaging.wechat_vision import actions


class Context:
    frames = []

    def __init__(self, title='群'):
        self.clicks, self.keys, self.pasted, self.title = [], [], [], title
        self.windows = self
        self.main_hwnd = 1

    def key(self, hwnd, code, ctrl=False):
        self.keys.append((code, ctrl))

    def observe(self):
        return None

    def click(self, *target):
        self.clicks.append(target)

    def wait_for(self, *args, **kwargs):
        return None


@pytest.fixture
def scene(monkeypatch):
    monkeypatch.setattr(actions, 'open_chat', lambda *args, **kwargs: None)
    monkeypatch.setattr(actions, 'draft_is_empty', lambda ctx: True)
    monkeypatch.setattr(actions, 'chat_title', lambda ctx: ctx.title)
    monkeypatch.setattr(actions, 'image_preview_similarity', lambda ctx, path: 10.0)  # mismatch: logged only


def test_one_paste_one_send_click(scene):
    context = Context()
    result = actions.send_images(context, '群', [Path('C:/a.png'), Path('C:/b.png')],
                                 copy_to_clipboard=context.pasted.append)
    assert context.pasted == [[Path('C:/a.png'), Path('C:/b.png')]] and context.keys == [(ord('V'), True)]
    assert context.clicks.count(('草稿待发送', '发送按钮')) == 1
    assert result['preview_similarity'] == [10.0, 10.0]


def test_changed_chat_is_not_sent(scene):
    context = Context(title='别的群')
    with pytest.raises(actions.SceneNotFound) as caught:
        actions.send_images(context, '群', [Path('C:/a.png'), Path('C:/b.png')], copy_to_clipboard=lambda p: None)
    assert caught.value.committed is False and ('草稿待发送', '发送按钮') not in context.clicks


def test_send_click_failure_is_committed(scene):
    context = Context()
    def click(*target):
        if target == ('草稿待发送', '发送按钮'):
            raise TimeoutError('草稿仍在')
    context.click = click
    with pytest.raises(TimeoutError) as caught:
        actions.send_images(context, '群', [Path('C:/a.png')], copy_to_clipboard=lambda p: None)
    assert caught.value.committed is True


def test_duplicate_or_empty_paths_rejected():
    for paths in ([], [Path('C:/a.png'), Path('C:/a.png')]):
        with pytest.raises(ValueError):
            actions.send_images(Context(), '群', paths, copy_to_clipboard=lambda p: None)


def image_row(local_id, data):
    md5 = hashlib.md5(data).hexdigest()
    return {'local_id': local_id, 'local_type': 3, 'message_content': f'<msg><img length="1" md5="{md5}" /></msg>'}


def test_images_in_order(tmp_path):
    a, b = tmp_path / 'a.png', tmp_path / 'b.png'
    a.write_bytes(b'one'), b.write_bytes(b'two')
    rows = [image_row(64, b'two'), image_row(63, b'one'), {'local_id': 65, 'local_type': 1, 'message_content': 'x'}]
    assert [r['local_id'] for r in wechat_media_delivery.images_in_order(rows, [a, b])] == [63, 64]
    assert wechat_media_delivery.images_in_order(rows, [b, a]) is None  # wrong order
    assert wechat_media_delivery.images_in_order(rows[:1], [a, b]) is None  # one missing


def test_images_in_order_falls_back_to_image_match(tmp_path):
    from PIL import Image
    a, b = tmp_path / 'a.png', tmp_path / 'b.png'
    import numpy as np
    for seed, path in ((1, a), (2, b)):
        blocks = np.random.default_rng(seed).integers(0, 255, (8, 12, 3), dtype=np.uint8)
        Image.fromarray(blocks).resize((600, 400), Image.NEAREST).save(path)
    small = {a: tmp_path / 'a.jpg', b: tmp_path / 'b.jpg'}
    for src, dst in small.items():
        Image.open(src).resize((300, 200)).save(dst, quality=70)  # recompressed: md5 differs
    rows = [image_row(71, b'recompressed-b'), image_row(70, b'recompressed-a')]
    exported = {70: [small[a]], 71: [small[b]]}
    exports = lambda row: exported[row['local_id']]
    assert wechat_media_delivery.images_in_order(rows, [a, b]) is None  # md5 only
    assert [r['local_id'] for r in wechat_media_delivery.images_in_order(rows, [a, b], exports=exports)] == [70, 71]
    assert wechat_media_delivery.images_in_order(rows, [b, a], exports=exports) is None  # wrong order
