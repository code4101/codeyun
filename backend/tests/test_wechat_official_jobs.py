from types import SimpleNamespace

import pytest

from backend.core.messaging import wechat_social as social
from backend.core.messaging.wechat_official_jobs import run_official_articles


PAYLOAD = {'account_id': 'wxid_robot', 'name': '新智元', 'expected_username': 'gh_verified', 'max_items': 2}


@pytest.mark.parametrize('changes', [
    {'name': ' '}, {'expected_username': None}, {'expected_username': 'wrong'},
    {'max_items': True}, {'max_items': 0}, {'max_items': 11},
])
def test_invalid_official_read_rejected_before_gui(monkeypatch, changes):
    monkeypatch.setattr(social, '_run_gui', lambda *args, **kwargs: pytest.fail('GUI must not be touched'))
    payload = {**PAYLOAD, **changes}
    with pytest.raises(ValueError):
        social.read_latest_official_articles(payload['name'], sender_account_id=payload['account_id'],
            expected_username=payload['expected_username'], max_items=payload['max_items'])


def test_official_job_returns_manifest_and_reports_progress_without_copying_bodies(monkeypatch):
    beats = []
    context = SimpleNamespace(raise_if_cancelled=lambda: None, heartbeat=lambda **kwargs: beats.append(kwargs))
    def read(name, **kwargs):
        kwargs['cancel_check']()
        kwargs['progress'](0, 1, '真实文章')
        kwargs['progress'](1, 1, '')
        return {'username': kwargs['expected_username'], 'articles': [
            {'title': '真实文章', 'text': '正文' * 5000, 'stored_path': 'cached.json', 'url': 'https://mp.weixin.qq.com/s/id'}]}
    monkeypatch.setattr(social, 'read_latest_official_articles', read)
    result = run_official_articles(context, PAYLOAD)
    assert result['articles'][0]['text_chars'] == 10_000
    assert 'text' not in result['articles'][0]
    assert result['articles'][0]['stored_path'] == 'cached.json'
    assert beats[-1]['progress_current'] == beats[-1]['progress_total'] == 1


def test_cancelled_job_never_enters_gui(monkeypatch):
    class Cancelled(RuntimeError):
        pass
    def cancel():
        raise Cancelled()
    context = SimpleNamespace(raise_if_cancelled=cancel)
    monkeypatch.setattr(social, 'read_latest_official_articles', lambda *args, **kwargs: pytest.fail('cancelled'))
    with pytest.raises(Cancelled):
        run_official_articles(context, PAYLOAD)


def test_partial_job_keeps_success_manifest_and_reports_incomplete(monkeypatch):
    beats = []
    context = SimpleNamespace(raise_if_cancelled=lambda: None, heartbeat=lambda **kw: beats.append(kw))
    monkeypatch.setattr(social, 'read_latest_official_articles', lambda *a, **k: {
        'complete': False, 'error': 'page timeout', 'pending_titles': ['second'],
        'articles': [{'title': 'first', 'text': 'cached body', 'stored_path': 'cache.json'}]})
    result = run_official_articles(context, PAYLOAD)
    assert result['complete'] is False and result['pending_titles'] == ['second']
    assert result['articles'][0]['stored_path'] == 'cache.json' and 'text' not in result['articles'][0]
    assert beats[-1]['stage'] == 'official-partial'
    assert beats[-1]['progress_current'] == 1 and beats[-1]['progress_total'] == 2


def test_different_official_targets_and_counts_have_distinct_job_identity():
    from backend.core.jobs.local_runtime import get_local_job_spec
    spec = get_local_job_spec('wechat.official-articles')
    assert spec.cancellable and not spec.user_submittable
    assert len({spec.resource_key(payload) for payload in [PAYLOAD,
        {**PAYLOAD, 'expected_username': 'gh_other'}, {**PAYLOAD, 'account_id': 'wxid_other'},
        {**PAYLOAD, 'max_items': 1}]}) == 4


def test_official_api_queues_once_and_requires_local_owner(monkeypatch):
    from fastapi import HTTPException
    from backend.api.routes.messaging import wechat_archive as api
    calls = []
    monkeypatch.setattr(api, 'submit_local_job_once', lambda **kwargs: (calls.append(kwargs) or 'run', False))
    monkeypatch.setattr(api, 'serialize_local_job_run', lambda run: {'id': run, 'status': 'running'})
    request = api.WeChatOfficialArticlesRequest(**PAYLOAD)
    with pytest.raises(HTTPException) as captured:
        api.queue_official_articles(request, SimpleNamespace(id=1, is_superuser=False))
    assert captured.value.status_code == 403 and not calls
    assert api.queue_official_articles(request, SimpleNamespace(id=1, is_superuser=True)) == {
        'id': 'run', 'status': 'running', 'created': False}
    assert calls[0] == {'job_type': 'wechat.official-articles', 'payload': PAYLOAD, 'user_id': 1}
