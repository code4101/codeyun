"""论文库迁入后：独立存储、论文资源、用户笔记和访问控制。"""
from types import SimpleNamespace
import json
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.api.paper_research import router
from backend.core.paper_research import paper_library, papers, paper_highlights
from backend.core.paper_research.settings import get_settings


@pytest.fixture
def library(tmp_path, monkeypatch):
    settings = SimpleNamespace(data_dir=tmp_path, projects_dir=tmp_path / 'projects')
    monkeypatch.setattr(paper_library, 'get_settings', lambda: settings)
    monkeypatch.setattr(paper_highlights, 'get_settings', lambda: settings)
    key = next(iter(paper_library.papers()))
    src = paper_library.paper_dir(key) / 'sources'
    src.mkdir(parents=True)
    (src / 'paper.pdf').write_bytes(b'%PDF-1.7 sample')
    (src / 'paper.meta.json').write_text(json.dumps({'title': 'Sample', 'arxiv': '0000.00000'}))
    return key, src


def test_storage_is_codeyun_owned():
    settings = get_settings()
    assert settings.data_dir.name == 'paper-research'
    assert settings.projects_dir == settings.data_dir / 'projects'


def test_verified_names_are_scoped_and_never_guessed():
    from backend.core.paper_research.people import people_for_paper, institution_name
    authors = ['Daya Guo', 'Zhihong Shao', 'Peiyi Wang', 'Runxin Xu', 'Qihao Zhu', 'R. X. Xu']
    before = {'authors': {}, 'affiliations': {}}
    result = people_for_paper('deepseek-r1', authors, ['Tsinghua University'], before)
    assert result['authors']['Zhihong Shao']['zh'] == '邵智宏'
    assert all(entry['url'].startswith('https://') for entry in result['authors'].values())
    assert 'Qihao Zhu' not in result['authors'] and 'R. X. Xu' not in result['authors']
    assert not people_for_paper('unrelated-paper', authors, [], None)['authors']
    assert before == {'authors': {}, 'affiliations': {}}
    assert institution_name('Tsinghua University') == '清华大学'
    assert institution_name('research@deepseek.com') is None
    assert institution_name('Ruslan Salakhutdinov') is None
    assert institution_name('Unverified Novel Lab') == 'Unverified Novel Lab'


def test_catalog_pdf_and_unknown_id(library):
    key, src = library
    assert papers.get_paper(key, None)['has_pdf']
    assert papers.get_pdf(key, None).path == src / 'paper.pdf'
    for bad in ('../outside', 'unknown-paper', ''):
        with pytest.raises(HTTPException) as exc:
            papers.get_pdf(bad, None)
        assert exc.value.status_code == 404


def test_highlights_are_per_user(library):
    key, _ = library
    one = SimpleNamespace(username='reader-one')
    two = SimpleNamespace(username='reader-two')
    body = paper_highlights.Highlight(id='h1', block='b1', lang='en', text='quote')
    paper_highlights.put_highlight(key, 'h1', body, one)
    assert len(paper_highlights.get_highlights(key, one)['items']) == 1
    assert paper_highlights.get_highlights(key, two)['items'] == []


def test_routes_exclude_computer_use_and_require_access():
    app = FastAPI()
    app.include_router(router, prefix='/api/paper-research')
    paths = {r.path for r in app.routes}
    assert '/api/paper-research/papers' in paths
    assert not any('/computer-use' in p for p in paths)
    with TestClient(app) as client:
        assert client.get('/api/paper-research/papers').status_code in (401, 403)


def test_reference_dedup_and_membership_roundtrip(tmp_path, monkeypatch):
    from backend.core.paper_research import discovery as d
    monkeypatch.setattr(d, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(d, 'collections', lambda: [{'id':'test','name':'测试','papers':[{'id':'one','arxiv':'0000.00001'}]}])
    monkeypatch.setattr(d, 'sources', lambda key: tmp_path)
    monkeypatch.setattr(d, 'summary', lambda key: {'meta':{'title':'Main'},'title_zh':'主论文','has_pdf':True,'has_html':False})
    monkeypatch.setattr(d, 'get_refs', lambda key,user: {'a':{'title':'Referenced','n':1,'arxiv':'0000.00002'},'b':{'title':'Referenced','n':2}})
    user=SimpleNamespace(id=123)
    d.rebuild_discovery_cache()
    monkeypatch.setattr(d, 'get_refs', lambda *args: (_ for _ in ()).throw(AssertionError('页面请求不得重新扫描引用')))
    before=d.discovery(user)['items']
    assert len(before)==2
    ref=next(p for p in before if not p['mine'])
    assert len(ref['cited_by']) == 1
    d.set_membership(ref['id'],d.Membership(mine=True),user)
    promoted=next(p for p in d.discovery(user)['items'] if p['id']==ref['id'])
    assert promoted['mine'] and promoted['cited_by']==ref['cited_by']
    d.set_membership(ref['id'],d.Membership(mine=False),user)
    assert not next(p for p in d.discovery(user)['items'] if p['id']==ref['id'])['mine']


def test_home_uses_compact_cached_catalog(tmp_path, monkeypatch):
    from backend.core.paper_research import discovery as d
    monkeypatch.setattr(d, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    (tmp_path/'discovery-index.json').write_text(json.dumps({'items':[
        {'id':'main','mine':True,'title':'正文'}, {'id':'ref','mine':False,'title':'引用'}
    ]}), 'utf-8')
    monkeypatch.setattr(d, 'build_discovery_catalog', lambda: (_ for _ in ()).throw(AssertionError('不应现场建目录')))
    user = SimpleNamespace(id=123)
    for _ in range(3):
        result = d.discovery(user, 'mine')
        assert [p['id'] for p in result['items']] == ['main']
        assert result['counts'] == {'mine':1,'references':1}
    assert [p['id'] for p in d.discovery(user, 'references')['items']] == ['ref']
