import hashlib
import json

import pytest

from backend.core.skilldep_materials.sites import sd_4d56d36d569b as adapter


XML = ('<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/">'
       '<page><title>赛马娘测试</title><ns>0</ns><id>1</id><revision>'
       '<text>真实的 wikitext 内容</text></revision></page></mediawiki>')


class Registry:
    device_id, device_name = 'test-device', 'test'

    def __init__(self):
        self.records, self.blocks = [], []

    def accepted(self):
        return []

    def site_blocks(self):
        return {}

    def put_site_block(self, site, reason):
        self.blocks.append((site, reason))
        return {'active': True}

    def register(self, mid, record):
        self.records.append(record)

    def acquisitions(self, mid):
        return self.records[-1:]


class Response:
    def __init__(self, data, status=200):
        self.body = json.dumps(data).encode()
        self.status_code, self.url = status, adapter.API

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
        self.calls.append(kwargs)
        return next(self.responses)


def seed(tmp_path):
    source = tmp_path / 'official'
    source.mkdir()
    payload = XML.encode()
    (source / 'batch.xml').write_bytes(payload)
    manifest = {'material_id': adapter.MATERIAL_ID, 'files': {
        'umamusume#export#0': {'path': 'batch.xml', 'size_bytes': len(payload),
                              'sha256': hashlib.sha256(payload).hexdigest(), 'next': '续采标题', 'pages': 1}},
        'selection': {'qqspeed': {'done': True, 'exported_pages': 917},
                      'umamusume': {'error': '首轮失败'}, 'fh4': {'done': True, 'skip': '首轮失败'}}}
    (source / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    return source


def test_trial_isolated_json_from_resume_cursor(tmp_path):
    source = seed(tmp_path)
    before = (source / 'manifest.json').read_bytes()
    session = Session([Response({'query': {'export': XML}, 'continue': {'gapcontinue': '下一条'}})])
    registry = Registry()
    crawler = adapter.Resume(source, tmp_path / 'trial', registry, trial_limit=1, session=session)
    result = crawler.run()
    assert result['exit'] == 0 and result['requests'] == 1
    assert session.calls[0]['params']['gapcontinue'] == '续采标题'
    assert session.calls[0]['params']['gaplimit'] == 1
    assert session.calls[0]['allow_redirects'] is False
    saved = json.loads((tmp_path / 'trial/umamusume-export-0001.json').read_text(encoding='utf-8'))
    assert adapter.validate_export(saved)[1] == 1
    assert (source / 'manifest.json').read_bytes() == before
    assert not registry.records
    with pytest.raises(adapter.Stop, match='请求数上限'):
        crawler.fetch('下一条', 10000)
    assert len(session.calls) == 1


def test_terminal_batch_registers_and_reads_back_preserving_selection(tmp_path):
    source = seed(tmp_path)
    registry = Registry()
    session = Session([Response({'query': {'export': XML}})])
    result = adapter.Resume(source, source, registry, session=session).run()
    assert result['exit'] == 0 and result['registered'] and result['status'] == 'downloaded'
    manifest = json.loads((source / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest['selection']['umamusume']['done']
    assert 'error' not in manifest['selection']['umamusume']
    assert manifest['selection']['fh4'] == {'done': True, 'skip': '首轮失败'}
    assert session.calls[0]['params']['gaplimit'] == 500
    assert registry.records[-1]['manifest_sha256'] == adapter.sha256_file(source / 'manifest.json')


def test_request_cap_preserves_new_cursor_and_original_gap(tmp_path):
    source = seed(tmp_path)
    registry = Registry()
    session = Session([Response({'query': {'export': XML}, 'continue': {'gapcontinue': '下批'}}),
                       Response({'query': {'export': XML}, 'continue': {'gapcontinue': '再下批'}})])
    waits = []
    result = adapter.Resume(source, source, registry, session=session, max_requests=2,
                            sleep=waits.append).run()
    assert len(session.calls) == 2 and len(waits) == 1
    assert 9.9 <= waits[0] <= 15
    assert result['status'] == 'partial' and result['registered']
    assert '再下批' in result['scope']['note']
    assert '第 3 批' in result['scope']['note']


@pytest.mark.parametrize('status,data', [(429, {}), (200, {'error': {'code': 'ratelimited'}})])
def test_throttle_trips_and_stops_once(tmp_path, status, data):
    source = seed(tmp_path)
    registry = Registry()
    session = Session([Response(data, status)])
    result = adapter.Resume(source, source, registry, session=session).run()
    assert result['exit'] == 2 and result['status'] == 'partial'
    assert len(registry.blocks) == 1 and len(session.calls) == 1
    assert not (source / 'files/umamusume/export-0001.xml').exists()


def test_budget_keeps_cursor_and_reports_remaining(tmp_path):
    source = seed(tmp_path)
    registry = Registry()
    session = Session([Response({'query': {'export': XML}})])
    result = adapter.Resume(source, source, registry, session=session,
                            max_bytes=len(XML.encode()) + 10).run()
    assert result['exit'] == 4 and result['status'] == 'partial'
    assert '剩余预算 10 字节' in result['scope']['note']
    assert '续采标题' in result['scope']['note']
    assert not (source / 'files/umamusume/export-0001.xml').exists()


def test_corrupt_saved_batch_is_never_redownloaded(tmp_path):
    source = seed(tmp_path)
    (source / 'batch.xml').write_bytes(b'broken')
    session = Session([])
    with pytest.raises(adapter.Stop, match='校验失败'):
        adapter.Resume(source, source, Registry(), session=session).run()
    assert not session.calls


@pytest.mark.parametrize('data', [{'error': {'code': 'readapidenied', 'info': 'Login required'}},
                                {'query': {'export': '<html>登录</html>'}},
                                {'query': {'export': '<mediawiki/>'}}])
def test_reject_error_login_and_empty_export(data):
    with pytest.raises(adapter.Stop):
        adapter.validate_export(data)
