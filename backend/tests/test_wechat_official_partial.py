from types import SimpleNamespace
import pytest
from backend.core.messaging import wechat_social as api, wechat_articles as cache
from backend.core.messaging.wechat_vision import official


@pytest.fixture
def batch(monkeypatch):
    opened = []
    monkeypatch.setattr(api, '_run_gui', lambda account, owner, action, **k: action(SimpleNamespace()))
    monkeypatch.setattr(official, 'search_official_profile', lambda *a: object())
    monkeypatch.setattr(official, 'profile_identity', lambda *a: {'username': 'gh_test'})
    monkeypatch.setattr(official, 'read_history', lambda *a, **k: [{'title': title} for title in ('one', 'two', 'three')])
    def read(context, page, title):
        opened.append(title)
        if title == 'two':
            raise TimeoutError('article page missing')
        return {'title': title, 'observed_url': 'https://mp.weixin.qq.com/s/test', 'text': 'original body'}
    monkeypatch.setattr(official, 'open_history_article', read)
    monkeypatch.setattr(cache, 'record_browser_article', lambda url, text, **k: {
        'title': k['title'], 'text': text, 'stored_path': 'cached.json'})
    return opened


def test_partial_batch_keeps_cached_articles_and_explicit_remaining_titles(batch):
    result = api.read_latest_official_articles('测试', sender_account_id='wxid_bot', expected_username='gh_test')
    assert result['complete'] is False and result['pending_titles'] == ['two', 'three']
    assert [a['title'] for a in result['articles']] == ['one']
    assert result['articles'][0]['stored_path'] == 'cached.json'
    assert batch == ['one', 'two'] and 'article page missing' in result['error']


def test_cancellation_between_articles_stays_cancellation_instead_of_partial_success(batch):
    calls = []
    def check():
        calls.append(True)
        if len(calls) == 3:
            raise InterruptedError('owner cancelled')
    with pytest.raises(InterruptedError, match='owner cancelled'):
        api.read_latest_official_articles('测试', sender_account_id='wxid_bot', expected_username='gh_test', cancel_check=check)
    assert batch == ['one']


def test_first_article_failure_remains_failed_instead_of_empty_success(batch, monkeypatch):
    def fail(*a):
        raise TimeoutError('first page unavailable')
    monkeypatch.setattr(official, 'open_history_article', fail)
    with pytest.raises(TimeoutError, match='first page unavailable'):
        api.read_latest_official_articles('测试', sender_account_id='wxid_bot', expected_username='gh_test')


def test_empty_history_never_claims_latest_articles_complete(batch, monkeypatch):
    monkeypatch.setattr(official, 'read_history', lambda *a, **kw: [])
    with pytest.raises(ValueError, match='历史列表未读取到文章'):
        api.read_latest_official_articles('测试', sender_account_id='wxid_bot', expected_username='gh_test')
    assert batch == []


def test_first_article_reopens_and_rechecks_profile_after_history_scroll(batch, monkeypatch):
    searches = []
    def search(*args):
        page = object()
        searches.append(page)
        return page
    monkeypatch.setattr(official, 'search_official_profile', search)
    monkeypatch.setattr(official, 'read_history', lambda *a, **kw: [{'title': 'one'}])
    original = official.open_history_article
    def open_article(context, page, title):
        assert len(searches) == 2 and page is searches[-1] and page is not searches[0]
        return original(context, page, title)
    monkeypatch.setattr(official, 'open_history_article', open_article)
    result = api.read_latest_official_articles('测试', sender_account_id='wxid_bot', expected_username='gh_test')
    assert result['complete'] and batch == ['one']


def test_profile_changed_after_history_read_never_opens_first_article(batch, monkeypatch):
    identities = iter(['gh_test', 'gh_other'])
    monkeypatch.setattr(official, 'profile_identity', lambda *a: {'username': next(identities)})
    with pytest.raises(ValueError, match='公众号身份发生变化'):
        api.read_latest_official_articles('测试', sender_account_id='wxid_bot', expected_username='gh_test')
    assert batch == []


def test_same_title_on_different_dates_is_not_silently_read_twice(batch, monkeypatch):
    monkeypatch.setattr(official, 'read_history', lambda *a, **kw: [
        {'date': '今天', 'title': 'same title'}, {'date': '昨天', 'title': 'same  title'}])
    with pytest.raises(ValueError, match='同名文章'):
        api.read_latest_official_articles('测试', sender_account_id='wxid_bot', expected_username='gh_test')
    assert batch == []


def test_history_merges_virtual_pages_with_equal_lengths(monkeypatch):
    from backend.core.devices import window_capture_preview
    monkeypatch.setattr(window_capture_preview, 'get_capture_rect', lambda *a: (0, 0, 800, 600))
    monkeypatch.setattr(official.time, 'sleep', lambda *a: None)
    def page(title):
        return SimpleNamespace(hwnd=1, controls=[(None, s) for s in ['全部', '今天', title]])
    pages = iter([page('second'), page('second'), page('third')])
    monkeypatch.setattr(official, 'page_document', lambda *a: object())
    monkeypatch.setattr(official, 'page_texts', lambda *a: next(pages))
    context = SimpleNamespace(windows=SimpleNamespace(appex_scroll=lambda *a: None))
    items = official.read_history(context, page('first'), max_items=3)
    assert [item['title'] for item in items] == ['first', 'second', 'third']


def test_provider_cancellation_after_cached_article_is_never_partial_success(batch, monkeypatch):
    original = official.open_history_article
    def read(context, page, title):
        if title == 'two':
            raise InterruptedError('GUI owner cancelled during read')
        return original(context, page, title)
    monkeypatch.setattr(official, 'open_history_article', read)
    with pytest.raises(InterruptedError, match='GUI owner cancelled'):
        api.read_latest_official_articles('测试', sender_account_id='wxid_bot', expected_username='gh_test')
    assert batch == ['one']


def test_durable_job_cancellation_during_second_read_is_not_partial_result(batch, monkeypatch):
    from backend.core.jobs.local_runtime import LocalJobCancelledError
    cancelled = []
    error = LocalJobCancelledError('cancelled in native input gate')
    original = official.open_history_article
    def check():
        if cancelled:
            raise error
    def read(context, page, title):
        if title == 'two':
            cancelled.append(True)
            check()
        return original(context, page, title)
    monkeypatch.setattr(official, 'open_history_article', read)
    with pytest.raises(LocalJobCancelledError) as captured:
        api.read_latest_official_articles('测试', sender_account_id='wxid_bot',
            expected_username='gh_test', cancel_check=check)
    assert captured.value is error and batch == ['one']
