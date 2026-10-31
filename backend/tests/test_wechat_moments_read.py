import numpy as np

from backend.core.messaging.wechat_media_delivery import match_moments
from backend.core.messaging.wechat_vision import actions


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
