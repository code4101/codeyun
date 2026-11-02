import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import requests

from backend.core.skilldep_materials.sites import sd_c5d4b9d51862 as adapter


XML = ('<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/">'
       '<page><title>目标角色</title><ns>0</ns><id>2</id><revision>'
       '<text>角色技能与剧情正文</text></revision></page></mediawiki>')


class Registry:
    device_id = 'test'
    device_name = 'test'

    def __init__(self):
        self.records = []
        self.blocks = []

    def site_blocks(self):
        return {}

    def put_site_block(self, site, reason):
        self.blocks.append((site, reason))
        return {'active': True}

    def acquisitions(self, material_id):
        return self.records[-1:]

    def register(self, material_id, record):
        self.records.append(record)
        return record


def first_round(tmp_path):
    out = tmp_path / 'official'
    body = XML.encode()
    file = out / 'files/blhx/export-0000.xml'
    file.parent.mkdir(parents=True)
    file.write_bytes(body)
    manifest = {'material_id': adapter.MATERIAL_ID, 'files': {'blhx#export#0': {
        'path': 'files/blhx/export-0000.xml', 'size_bytes': len(body),
        'sha256': hashlib.sha256(body).hexdigest(), 'next': '首轮断点', 'pages': 1}},
        'selection': {'blhx': {'error': '旧错误'}, 'pcr': {'error': '旧错误'},
                      'ba': {'done': True, 'skip': '空站'}}}
    adapter.write_json(out / 'manifest.json', manifest)
    return out


def response(data=None, status=200, body=None):
    resp = requests.Response()
    resp.status_code = status
    resp._content = body if body is not None else json.dumps(data).encode()
    resp.headers['Content-Type'] = 'application/json'
    return resp


def test_trial_resumes_cursor_and_isolates_all_writes(tmp_path, monkeypatch):
    official = first_round(tmp_path)
    before = (official / 'manifest.json').read_bytes()
    registry = Registry()
    crawler = adapter.Resume(official, tmp_path / 'trial', registry, trial=True,
                             request_limit=1, max_bytes=adapter.MAX_BYTES)
    urls = []

    def get(url, **kwargs):
        urls.append(url)
        assert kwargs['allow_redirects'] is False
        return response({'query': {'export': XML}, 'continue': {'gapcontinue': '后续'}})

    monkeypatch.setattr(crawler.session, 'get', get)
    result = crawler.run()
    assert crawler.code == 0 and result['requests'] == 1
    assert parse_qs(urlsplit(urls[0]).query)['gapcontinue'] == ['首轮断点']
    assert (official / 'manifest.json').read_bytes() == before
    assert not registry.records
    pages = json.loads((tmp_path / 'trial/blhx-pages.json').read_text('utf-8'))
    assert pages['pages'][0]['wikitext'] == '角色技能与剧情正文'
    assert (tmp_path / 'trial/files/blhx/export-0001.xml').is_file()


def test_throttle_trips_and_never_sends_another_request(tmp_path, monkeypatch):
    official = first_round(tmp_path)
    registry = Registry()
    crawler = adapter.Resume(official, tmp_path / 'trial', registry, trial=True,
                             request_limit=3, max_bytes=adapter.MAX_BYTES)
    monkeypatch.setattr(crawler.session, 'get', lambda *a, **k: response(status=429, body=b'rate limited'))
    result = crawler.run()
    assert crawler.code == 2 and result['requests'] == 1
    assert len(registry.blocks) == 1 and not registry.records
    assert not list((tmp_path / 'trial').rglob('*.xml'))


def test_cap_preserves_checkpoint_and_registers_partial_with_readback(tmp_path, monkeypatch):
    official = first_round(tmp_path)
    registry = Registry()
    crawler = adapter.Resume(official, official, registry, trial=False, request_limit=1,
                             max_bytes=len(XML.encode()) + 1)
    monkeypatch.setattr(crawler.session, 'get', lambda *a, **k: response({'query': {'export': XML}}))
    result = crawler.run()
    assert crawler.code == 4 and result['registered']
    assert result['remote_record']['status'] == 'partial'
    assert '余量' in result['remote_record']['scope']['note']
    assert 'blhx#export#1' not in crawler.manifest['files']
    assert crawler.manifest['files']['blhx#export#0']['next'] == '首轮断点'


def test_normal_completion_keeps_first_round_and_clears_old_errors(tmp_path, monkeypatch):
    official = first_round(tmp_path)
    registry = Registry()
    crawler = adapter.Resume(official, official, registry, trial=False, request_limit=2,
                             max_bytes=adapter.MAX_BYTES)
    monkeypatch.setattr(adapter.time, 'sleep', lambda seconds: None)
    monkeypatch.setattr(crawler.session, 'get', lambda *a, **k: response({'query': {'export': XML}}))
    result = crawler.run()
    assert result['registered'] and result['status'] == 'downloaded'
    assert result['requests'] == 2
    assert crawler.manifest['selection']['ba']['skip'] == '空站'
    assert all('error' not in crawler.manifest['selection'][s] for s in adapter.SITES)
    assert len(crawler.manifest['files']) == 3


def test_budget_includes_smaller_batch_fallback(tmp_path, monkeypatch):
    official = first_round(tmp_path)
    crawler = adapter.Resume(official, tmp_path / 'trial', Registry(), trial=True,
                             request_limit=1, max_bytes=adapter.MAX_BYTES)
    monkeypatch.setattr(crawler.session, 'get', lambda *a, **k: response({'query': {}}))
    result = crawler.run()
    assert crawler.code != 0 and result['requests'] == 1 and result['new_bytes'] == 0
