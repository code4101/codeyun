import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from backend.core.skilldep_materials.sites import biligame_music_resume as adapter


class Response:
    def __init__(self, data, status=200, headers=None):
        self.body = json.dumps(data).encode() if isinstance(data, dict) else data
        self.status_code, self.headers = status, headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def iter_content(self, size):
        yield self.body


class Session:
    def __init__(self, responses):
        self.responses, self.calls, self.headers = iter(responses), [], {}

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return next(self.responses)

    def close(self):
        pass


class Registry:
    device_id, device_name = 'test-device', 'test'

    def __init__(self):
        self.records, self.blocks = [], []

    def site_blocks(self):
        return {}

    def put_site_block(self, site, reason):
        self.blocks.append((site, reason))
        return {'active': True}

    def register(self, mid, record):
        self.records.append(record)

    def acquisitions(self, mid):
        return self.records[-1:]


def config(tmp_path):
    cfg = adapter.read_json(adapter.CONFIG, {})
    cfg['sections'] = [s for s in cfg['sections'] if s['name'] == 'md-Muse Dash']
    cfg['out_dir'] = str(tmp_path)
    return cfg


def listing(ids, cursor=None):
    data = {'query': {'allpages': [{'pageid': i, 'ns': 0, 'title': f'曲目{i}'} for i in ids]}}
    if cursor:
        data['continue'] = {'apcontinue': cursor, 'continue': '-||'}
    return Response(data)


HTML = '<div class="mw-parser-output"><h2>曲目信息</h2><p>目标音游的真实条目正文。</p></div>'.encode()


def test_continuation_after_50_and_existing_payload_is_not_requested(tmp_path):
    cfg = config(tmp_path)
    registry = Registry()
    # Seed 50 first-round pages; allpages items intentionally have no `url` field.
    crawler = adapter.Resume(cfg, tmp_path, registry=registry, session=Session([]))
    for i in range(1, 51):
        url = cfg['sections'][0]['article_url'].replace('{pageid}', str(i))
        rel = f'files/md-Muse Dash/md-{i}.html'
        crawler.write(rel, HTML)
        crawler.write(rel[:-5] + '.txt', b'original first round')
        crawler.manifest['files'][url] = {
            'path': rel, 'size_bytes': len(HTML), 'sha256': hashlib.sha256(HTML).hexdigest(),
            'text_path': rel[:-5] + '.txt', 'text_bytes': len(b'original first round')}
    crawler.save()
    original = (tmp_path / 'files/md-Muse Dash/md-1.html').read_bytes()
    session = Session([listing(range(1, 51), '第51首'), listing([51]), Response(HTML)])
    waits = []
    result = adapter.Resume(cfg, tmp_path, registry=registry, session=session, sleep=waits.append).run()
    assert result['registered'] and result['status'] == 'downloaded'
    assert result['files'] == 51 and len(session.calls) == 3
    assert parse_qs(urlsplit(session.calls[1][0]).query)['apcontinue'] == ['第51首']
    assert all(10 <= wait <= 20 for wait in waits)
    assert all(call[1]['allow_redirects'] is False for call in session.calls)
    assert (tmp_path / 'files/md-Muse Dash/md-1.html').read_bytes() == original
    assert registry.records[-1]['manifest_sha256'] == adapter.sha256_file(tmp_path / 'manifest.json')


def test_trial_budget_keeps_pending_detail_and_never_registers(tmp_path):
    cfg, registry = config(tmp_path), Registry()
    session = Session([listing([1, 2]), Response(HTML)])
    first = adapter.Resume(cfg, tmp_path, registry=registry, trial_limit=2,
                           session=session, sleep=lambda _: None).run()
    assert first['exit'] == 0 and first['requests'] == 2 and first['files'] == 1
    assert first['state']['sections']['md-Muse Dash']['pending'][0]['pageid'] == 2
    assert not registry.records
    assert json.loads((tmp_path / 'lists/md.json').read_bytes())['query']['allpages']
    second_session = Session([Response(HTML)])
    second = adapter.Resume(cfg, tmp_path, registry=registry, trial_limit=1,
                            session=second_session, sleep=lambda _: None).run()
    assert second['files'] == 2 and second['requests'] == 1
    assert 'curid=2' in second_session.calls[0][0]
    assert not registry.records


@pytest.mark.parametrize('response', [Response({}, 429), Response({'error': {'code': 'ratelimited'}})])
def test_throttle_stops_entire_run_and_trips(tmp_path, response):
    registry, session = Registry(), Session([response])
    result = adapter.Resume(config(tmp_path), tmp_path, registry=registry,
                            trial_limit=3, session=session).run()
    assert result['exit'] != 0 and result['requests'] == 1
    assert len(registry.blocks) == 1 and not registry.records
    assert not (tmp_path / 'lists/md.json').exists()


@pytest.mark.parametrize('html', [b'<html><title>Error</title></html>',
                                 b'<div class="mw-parser-output"></div>',
                                 b'<div class="mw-parser-output"><div class="noarticletext">Missing</div></div>'])
def test_invalid_detail_is_gap_not_payload(tmp_path, html):
    session, registry = Session([listing([1]), Response(html)]), Registry()
    result = adapter.Resume(config(tmp_path), tmp_path, registry=registry,
                            session=session, sleep=lambda _: None).run()
    assert result['status'] == 'partial' and result['files'] == 0
    assert result['registered'] and '失败 1' in result['scope']['note']
    assert not (tmp_path / 'files').exists()


@pytest.mark.parametrize('response', [Response(b'<form><input type="password"></form>'),
                                    Response({'error': {'code': 'readapidenied'}}),
                                    Response(b'<html>Please complete captcha</html>')])
def test_login_or_challenge_nonzero_without_saving_response(tmp_path, response):
    session, registry = Session([response]), Registry()
    result = adapter.Resume(config(tmp_path), tmp_path, trial_limit=3,
                            registry=registry, session=session).run()
    assert result['exit'] != 0 and len(session.calls) == 1
    assert not (tmp_path / 'lists').exists() and not registry.blocks


def test_portal_redirect_remains_partial_and_does_not_follow(tmp_path):
    registry = Registry()
    session = Session([Response(b'', 301, {'Location': '/wiki/首页'})])
    result = adapter.Resume(config(tmp_path), tmp_path, registry=registry, session=session).run()
    assert result['status'] == 'partial' and result['registered']
    assert len(session.calls) == 1 and '/wiki/首页' in result['scope']['note']


def test_cap_keeps_pending_and_records_remaining_scope(tmp_path, monkeypatch):
    registry, session = Registry(), Session([listing([1]), Response(HTML)])
    monkeypatch.setattr(adapter, 'CAP', 1024 ** 2)
    result = adapter.Resume(config(tmp_path), tmp_path, registry=registry,
                            session=session, sleep=lambda _: None).run()
    assert result['status'] == 'partial' and result['registered'] and result['files'] == 0
    assert result['state']['status'] == 'max_bytes'
    assert result['state']['sections']['md-Muse Dash']['pending'][0]['pageid'] == 1
    assert '剩余预算' in result['scope']['note'] and '待采 1' in result['scope']['note']
