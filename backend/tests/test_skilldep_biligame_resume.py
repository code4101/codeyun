import hashlib
import json
from pathlib import Path

import pytest

from backend.core.skilldep_materials.sites import sd_4c7e6903af0c as mod


class Hub:
    device_id, device_name = 'dev', 'Dev'

    def __init__(self):
        self.recs = {}
        self.blocks = []

    def site_blocks(self):
        return {}

    def put_site_block(self, site, reason):
        self.blocks.append((site, reason))
        return {'site': site}

    def register(self, mid, rec):
        self.recs[mid] = rec

    def acquisitions(self, mid):
        return [self.recs[mid]] if mid in self.recs else []


class Resp:
    def __init__(self, url, body=b'', status=200, ctype='application/json'):
        self.url, self.content, self.status_code = url, body, status
        self.headers = {'Content-Type': ctype}
        self.history = []

    def json(self):
        return json.loads(self.content)


class Session:
    def __init__(self, responses):
        self.responses, self.urls = list(responses), []

    def get(self, url, **kw):
        self.urls.append(url)
        return self.responses.pop(0)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def add_file(out: Path, rel: str, body: bytes) -> dict:
    path = out / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return {'path': rel, 'source_url': 'https://wiki.biligame.com/x/api.php', 'size_bytes': len(body),
            'sha256': sha(body), 'content_type': 'text/xml', 'fetched_at': '2026-10-28T00:00:00Z'}


def make(tmp_path: Path, *, siteinfo: bool = True, batch: bool = True) -> tuple[Path, mod.BiligameExports]:
    out = tmp_path / 'out'
    out.mkdir()
    files = {}
    selection = {'mahoyaku': {'name': '魔法使的约定', 'articles': 1000, 'sitename': 'X'}}
    if siteinfo:
        body = b'{"query":{"statistics":{"articles":1000},"general":{"sitename":"X"}}}'
        files['mahoyaku#siteinfo'] = add_file(out, 'files/mahoyaku/siteinfo.json', body)
    if batch:
        files['mahoyaku#export#0'] = add_file(out, 'files/mahoyaku/export-0000.xml', b'<mediawiki><page/></mediawiki>')
        files['mahoyaku#export#0'].update(next='C1', pages=1)
    (out / 'manifest.json').write_text(json.dumps({'material_id': mod.MATERIAL_ID, 'files': files,
                                                    'selection': selection}, ensure_ascii=False), encoding='utf-8')
    return out, mod.BiligameExports(Hub(), out, max_bytes=10 ** 9)


def test_resume_continues_cursor_and_updates_manifest(tmp_path):
    out, crawler = make(tmp_path)
    page = '<mediawiki><page><title>A</title></page></mediawiki>'
    crawler.session = Session([Resp('https://wiki.biligame.com/mahoyaku/api.php',
                                    json.dumps({'query': {'export': page}}).encode())])
    crawler.crawl_site('mahoyaku')
    crawler.save()
    manifest = json.loads((out / 'manifest.json').read_text(encoding='utf-8'))
    assert crawler.requests == 1 and 'gapcontinue=C1' in crawler.session.urls[0]
    assert manifest['files']['mahoyaku#export#1']['next'] is None
    assert manifest['selection']['mahoyaku']['exported_pages'] == 2
    assert manifest['selection']['mahoyaku']['done']


def test_register_puts_partial_with_scope_note(tmp_path):
    out, crawler = make(tmp_path, batch=False)
    hub = Hub()
    crawler.registry = hub
    page = '<mediawiki><page><title>A</title></page></mediawiki>'
    crawler.session = Session([Resp('https://wiki.biligame.com/mahoyaku/api.php',
                                    json.dumps({'query': {'export': page}}).encode())])
    crawler.crawl_site('mahoyaku')
    res = crawler.register({'finished': True})
    rec = hub.recs[mod.MATERIAL_ID]
    assert res['registered']
    assert rec['status'] == 'downloaded' and rec['scope']['items'] == 1
    assert rec['manifest_sha256'] == sha((out / 'manifest.json').read_bytes())


def test_invalid_site_is_skipped_not_failed(tmp_path):
    out, crawler = make(tmp_path, siteinfo=False, batch=False)
    crawler.session = Session([Resp('https://wiki.biligame.com/wiki/%E9%A6%96%E9%A1%B5',
                                    b'<html>' + b'x' * 30000 + b'</html>', ctype='text/html')])
    crawler.crawl_site('re0')
    sel = json.loads((out / 'manifest.json').read_text(encoding='utf-8'))['selection']['re0']
    assert sel['done'] and '重定向' in sel['skip'] and not crawler.problems


def test_cap_hit_keeps_batch_out_and_reports_remaining(tmp_path):
    out, crawler = make(tmp_path)
    crawler.max_bytes = crawler.payload_bytes() + 5
    page = '<mediawiki><page><title>A</title></page></mediawiki>'
    crawler.session = Session([Resp('https://wiki.biligame.com/mahoyaku/api.php',
                                    json.dumps({'query': {'export': page}}).encode())])
    crawler.crawl_site('mahoyaku')
    assert crawler.cap_hit
    assert 'mahoyaku#export#1' not in json.loads((out / 'manifest.json').read_text(encoding='utf-8'))['files']
    status, note = crawler.note({'exit': 4})
    assert status == 'partial' and '20GB' in note and '未取约 999 页' in note


def test_throttle_trips_breaker(tmp_path):
    _, crawler = make(tmp_path, siteinfo=False, batch=False)
    crawler.session = Session([Resp('https://wiki.biligame.com/re0/api.php', b'Forbidden', status=403)])
    with pytest.raises(mod.Stop) as exc:
        crawler.get('https://wiki.biligame.com/re0/api.php')
    assert exc.value.code == 2 and crawler.registry.blocks
