import pytest

from backend.core.messaging.wechat_vision import moments, official
from backend.core.messaging.wechat_vision import window as window_module
from types import SimpleNamespace


def line(text, x, y, w=120, h=16):
    return {'text': text, 'x': x, 'y': y, 'w': w, 'h': h}


def test_official_identity_and_follow_are_exact_and_idempotent(monkeypatch):
    page = official.PageText(1, '新智元', official.PROFILE_URL + '?userName=gh_verified&subscribed=0', [])
    assert official.profile_identity(page)['username'] == 'gh_verified'
    context = SimpleNamespace(frames=[])
    # 身份不符时绝不接触 GUI。
    with pytest.raises(ValueError, match='ID'):
        official.ensure_followed(context, page, 'gh_other')
    monkeypatch.setattr(official, 'page_document', lambda *_: object())
    monkeypatch.setattr(official, '_uia_controls', lambda *_: [SimpleNamespace(Name='已关注')])
    monkeypatch.setattr(official, '_click_control', lambda *_: pytest.fail('重复点击关注'))
    assert official.ensure_followed(context, page, 'gh_verified')['changed'] is False


def test_follow_click_once_and_verify_ui(monkeypatch):
    page = official.PageText(1, '量子位', official.PROFILE_URL + '?userName=gh_test&subscribed=0', [])
    clicked = []
    monkeypatch.setattr(official, 'page_document', lambda *_: object())
    monkeypatch.setattr(official, '_uia_controls', lambda *_: [SimpleNamespace(
        Name='已关注' if clicked else '关注', ControlTypeName='ButtonControl')])
    monkeypatch.setattr(official, '_click_control', lambda *_: clicked.append(True))
    result = official.ensure_followed(SimpleNamespace(frames=[], windows=SimpleNamespace()), page, 'gh_test')
    assert result['followed'] and result['changed'] and len(clicked) == 1


def test_history_ignores_pinned_posts():
    items = official.parse_history(['全部', '文章', '置顶', '旧文章', '阅读 100',
                                    '今天', '最新文章', '阅读 20 赞 2'])
    assert [x['title'] for x in items] == ['最新文章']


def test_open_article_merges_overlapping_title_controls(monkeypatch):
    controls = [SimpleNamespace(BoundingRectangle=SimpleNamespace(
        left=x, top=y, right=r, bottom=b)) for x, y, r, b in
        [(1161, 774, 1521, 815), (1161, 775, 1515, 814)]]
    page = official.PageText(1, '账号', official.PROFILE_URL, [(c, '最新文章') for c in controls])
    clicked = []
    ctx = SimpleNamespace(windows=SimpleNamespace(appex_click=lambda *args: clicked.append(args)), frames=[])
    monkeypatch.setattr(official, '_client_point', lambda *_: (100, 100))
    monkeypatch.setattr(official, 'wait_article', lambda *args: {'title': '最新文章'})
    assert official.open_history_article(ctx, page, '最新文章')['title'] == '最新文章'
    assert len(clicked) == 1


def test_article_opened_in_new_owned_window_is_read_without_clicking_again(monkeypatch):
    document = SimpleNamespace(Name='最新文章', GetTextPattern=lambda: SimpleNamespace(
        DocumentRange=SimpleNamespace(GetText=lambda _: '最新文章\n' + '真实正文' * 100)))
    monkeypatch.setattr(official, 'page_document', lambda hwnd, prefix: document if hwnd == 2 else None)
    monkeypatch.setattr(official, '_document_url', lambda _: 'https://mp.weixin.qq.com/s/verified')
    monkeypatch.setattr(official.time, 'sleep', lambda _: None)
    windows = SimpleNamespace(appex_opened=lambda: [1, 2])
    result = official.wait_article(windows, 1, '最新文章', stable=0)
    assert result['observed_url'].endswith('/verified') and '真实正文' in result['text']


def test_article_wait_reports_observed_title_and_rejects_ambiguity(monkeypatch):
    document = SimpleNamespace(Name='别的文章')
    monkeypatch.setattr(official, 'page_document', lambda *args: document)
    windows = SimpleNamespace(appex_opened=lambda: [1])
    with pytest.raises(TimeoutError, match='实际文章标题：别的文章'):
        official.wait_article(windows, 1, '目标文章', timeout=0)
    document.Name = '目标文章'
    windows.appex_opened = lambda: [1, 2]
    with pytest.raises(ValueError, match='多篇同名'):
        official.wait_article(windows, 1, '目标文章', timeout=0)


def test_page_document_stale_tree_is_retryable(monkeypatch):
    def stale(*args):
        raise official.COMError(-2147220991, 'stale', None)
    monkeypatch.setattr(official, '_documents', stale)
    assert official.page_document(1, official.ARTICLE_HOST) is None


def test_title_overlay_is_not_a_second_article():
    assert official.same_title_bounds((1161, 834, 1521, 855), (1161, 835, 1469, 854))
    assert not official.same_title_bounds((1161, 834, 1521, 855), (1161, 934, 1521, 955))


def test_parse_history_dates_titles_stats():
    texts = ['禅佛道', '已关注', '私信', '全部', '文章', '视频号',
             '星期三', '实修\xa0落地\xa0|\xa0第四届', '阅读 1030  赞 32  2个朋友转发',
             '2025年11月15日', '02:44', '解开业力', '阅读 240  赞 13',
             '2025年11月7日', '道场简介', '道场简介', '阅读 973  赞 7', '正在加载...']
    assert official.parse_history(texts) == [
        {'date': '星期三', 'title': '实修 落地 | 第四届', 'reads': '1030', 'likes': '32',
         'stats': '阅读 1030 赞 32 2个朋友转发'},
        {'date': '2025年11月15日', 'title': '解开业力', 'reads': '240', 'likes': '13', 'stats': '阅读 240 赞 13'},
        {'date': '2025年11月7日', 'title': '道场简介', 'reads': '973', 'likes': '7', 'stats': '阅读 973 赞 7'},
    ]


def test_parse_history_other_tabs_and_type_tags():
    texts = ['懒人', '全部', '贴图', '文章', '7月23日', '上线啦！', '阅读 745',
             '2025年7月28日', '向导', '阅读 1079  赞 4', '贴图', '权限向导']
    items = official.parse_history(texts)
    assert [(item['date'], item['title'], item.get('reads')) for item in items] == [
        ('7月23日', '上线啦!', '745'), ('2025年7月28日', '向导', '1079'), ('2025年7月28日', '权限向导', None)]
    assert items[0]['likes'] == ''


def test_folder_accounts_only_when_expanded():
    collapsed = [line('Q 搜索', 76, 44), line('>新的朋友', 77, 141), line('>公众号、服务号', 76, 176),
                 line('>企业微信联系人', 76, 212), line('阿灿', 130, 420)]
    header, rows = official.folder_accounts(collapsed)
    assert header['y'] == 176 and rows == []
    expanded = [line('公众号、服务号', 74, 175), line('11', 307, 179), line('C', 93, 215), line('禅佛道', 131, 258),
                line('D', 94, 359), line('道品空间', 131, 402), line('>企业微信联系人', 78, 1096),
                line('右侧资料', 500, 300)]
    header, rows = official.folder_accounts(expanded)
    assert [row['text'] for row in rows] == ['禅佛道', '道品空间']


def test_same_post_compacts_punctuation_and_prefix():
    post = {'author': '明晓&晓晓〔人文化成〕', 'text': '稻田读书会'}
    assert moments.same_post(post, '明晓＆晓晓〔人文化成〕', '稻田读书会，今天')
    assert not moments.same_post(post, '小马哥', '稻田读书会')
    assert not moments.same_post({'author': '小马哥', 'text': ''}, '小马哥', '金弹子')
    assert moments.same_post({'author': '小马哥', 'text': ''}, '小马哥', '')


@pytest.mark.parametrize('kwargs', [
    {'text': '两行\n正文'}, {'text': '  '}, {'text': '正文', 'visibility': 'friends'},
    {'text': '正文', 'images': ['missing.png']}])
def test_post_moment_rejects_bad_input_before_any_gui(kwargs):
    class NoGui:
        windows = None

        def __getattr__(self, name):
            raise AssertionError(f'GUI touched: {name}')
    with pytest.raises(ValueError):
        moments.post_moment(NoGui(), kwargs.pop('text'), **kwargs)


def test_appex_pages_closes_only_new_windows(monkeypatch):
    present = {1, 2}
    closed = []
    monkeypatch.setattr(window_module, 'appex_windows', lambda: set(present))
    monkeypatch.setattr(window_module, 'require_gui_lease', lambda: None)
    import win32gui
    monkeypatch.setattr(win32gui, 'PostMessage', lambda hwnd, *_: (closed.append(hwnd), present.discard(hwnd)))
    windows = window_module.WeChatWindows('wxid', 1, 100)
    windows.appex_baseline = {1, 2}
    with windows.appex_pages():
        present.add(3)
        windows.guard_appex()  # suspended inside: the page is the point
        assert windows.appex_opened() == [3]
    assert closed == [3] and windows.appex_baseline == {1, 2}
    with pytest.raises(RuntimeError):
        windows.appex_opened()
