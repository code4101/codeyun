import pytest

from backend.core.messaging import wechat_media_delivery as delivery
from backend.core.messaging.wechat_vision import actions
from backend.core.messaging.wechat_vision.context import SceneNotFound


def line(text, y, x=500):
    return {'text': text, 'x': x, 'y': y, 'w': 80, 'h': 20}


def image_row(md5, local_type=3):
    return {'local_type': local_type, 'message_content': f'<?xml version="1.0"?><msg><img aeskey="x" md5="{md5}" length="1"/></msg>'}


def test_image_md5_and_forward_matches():
    md5 = 'F8B44A5F1531EE1EBF9FA81FF0FF451C'
    assert delivery.image_md5(image_row(md5)) == md5.lower()
    assert delivery.image_md5({'local_type': 1, 'message_content': 'md5="' + 'a' * 32 + '"'}) is None
    assert delivery.forward_matches('image', image_row(md5), image_row(md5.lower()))
    assert not delivery.forward_matches('image', image_row(md5), image_row('0' * 32))
    source = {'appmsg': {'app_type': 6, 'title': 'a.txt', 'total_size': 13, 'md5': 'ab'}}
    assert delivery.forward_matches('file', source, {'appmsg': dict(source['appmsg'])})
    assert not delivery.forward_matches('file', source, {'appmsg': {**source['appmsg'], 'total_size': 14}})


def test_media_kind():
    assert delivery.media_kind({'local_type': 3}) == 'image'
    assert delivery.media_kind({'local_type': 25769803825, 'appmsg': {'app_type': 6}}) == 'file'
    assert delivery.media_kind({'local_type': 1}) == 'text'
    with pytest.raises(ValueError):
        delivery.media_kind({'local_type': 34})


def test_file_card_line_unique_and_elided():
    lines = [line('mac-rb-0114.txt', 100), line('13B', 125), line('别的话', 200)]
    assert actions.file_card_line(lines, 'mac-rb-0114.txt')['y'] == 100
    assert actions.file_card_line([line('FrontierBench_驳回原…', 100)], 'FrontierBench_驳回原因_20261017.xlsx')
    with pytest.raises(actions.MessageNotVisible):
        actions.file_card_line(lines, 'other.zip')
    with pytest.raises(SceneNotFound):
        actions.file_card_line(lines + [line('mac rb 0114.txt', 300)], 'mac-rb-0114.txt')


def test_image_preview_top_bounds_targets():
    # d1: text inside the forwarded image was OCR'd and the group count came as its own line
    right = [line('发送给：', 50), line('8', 90, 460), line('三机互联', 90), line('Win 夜测 01:41:45', 160),
             line('night8 私聊图', 190), line('给朋友留言', 320), line('发送', 380)]
    actions.verify_forward_selection(right, '三机互联', preview_key=140.0)
    with pytest.raises(SceneNotFound):
        actions.verify_forward_selection(right, '三机互联', preview_key=200.0)
