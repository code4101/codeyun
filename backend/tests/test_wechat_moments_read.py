import numpy as np
import pytest
from types import SimpleNamespace
from unittest.mock import Mock

from backend.core.messaging.wechat_media_delivery import match_moments
from backend.core.messaging.wechat_vision import actions


@pytest.mark.parametrize('reader,opener', [('read_moments', 'open_moments'),
                                          ('read_favorites', 'open_favorites')])
def test_failed_navigation_still_restores_chat(monkeypatch, reader, opener):
    restore = Mock()
    monkeypatch.setattr(actions, opener, Mock(side_effect=actions.SceneNotFound('入口未出现', [])))
    monkeypatch.setattr(actions, 'leave_moments', restore)
    context = SimpleNamespace(frames=[])
    with pytest.raises(actions.SceneNotFound, match='入口未出现'):
        getattr(actions, reader)(context)
    restore.assert_called_once_with(context)


def line(text, x, y, w=120, h=18):
    return {'text': text, 'x': x, 'y': y, 'w': w, 'h': h}


def timeline_page():
    image = np.full((900, 958, 3), 250, np.uint8)
    image[150:350, 530:740] = 90  # one photo of the second post
    lines = [
        line('考勤机器人', 930 - 160, 40),           # cover owner, outside the column
        line('甲', 530, 20), line('3小时前', 530, 70),  # cut-off post above the first footer
        line('乙', 530, 100), line('第一行正文', 530, 124), line('3小时前', 530, 370),
        line('丙', 530, 420), line('只有文字', 530, 444), line('昨天 视频号·某某', 530, 520),
    ]
    return image, lines


def test_parse_moments_page_reads_complete_posts_only():
    posts = actions.parse_moments_page(*timeline_page())
    assert [(p['author'], p['text'], p['time']) for p in posts] == [('乙', '第一行正文', '3小时前'),
                                                                     ('丙', '只有文字', '昨天')]
    assert posts[0]['image_count'] == 1 and not posts[0]['has_video']
    assert posts[1]['has_video'] and posts[1]['image_count'] == 0


def test_parse_moments_page_without_footer_is_empty():
    image, _ = timeline_page()
    assert actions.parse_moments_page(image, [line('乙', 530, 100)]) == []


def test_unsafe_prompt_stops_on_security_text():
    assert actions.unsafe_prompt(['朋友圈', '当前帐号存在安全风险']) == '当前帐号存在安全风险'
    assert actions.unsafe_prompt(['朋友圈', '3小时前']) is None


def test_match_moments_by_author_and_text_prefix():
    gui = [{'author': '乙', 'text': '第一行 正文'}, {'author': '丙', 'text': '新的'}]
    db = [{'author_nickname': '乙', 'content_text': '第一行正文还有更多'}]
    assert match_moments(gui, db) == {'gui': 2, 'db': 1, 'matched': 1}


def test_gui_moment_epoch_relative_labels_only():
    from backend.core.messaging.wechat_media_delivery import gui_moment_epoch
    assert gui_moment_epoch('3分钟前', 10_000) == 10_000 - 180
    assert gui_moment_epoch('2小时前', 10_000) == 10_000 - 7200
    assert gui_moment_epoch('刚刚', 10_000) == 10_000
    assert gui_moment_epoch('10月22日', 10_000) is None


def test_read_moments_prefers_fresh_archive_without_gui(monkeypatch):
    import time
    import pyxllib.autogui.wechat_accounts as accounts
    import backend.core.messaging.wechat_moments as moments
    from backend.core.messaging import wechat_media_delivery as delivery

    monkeypatch.setattr(accounts, 'get_account_storage', lambda account: object())
    monkeypatch.setattr(moments, 'sync_account_moments', lambda storage, **kw: {
        'moments': {'source_written_at': time.time() - 60}})
    monkeypatch.setattr(delivery, 'archive_moments', lambda account, limit=50: [
        {'author': '乙', 'text': '正文', 'published_at': 123}])
    monkeypatch.setattr(delivery, 'hold_resource', lambda *a, **kw: (_ for _ in ()).throw(AssertionError('GUI used')))
    result = delivery.read_moments(sender_account_id='wxid_bot')
    assert result['source'] == 'db' and result['posts'][0]['text'] == '正文'
    assert result['archive']['latest_published_at'] == 123


def test_moments_sync_uses_account_archive_not_device_default(monkeypatch, tmp_path):
    import pyxllib.autogui.wechat_accounts as accounts
    from backend.core.messaging import wechat_archive_storage as archive
    import backend.core.messaging.wechat_moments as moments

    class Storage:
        def __init__(self, root):
            self.root = tmp_path / root
    bot, personal = Storage('bot'), Storage('personal')
    monkeypatch.setattr(accounts, 'list_account_archive_roots', lambda: [tmp_path / 'wxid_bot'])
    monkeypatch.setattr(accounts, 'get_account_storage', lambda account: bot)
    monkeypatch.setattr(archive, 'open_wechat_db_storage', lambda: personal)
    synced = []
    monkeypatch.setattr(moments, 'sync_account_moments', lambda storage, **kw: synced.append(storage) or {'moments': {}})
    assert [item['db_storage'] for item in moments.run_wechat_moments_sync({'account_id': 'wxid_bot'})['accounts']] \
        == [str(bot.root)]
    assert synced == [bot]
    synced.clear()
    moments.run_wechat_moments_sync({})
    assert synced == [bot, personal]


def test_match_moments_ignores_ocr_punctuation_and_misread_author():
    db = [{'author_nickname': '明晓＆晓晓〔人文化成〕', 'content_text': '赞，以自然之道养自然之身[玫瑰]'},
          {'author_nickname': '罗紫绮1314', 'content_text': '瑜伽后的放松，伴随温暖的阳光撒在身上'}]
    gui = [{'author': '明晓&晓晓[人文化成]', 'text': '赞，以自然之道养自然之身'},
           {'author': '瑜伽后的放松，伴随温暖的阳光撒在身上，我感觉', 'text': ''},
           {'author': '路人', 'text': '库里没有'}]
    assert match_moments(gui, db)['matched'] == 2
