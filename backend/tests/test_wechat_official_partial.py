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
