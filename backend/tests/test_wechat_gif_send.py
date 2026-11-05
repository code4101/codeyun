"""night15: WeChat sends a pasted GIF as an emoji (type 47, md5 of the original bytes)."""
import hashlib
import threading

import cv2
from PIL import Image
import pytest

from backend.core.messaging import wechat_media_delivery as delivery
from backend.core.messaging.wechat_vision import actions
from backend.core.runtime import resource_leases as rl

GROUP, ME = '1@chatroom', 'wxid_me'


def _gif(path, colors=((255, 0, 0), (0, 0, 255), (0, 255, 0))):
    frames = [Image.new('RGB', (60, 30), color) for color in colors]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=500, loop=0)
    return path


def test_gif_sticker_md5_only_for_gif(tmp_path):
    gif, png = _gif(tmp_path / 'a.gif'), tmp_path / 'a.png'
    Image.new('RGB', (8, 8)).save(png)
    assert delivery.gif_sticker_md5(gif) == hashlib.md5(gif.read_bytes()).hexdigest()
    assert delivery.gif_sticker_md5(png) is None


@pytest.mark.parametrize('field', ['message_text', 'message_content'])
@pytest.mark.parametrize('form', ['emoji', 'appmsg'])
def test_batch_gif_receipt_uses_original_digest(tmp_path, field, form):
    gif = _gif(tmp_path / 'a.gif')
    digest = hashlib.md5(gif.read_bytes()).hexdigest()
    xml = (f'<emoji md5="{digest.upper()}"/>' if form == 'emoji' else
           f'<appmsg><type>8</type><emoticonmd5>{digest}</emoticonmd5></appmsg>')
    row = {'local_id': 1, 'server_id': 123, field: xml}
    for kind in ('image', 'file'):
        assert delivery.files_in_order([row], [(kind, gif)]) == [row]
    assert delivery.sent_summary(row)['md5'] == digest
    other = _gif(tmp_path / 'b.gif', colors=((1, 2, 3), (4, 5, 6)))
    assert delivery.files_in_order([row], [('image', other)]) is None


def test_preview_source_of_gif_is_first_frame(tmp_path):
    gif = _gif(tmp_path / 'a.gif')
    assert cv2.imdecode(__import__('numpy').fromfile(str(gif), dtype='uint8'), cv2.IMREAD_COLOR) is None  # OpenCV 4.10: no GIF decoder
    source = actions.decode_source_image(gif)
    assert source.shape == (30, 60, 3) and tuple(int(v) for v in source[5, 5]) == (0, 0, 255)  # BGR red


class Storage:
    def __init__(self, md5):
        self.md5, self.polls = md5, 0

    def poll_updates(self):
        self.polls += 1

    def list_chats(self, q):
        return [{'username': GROUP, 'name': '三机互联'}]

    def list_messages(self, chat_id, limit, include_resources):
        rows = [{'server_id': 1, 'local_id': 1, 'sender_username': ME, 'local_type_normalized': 1}]
        if self.polls:  # appears after the send
            rows.append({'server_id': 2, 'local_id': 2, 'sender_username': ME, 'local_type': 47,
                         'local_type_normalized': 47, 'message_text': f'<msg><emoji md5="{self.md5}" type="2"/></msg>'})
        return {'items': rows}

    def message_resources(self, chat_id, local_id):
        return {'items': []}


@pytest.mark.parametrize('archived_md5, verified', [(None, True), ('0' * 32, False)])
def test_gif_sent_as_image_is_verified_by_sticker_md5(tmp_path, monkeypatch, archived_md5, verified):
    import pyxllib.autogui.wechat_accounts as accounts
    from backend.core.messaging import wechat_resource_acquisition
    gif = _gif(tmp_path / 'a.gif')
    storage = Storage(archived_md5 or hashlib.md5(gif.read_bytes()).hexdigest())
    lease_store = rl.ResourceLeaseStore(tmp_path / 'leases')
    monkeypatch.delenv(rl.SESSION_TOKEN_ENV, raising=False)
    monkeypatch.setattr(delivery, 'hold_resource', lambda *a, **k: rl.hold_resource(*a, **k, store=lease_store))
    monkeypatch.setattr(accounts, 'check_account', lambda a, r: {'sender': {'pid': 7}, 'recipients': {GROUP: GROUP}})
    monkeypatch.setattr(accounts, 'get_account_storage', lambda a: storage)
    monkeypatch.setattr(wechat_resource_acquisition, 'poll_archive', lambda s, **k: None)
    monkeypatch.setattr(delivery, 'account_windows', lambda pid: [9])
    monkeypatch.setattr(delivery, '_vision_send', lambda *a: {'transport': 'wechat-vision', 'preview_similarity': 99.0})
    monkeypatch.setattr(delivery.time, 'monotonic', iter(range(0, 10_000, 5)).__next__)
    stop = threading.Event()
    monkeypatch.setattr(stop, 'wait', lambda seconds=None: False)
    if verified:
        result = delivery.send_image(GROUP, gif, sender_account_id=ME, stop_event=stop)
        assert result['verified'] and result['delivered_as'] == 'sticker' and result['local_id'] == 2
    else:
        with pytest.raises(TimeoutError):
            delivery.send_image(GROUP, gif, sender_account_id=ME, stop_event=stop)
