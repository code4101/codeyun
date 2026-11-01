import json
import requests

from backend.core.skilldep_materials.sites.moe_fenlei_resume import (
    CAP, ROOT, Crawler, canonical, pagination,
)
from bs4 import BeautifulSoup


LIST = ROOT + 'sxml_zwgk/example/'
DETAIL = 'http://www.moe.gov.cn/srcsite/A01/202001/t20200101_123.html'
OTHER = 'http://www.moe.gov.cn/srcsite/A01/202001/t20200102_124.html'
ATT = 'http://www.moe.gov.cn/srcsite/A01/202001/W020200101123.pdf'


def listing(*urls, count=1):
    return ('<html><title>教育部政策文件</title><div id="list"><dl>' + ''.join(
        f'<dd><a href="{u}">政策文件</a></dd>' for u in urls) +
        f'</dl></div><script>createPageHTML({count},0,"index","html");</script></html>').encode()


def article(attachment=False):
    return ('<html><title>教育部关于加强教育工作的通知</title><h1>通知</h1>'
            '<div class="TRS_Editor"><p>各省教育厅：请认真落实本政策。</p>' +
            (f'<a href="{ATT}">附件</a>' if attachment else '') + '</div></html>').encode()


class Session:
    def __init__(self, responses):
        self.responses, self.calls, self.headers = responses, [], {}

    def get(self, url, **kwargs):
        self.calls.append(url)
        status, body = self.responses[url]
        r = requests.Response()
        r.status_code, r._content, r._content_consumed = status, body, True
        r.url = url
        return r


class Hub:
    device_id, device_name = 'test-device', 'Test'

    def __init__(self):
        self.records, self.blocks, self.readbacks = [], {}, 0

    def site_blocks(self):
        return self.blocks

    def put_site_block(self, site, reason):
        self.blocks[site] = {'active': True, 'reason': reason}
        return self.blocks[site]

    def register(self, mid, record):
        self.records.append(record)

    def acquisitions(self, mid):
        self.readbacks += 1
        return self.records[-1:]


def config(path):
    return {'out_dir': str(path), 'interval_seconds': [10, 20],
            'sections': [{'list_url': LIST}]}


def test_trial_budget_contains_real_articles_and_never_registers(tmp_path, monkeypatch):
    monkeypatch.setenv('SKILLDEP_RESUME_TRIAL', '3')
    monkeypatch.setenv('SKILLDEP_RESUME_TRIAL_DIR', str(tmp_path))
    session = Session({LIST: (200, listing(DETAIL, OTHER)), DETAIL: (200, article()), OTHER: (200, article())})
    guard = Hub()
    gaps = []
    crawler = Crawler(config(tmp_path), guard_registry=guard, session=session, sleep=gaps.append)
    assert crawler.run() == 0
    assert session.calls == [LIST, DETAIL, OTHER]
    assert len(gaps) == 2 and all(10 <= gap <= 20 for gap in gaps)
    assert not guard.records
    manifest = json.loads((tmp_path / 'manifest.json').read_text(encoding='utf-8'))
    assert sum(bool(e.get('text_path')) for e in manifest['files'].values()) == 2
    assert '各省教育厅' in (tmp_path / manifest['files'][DETAIL]['text_path']).read_text(encoding='utf-8')


def test_resume_fetches_only_missing_attachment_and_remaining_lists(tmp_path, monkeypatch):
    monkeypatch.setenv('SKILLDEP_RESUME_TRIAL', '2')
    first = Session({LIST: (200, listing(DETAIL)), DETAIL: (200, article(True))})
    crawler = Crawler(config(tmp_path), session=first, sleep=lambda _: None)
    assert crawler.run() == 0
    monkeypatch.delenv('SKILLDEP_RESUME_TRIAL')
    hub = Hub()
    second = Session({ATT: (200, b'%PDF-1.7\npolicy attachment'), ROOT: (200, listing())})
    resumed = Crawler(config(tmp_path), registry=hub, session=second, sleep=lambda _: None)
    assert resumed.run() == 0
    assert second.calls == [ATT, ROOT]
    assert hub.records[-1]['status'] == 'downloaded'
    assert hub.readbacks >= 2  # progress plus final register_and_verify
    assert hub.records[-1]['scope']['items'] == 1


def test_throttle_trips_and_stops_without_saving_error_page(tmp_path):
    hub = Hub()
    session = Session({LIST: (403, b'<html><title>403</title></html>')})
    crawler = Crawler(config(tmp_path), registry=hub, session=session, sleep=lambda _: None)
    assert crawler.run() == 1
    assert len(session.calls) == 1 and hub.blocks['moe']['active']
    assert crawler.entries == {}
    assert hub.records[-1]['status'] == 'partial'
    assert 'HTTP 403' in hub.records[-1]['scope']['note']


def test_declared_pagination_expands_all_pages_and_scheme_aliases():
    soup = BeautifulSoup('<script>var countPage=3; createPageHTML(countPage,0,"index","html");</script>', 'html.parser')
    pages, declared = pagination(soup, LIST)
    assert declared and pages == [LIST + 'index.html', LIST + 'index_1.html', LIST + 'index_2.html']
    assert canonical(DETAIL.replace('http:', 'https:') + '#x') == DETAIL


def test_walks_new_subcategory_and_later_page(tmp_path):
    subcategory = ROOT + 'sxml_jcjy/another/'
    page2 = LIST + 'index_1.html'
    root_body = f'<html><title>教育部信息公开</title><a href="{subcategory}">基础教育</a></html>'.encode()
    session = Session({LIST: (200, listing(DETAIL, count=2)), DETAIL: (200, article()),
                       ROOT: (200, root_body), page2: (200, listing(OTHER, count=2)),
                       OTHER: (200, article()), subcategory: (200, listing())})
    crawler = Crawler(config(tmp_path), session=session, sleep=lambda _: None)
    assert crawler.run() == 0
    assert set(session.calls) == {LIST, DETAIL, ROOT, page2, OTHER, subcategory}
    assert len(session.calls) == 6
    assert crawler.state['status'] == 'done'
    assert not crawler.state['pending']


def test_gated_article_is_not_saved(tmp_path, monkeypatch):
    monkeypatch.setenv('SKILLDEP_RESUME_TRIAL', '3')
    session = Session({LIST: (200, listing(DETAIL)), DETAIL: (200, b'<html><title>captcha</title><h1>Verify</h1></html>')})
    crawler = Crawler(config(tmp_path), session=session, sleep=lambda _: None)
    assert crawler.run() == 1
    assert DETAIL not in crawler.entries
    assert len(session.calls) == 2


def test_byte_cap_records_remaining_scope(tmp_path):
    hub = Hub()
    session = Session({LIST: (200, listing(DETAIL))})
    crawler = Crawler(config(tmp_path), registry=hub, session=session, sleep=lambda _: None)
    # Simulate a previously acquired material at the cap without creating a 20GB file.
    crawler.used = lambda: CAP
    assert crawler.run() == 1
    assert crawler.state['stopped_reason'] == 'max_bytes'
    assert crawler.state['pending']
    assert '20GB' in hub.records[-1]['scope']['note']
    assert '余量' in hub.records[-1]['scope']['note']
