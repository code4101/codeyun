import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from backend.core.skilldep_materials.sites import sd_89906b43fe1b as mod


class Hub:
    device_id, device_name = 'test', 'Test'

    def __init__(self):
        self.records = []
        self.blocks = []

    def site_blocks(self):
        return {}

    def put_site_block(self, site, reason):
        self.blocks.append((site, reason))
        return {}

    def acquisitions(self, mid):
        return self.records[-1:]

    def register(self, mid, record):
        self.records.append(record)


XML = ('<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/">'
       '<page><title>策略页</title><ns>0</ns><id>123</id><revision><text>实际正文</text>'
       '</revision></page></mediawiki>')


class Response:
    headers = {}

    def __init__(self, data=None, *, status=200, raw=None):
        self.status_code = status
        if data and (data.get('query') or {}).get('export'):
            data['query'].setdefault('pages', [{'pageid': 123, 'ns': 0, 'title': '策略页'}])
        self.body = raw if raw is not None else json.dumps(data).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def iter_content(self, size):
        yield self.body

    def raise_for_status(self):
        assert self.status_code == 200


class Session:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.urls = []

    def get(self, url, **kwargs):
        assert kwargs['allow_redirects'] is False
        self.urls.append(url)
        return next(self.responses)


def seed(root):
    root.mkdir()
    payload = XML.encode()
    (root / 'first.xml').write_bytes(payload)
    manifest = {'material_id': mod.MATERIAL_ID, 'files': {
        'arknights#export#0': {'path': 'first.xml', 'size_bytes': len(payload),
                             'sha256': hashlib.sha256(payload).hexdigest(), 'next': '续采游标', 'pages': 1}},
        'selection': {'arknights': {'error': '无 export'}, 'done-site': {'done': True},
                      'empty-site': {'done': True, 'skip': '空站'}}}
    mod.write_json(root / 'manifest.json', manifest)
    return manifest


def make(tmp_path, monkeypatch, *, trial=None, max_bytes=mod.MAX_BYTES, max_requests=None):
    official = tmp_path / 'official'
    seed(official)
    monkeypatch.setattr(mod.time, 'sleep', lambda _: None)
    hub = Hub()
    crawler = mod.Crawler(hub, official, tmp_path / 'trial' if trial else official,
                          trial=trial, max_bytes=max_bytes, max_requests=max_requests)
    return crawler, hub


def test_trial_uses_saved_cursor_and_keeps_official_untouched(tmp_path, monkeypatch):
    crawler, hub = make(tmp_path, monkeypatch, trial=1)
    before = (crawler.official / 'manifest.json').read_bytes()
    crawler.session = Session([Response({'query': {'export': XML}, 'continue': {'gapcontinue': '下一页'}})])
    crawler.crawl()
    result = crawler.finish('', 0)
    query = parse_qs(urlsplit(crawler.session.urls[0]).query)
    assert query['gapcontinue'] == ['续采游标'] and query['gaplimit'] == ['5']
    assert crawler.requests == 1 and not hub.records
    assert (crawler.official / 'manifest.json').read_bytes() == before
    assert '实际正文' in json.loads((crawler.out / 'response.json').read_text('utf-8'))['query']['export']
    assert result['status'] == 'partial'


def test_finish_clears_stale_error_and_registers_readback(tmp_path, monkeypatch):
    crawler, hub = make(tmp_path, monkeypatch)
    crawler.session = Session([Response({'query': {'export': XML}})])
    crawler.crawl()
    result = crawler.finish('', 0)
    assert result['registered'] and result['status'] == 'downloaded'
    manifest = json.loads((crawler.out / 'manifest.json').read_text('utf-8'))
    assert manifest['selection']['arknights']['done']
    assert 'error' not in manifest['selection']['arknights']
    assert manifest['selection']['done-site'] == {'done': True}
    assert manifest['selection']['empty-site']['skip'] == '空站'
    assert hub.records[-1]['manifest_sha256'] == mod.sha256_file(crawler.out / 'manifest.json')
    assert mod.resume_position(manifest, crawler.out) == (2, None, True)


@pytest.mark.parametrize('response,code', [
    (Response(status=403, raw=b'forbidden'), 2),
    (Response(status=412, raw=b'blocked'), 2),
    (Response(raw='访问过于频繁'.encode()), 2),
    (Response(raw=b'<html>captcha</html>'), 3),
    (Response({'error': {'code': 'readapidenied'}}), 3),
])
def test_access_gates_stop_without_payload(tmp_path, monkeypatch, response, code):
    crawler, hub = make(tmp_path, monkeypatch, trial=1)
    crawler.session = Session([response])
    with pytest.raises(mod.Stop) as caught:
        crawler.crawl()
    assert caught.value.code == code
    assert bool(hub.blocks) == (code == 2)
    assert crawler.new_bytes == 0 and crawler.requests == 1


def test_missing_export_never_exceeds_trial_budget(tmp_path, monkeypatch):
    crawler, _ = make(tmp_path, monkeypatch, trial=1)
    crawler.session = Session([Response({'query': {}})])
    with pytest.raises(mod.Stop, match='请求数上限'):
        crawler.crawl()
    assert crawler.requests == 1 and crawler.cursor == '续采游标' and crawler.new_bytes == 0


def test_cap_preserves_cursor_and_registers_remaining_scope(tmp_path, monkeypatch):
    crawler, hub = make(tmp_path, monkeypatch)
    crawler.max_bytes = crawler.used() + 1
    crawler.session = Session([Response({'query': {'export': XML}})])
    with pytest.raises(mod.Stop) as caught:
        crawler.crawl()
    assert caught.value.code == 4
    result = crawler.finish(str(caught.value), 4)
    assert result['registered'] and result['status'] == 'partial'
    assert '20GB' in hub.records[-1]['scope']['note']
    assert '续采游标' in hub.records[-1]['scope']['note']
    assert 'arknights#export#1' not in crawler.m['files']


def test_existing_corruption_is_not_redownloaded(tmp_path):
    official = tmp_path / 'official'
    manifest = seed(official)
    (official / 'first.xml').write_bytes(b'corrupt')
    with pytest.raises(ValueError, match='校验失败'):
        mod.resume_position(manifest, official)


def test_partial_xml_export_does_not_advance_cursor(tmp_path, monkeypatch):
    crawler, _ = make(tmp_path, monkeypatch, trial=1)
    crawler.session = Session([Response({'query': {'export': XML, 'pages': [{'pageid': 456}]},
                                        'continue': {'gapcontinue': 'would-skip-page'}})])
    with pytest.raises(mod.Stop, match='不一致'):
        crawler.crawl()
    assert crawler.cursor == '续采游标' and crawler.new_bytes == 0
