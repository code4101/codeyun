import json

import pytest

from backend.core.skilldep_materials import api_finalize as af, content_api as api


def test_connection_failures_are_bounded_and_read_timeouts_are_not_replayed(monkeypatch):
    calls = []
    monkeypatch.setattr(api.time, 'sleep', lambda _: None)

    def fail(*args, **kwargs):
        calls.append(kwargs)
        raise api.requests.exceptions.SSLError('handshake EOF')

    monkeypatch.setattr(api.requests, 'post', fail)
    with pytest.raises(api.requests.exceptions.SSLError):
        api.post_judgment('https://api.openai.com/v1/chat/completions', json={'model': 'fixed'})
    assert len(calls) == 3 and all(c['json']['model'] == 'fixed' for c in calls)
    calls.clear()

    def read_timeout(*args, **kwargs):
        calls.append(kwargs)
        raise api.requests.exceptions.ReadTimeout('response unknown')

    monkeypatch.setattr(api.requests, 'post', read_timeout)
    with pytest.raises(api.requests.exceptions.ReadTimeout):
        api.post_judgment('https://api.openai.com/v1/chat/completions')
    assert len(calls) == 1


def test_organizer_retry_preserves_history_and_excludes_accepted_or_busy(tmp_path, monkeypatch):
    from backend.core.skilldep_materials import auto_finalize_queue as q
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path)
    report = {'items': [{'material_id': 'sd-one'}], 'busy': []}
    monkeypatch.setattr(q, 'scan', lambda hub: report)
    q.save_state(tmp_path, {'materials': {'sd-one': {
        'failures': 3, 'needs_attention': True, 'attention_reported': True}}})
    assert q.retry_material('sd-one', reason='network repaired')['rearmed']
    assert q.load_state(tmp_path)['materials']['sd-one'] == {'failures': 0, 'needs_attention': False}
    assert json.loads((tmp_path / 'queue.jsonl').read_text())['previous']['failures'] == 3
    report['items'] = []
    with pytest.raises(ValueError, match='candidate'):
        q.retry_material('sd-accepted', reason='retry')
    report['busy'] = ['running']
    with pytest.raises(ValueError, match='running'):
        q.retry_material('sd-one', reason='retry')


def test_http_judgment_is_cached_and_never_sends_tools(monkeypatch, tmp_path):
    from backend.core.ai import system_resources as system_ai_resources
    monkeypatch.setattr(system_ai_resources, 'resolve_system_ai_resource', lambda **kw: {
        'base_url': 'https://api.openai.com/v1', 'api_key': 'test-only'})
    calls = []

    class Response:
        ok = True
        status_code = 200

        def json(self):
            return {'choices': [{'message': {'content': json.dumps({
                'usable': True, 'title': '正文', 'reason': '有独立正文'})}}]}

    def post(url, **kw):
        calls.append(kw['json'])
        return Response()

    monkeypatch.setattr(api.requests, 'post', post)
    first = api.judge_document('正文', '标题', cache_dir=tmp_path)
    assert first['usable'] and not first['cached']
    assert api.judge_document('正文', '标题', cache_dir=tmp_path, allow_request=False)['cached']
    with pytest.raises(api.BudgetReached):
        api.judge_document('新正文', '标题', cache_dir=tmp_path, allow_request=False)
    assert len(calls) == 1 and 'tools' not in calls[0]
    assert calls[0]['response_format']['json_schema']['strict'] is True


@pytest.mark.parametrize('failure', ['tls', 'timeout', 429, 503, 401])
def test_transient_api_failures_defer_but_authentication_fails(monkeypatch, tmp_path, failure):
    from backend.core.ai import system_resources as system_ai_resources
    monkeypatch.setattr(system_ai_resources, 'resolve_system_ai_resource', lambda **kw: {
        'base_url': 'https://api.openai.com/v1', 'api_key': 'test-only'})

    def post(*a, **kw):
        if failure == 'tls':
            raise api.requests.exceptions.SSLError('EOF')
        if failure == 'timeout':
            raise api.requests.exceptions.ReadTimeout('unknown response')
        from types import SimpleNamespace
        return SimpleNamespace(ok=False, status_code=failure)

    monkeypatch.setattr(api, 'post_judgment', post)
    expected = api.TransportDeferred if failure != 401 else RuntimeError
    with pytest.raises(expected) as error:
        api.judge_document('正文', '标题', cache_dir=tmp_path)
    if failure == 401:
        assert not isinstance(error.value, api.TransportDeferred)
    assert not list(tmp_path.glob('*.json'))


def test_deferred_batch_preserves_failure_budget(monkeypatch, tmp_path):
    from backend.core.skilldep_materials import auto_finalize_queue as q
    from types import SimpleNamespace
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path)
    monkeypatch.setattr(q, 'scan', lambda hub: {'items': [{
        'material_id': 'sd-one', 'name': 'one', 'tier': 'api', 'reason': 'test',
        'local_dir': str(tmp_path), 'needs_attention': False}], 'busy': []})
    monkeypatch.setattr(q.subprocess, 'run', lambda *a, **kw: SimpleNamespace(
        returncode=75, stdout='transient; resume next tick', stderr=''))
    q.save_state(tmp_path, {'materials': {'sd-one': {'failures': 2}}})
    for _ in range(4):
        assert q.run_one(hub=object())['processed']['event'] == 'deferred'
    assert q.load_state(tmp_path)['materials']['sd-one']['failures'] == 2


def test_native_html_preserves_bytes_and_excludes_listing(monkeypatch, tmp_path):
    original = tmp_path / 'originals' / 'sd-one' / 'files'
    original.mkdir(parents=True)
    body = ('<html><title>原始标题</title><body><article>' + '这是正文内容。' * 60 + '</article></body></html>').encode()
    (original / 'article.html').write_bytes(body)
    (original / 'listing.html').write_bytes(b'<html><body><a href="/">link</a></body></html>')
    monkeypatch.setattr(af, 'judge_document', lambda *a, **kw: {
        'usable': True, 'title': '中文正文', 'reason': '正文', 'cached': False})
    result = af.finalize('sd-one', tmp_path, cache_dir=tmp_path / 'cache')
    assert result['status'] == 'verified'
    assert (tmp_path / 'data' / '中文正文.html').read_bytes() == body
    assert not (original / 'article.html').exists()
    assert (original / 'listing.html').exists()
    assert json.loads((tmp_path / 'manifest.json').read_text(encoding='utf-8'))['status'] == 'finalized'
    # Idempotent retry verifies rather than rewriting the package.
    assert af.finalize('sd-one', tmp_path, cache_dir=tmp_path / 'cache')['status'] == 'verified'


def test_unknown_formats_and_accepted_packages_fail_closed(monkeypatch, tmp_path):
    (tmp_path / 'originals').mkdir()
    (tmp_path / 'originals' / 'payload.json').write_text('{"x":1}')
    with pytest.raises(ValueError, match='dedicated'):
        af.finalize('sd-one', tmp_path, cache_dir=tmp_path / 'cache')

    assert not (tmp_path / 'manifest.json').exists()
    monkeypatch.setattr(af, 'ensure_not_accepted', lambda *a: (_ for _ in ()).throw(ValueError('accepted')))
    with pytest.raises(ValueError, match='accepted'):
        af.finalize('sd-one', tmp_path, cache_dir=tmp_path / 'cache')


def test_adopt_download_checks_hash_before_moving_and_keeps_single_copy(tmp_path):
    staging, final = tmp_path / 'staging', tmp_path / 'final'
    source = staging / 'sd-one'
    source.mkdir(parents=True)
    (source / 'input.pdf').write_bytes(b'%PDF-original')
    manifest = source / 'manifest.json'
    manifest.write_text(json.dumps({'material_id': 'sd-one', 'files': {'one': {
        'path': 'input.pdf', 'sha256': af.sha256_file(source / 'input.pdf')}}}), encoding='utf-8')
    record = {'device_id': 'local', 'availability': 'windows_local', 'path': str(source),
              'manifest_sha256': 'wrong'}

    class Hub:
        device_id = 'local'

        def acquisitions(self, mid):
            return [record]

    target = final / 'domain' / 'package_sd-one'
    with pytest.raises(ValueError, match='hash'):
        af.adopt_download(Hub(), 'sd-one', target, staging_root=staging, final_root=final)
    assert source.exists() and not target.exists()
    record['manifest_sha256'] = af.sha256_file(manifest)
    af.adopt_download(Hub(), 'sd-one', target, staging_root=staging, final_root=final)
    assert not source.exists()
    assert (target / 'originals' / 'sd-one' / 'input.pdf').read_bytes() == b'%PDF-original'
