"""论文库迁入后：独立存储、论文资源、用户笔记和访问控制。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
import json
import pytest
from fastapi import HTTPException, Request
from PIL import Image

from backend.api.routes.research.paper_research import router
from backend.core.paper_research import paper_analysis, paper_library, papers, paper_highlights
from backend.core.paper_research.settings import get_settings


@pytest.fixture
def library(tmp_path, monkeypatch):
    settings = SimpleNamespace(data_dir=tmp_path, projects_dir=tmp_path / 'projects')
    monkeypatch.setattr(paper_library, 'get_settings', lambda: settings)
    monkeypatch.setattr(paper_highlights, 'get_settings', lambda: settings)
    monkeypatch.setattr(paper_analysis, 'get_settings', lambda: settings)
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


def test_parallel_paper_image_encodes_publish_a_complete_cache_file(tmp_path, monkeypatch):
    monkeypatch.setattr(papers, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    source = tmp_path / 'figure.png'
    with Image.effect_noise((1024, 768), 64) as image:
        image.save(source)
    assert source.stat().st_size > papers.DISPLAY_BYTES

    saved = Barrier(2)
    save = Image.Image.save
    temporary_files = []

    def synchronize_encode(image, file, *args, **kwargs):
        save(image, file, *args, **kwargs)
        temporary_files.append(file.name)
        saved.wait(timeout=5)

    monkeypatch.setattr(Image.Image, 'save', synchronize_encode)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = tuple(pool.map(papers.display_copy, [source, source]))
    assert len(set(temporary_files)) == 2
    assert first == second and first.suffix == '.webp'
    assert list(first.parent.iterdir()) == [first]
    with Image.open(first) as image:
        image.load()
        assert image.size == (1024, 768)


def test_verified_names_are_scoped_and_never_guessed():
    from backend.core.paper_research.people import people_for_paper, institution_name
    authors = ['Daya Guo', 'Zhihong Shao', 'Peiyi Wang', 'Runxin Xu', 'Qihao Zhu', 'Unverified Researcher', 'R. X. Xu']
    before = {'authors': {}, 'affiliations': {}}
    result = people_for_paper('deepseek-r1', authors, ['Tsinghua University'], before)
    assert result['authors']['Zhihong Shao']['zh'] == '邵智宏'
    assert all(entry['url'].startswith('https://') for entry in result['authors'].values())
    assert result['authors']['Qihao Zhu']['zh'] == '朱琪豪'
    assert 'Unverified Researcher' not in result['authors'] and 'R. X. Xu' not in result['authors']
    assert not people_for_paper('unrelated-paper', authors, [], None)['authors']
    assert before == {'authors': {}, 'affiliations': {}}
    assert institution_name('Tsinghua University') == '清华大学'
    assert institution_name('research@deepseek.com') is None
    assert institution_name('Ruslan Salakhutdinov') is None
    assert institution_name('Unverified Novel Lab') == 'Unverified Novel Lab'


def test_author_store_searches_by_chinese_name_affiliation_and_paper(tmp_path, monkeypatch):
    from backend.core.paper_research import authors as author_store

    settings = SimpleNamespace(data_dir=tmp_path)
    monkeypatch.setattr(author_store, "get_settings", lambda: settings)

    by_name = author_store.search_authors(query="吴伟铭")
    assert [item["id"] for item in by_name] == ["weiming-wu"]
    assert by_name[0]["canonical_name_en"] == "Weiming Wu"

    by_affiliation = author_store.search_authors(affiliation="南京大学", paper_id="osworld-2")
    assert "weiming-wu" in {item["id"] for item in by_affiliation}

    by_paper = author_store.search_authors(paper_id="webarena")
    assert {"shuyan-zhou", "frank-f-xu", "graham-neubig"} <= {item["id"] for item in by_paper}


def test_author_searches_external_ids_without_treating_them_as_paper_names(tmp_path, monkeypatch):
    from backend.core.paper_research import authors as author_store

    monkeypatch.setattr(author_store, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    for query, author_id in [
        ("reign12", "jingcheng-hu-deepseek"),
        ("hu_jing_cheng", "jingcheng-hu-deepseek"),
        ("0009-0007-6023-3155", "runqian-chen-deepseek"),
        ("0009000760233155", "runqian-chen-deepseek"),
    ]:
        assert [item["id"] for item in author_store.search_authors(query=query)] == [author_id]

    assert author_store.authors_for_paper("deepseek-v4-1-flash", ["REIGN12", "hu_jing_cheng"]) == {}


def test_author_pages_preserve_total_and_reach_every_identity(tmp_path, monkeypatch):
    from backend.core.paper_research import authors as author_store

    monkeypatch.setattr(author_store, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    first = author_store.search_author_page(limit=200)
    collected = list(first["items"])
    while len(collected) < first["total"]:
        page = author_store.search_author_page(limit=200, offset=len(collected))
        assert page["items"]
        assert page["total"] == first["total"]
        collected.extend(page["items"])
    assert len({item["id"] for item in collected}) == first["total"]
    assert author_store.search_author_page(offset=first["total"])["items"] == []

    # Offsets apply after filtering and ranking, while legacy callers still get a list.
    ranked = author_store.search_authors(paper_id="mind2web-2", limit=200)
    second = author_store.get_authors(q="", affiliation="", paper="mind2web-2", limit=2, offset=2, user=None)
    assert second["items"] == ranked[2:4]
    assert second["total"] == len(ranked)
    assert second["count"] == 2


def test_author_search_allows_unknown_paper_affiliation(tmp_path, monkeypatch):
    from backend.core.paper_research import authors as author_store

    monkeypatch.setattr(author_store, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    matches = author_store.search_authors(query="browsergym")
    frank = next(item for item in matches if item["id"] == "frank-f-xu")
    association = next(paper for paper in frank["papers"] if paper["paper_id"] == "browsergym")
    assert association["affiliation_as_published"] is None
    assert frank["canonical_name_zh"] == "许方正"
    assert author_store.search_authors(query="No Such Researcher") == []


def test_identity_requires_a_paper_association_and_never_infers_by_pinyin(tmp_path, monkeypatch):
    from backend.core.paper_research import authors as author_store

    monkeypatch.setattr(author_store, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    matches = author_store.authors_for_paper("webarena", ["Tao Yu", "Mengqi Yuan", "Hao Zhu"])
    assert set(matches) == {"Hao Zhu"}

    webarena = author_store.authors_for_paper("webarena", ["Hao Zhu", "Xuhui Zhou"])
    assert webarena["Hao Zhu"]["id"] == "hao-zhu"
    assert webarena["Hao Zhu"]["zh"] == '朱昊'
    assert webarena["Hao Zhu"]["zh_name_status"] == "verified"
    assert webarena["Xuhui Zhou"]["id"] == "xuhui-zhou"
    assert webarena["Xuhui Zhou"]["zh"] == "周旭辉"
    assert webarena["Xuhui Zhou"]["zh_name_status"] == "verified"
    assert author_store.authors_for_paper("webarena", ["Xuhai Zhou", "Hao"]) == {}
    assert author_store.authors_for_paper("fixture-unassociated-paper", ["Hao Zhu", "Xuhui Zhou"]) == {}


def test_people_display_cleans_stale_bad_affiliation_without_touching_input(tmp_path, monkeypatch):
    from backend.core.paper_research import authors as author_store
    from backend.core.paper_research.people import people_for_paper

    monkeypatch.setattr(author_store, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    stale = {
        "authors": {"Wrong Person": {"zh": "错误姓名"}},
        "affiliations": {"Hao Zhu": "Hao Zhu", "Carnegie Mellon University": "卡内基梅隆大学"},
    }
    original = json.loads(json.dumps(stale, ensure_ascii=False))
    result = people_for_paper(
        "osworld-2",
        ["Mengqi Yuan", "Weiming Wu", "Tao Yu"],
        ["Hao Zhu", "Carnegie Mellon University"],
        stale,
    )
    assert result["authors"]["Mengqi Yuan"]["id"] == "mengqi-yuan"
    assert result["authors"]["Mengqi Yuan"]["zh"] is None
    assert result["authors"]["Weiming Wu"]["zh"] == "吴伟铭"
    assert result["authors"]["Tao Yu"]["zh"] == "余涛"
    assert "Wrong Person" not in result["authors"]
    assert "Hao Zhu" not in result["affiliations"]
    assert stale == original


def test_catalog_pdf_and_unknown_id(library):
    key, src = library
    request = Request({'type': 'http', 'headers': []})
    assert papers.get_paper(key, None)['has_pdf']
    assert papers.get_pdf(key, request, None).path == src / 'paper.pdf'
    for bad in ('../outside', 'unknown-paper', ''):
        with pytest.raises(HTTPException) as exc:
            papers.get_pdf(bad, request, None)
        assert exc.value.status_code == 404


def test_paper_ten_questions_template_and_analysis_file(library):
    key, src = library
    empty = paper_analysis.get_analysis(key, None)
    assert empty['template']['id'] == paper_analysis.TEMPLATE_ID
    assert len(empty['questions']) == 10
    assert not empty['available']
    answers = {
        item['id']: {'answer': f"答{item['number']}", 'evidence': ['摘要']}
        for item in empty['questions']
    }
    (src / paper_analysis.ANALYSIS_FILE).write_text(json.dumps({
        'template': paper_analysis.TEMPLATE_ID,
        'analyzed_at': '2026-11-12',
        'basis': ['论文全文'],
        'answers': answers,
    }, ensure_ascii=False), encoding='utf-8')
    result = paper_analysis.get_analysis(key, None)
    assert result['available']
    assert [item['number'] for item in result['questions']] == list(range(1, 11))
    assert result['questions'][0]['answer'] == '答1'
    assert result['questions'][0]['evidence'] == ['摘要']


def test_regenerate_uses_user_highlights_and_keeps_old_result_on_failure(library, monkeypatch):
    key, src = library
    user = SimpleNamespace(id=7, username='reader')
    body = paper_highlights.Highlight(
        id='focus-1', block='S5.p1.1', lang='zh', text='重点高亮：人类基线明显高于 GPT-4',
        note='关注实验结果与能力差距',
    )
    paper_highlights.put_highlight(key, body.id, body, user)
    monkeypatch.setattr(paper_analysis, 'paper_text', lambda _key: 'Original paper text and method.')

    captured = {}

    def fake_chat(**kwargs):
        captured.update(kwargs)
        answers = {
            question['id']: {'answer': f"针对{question['question']}的回答。", 'evidence': ['摘要']}
            for question in paper_analysis.QUESTIONS
        }
        return {'content': json.dumps({'answers': answers}, ensure_ascii=False)}

    monkeypatch.setattr(paper_analysis, 'chat_with_provider', fake_chat)
    result = paper_analysis.regenerate_analysis(key, user)

    prompt = captured['messages'][0]['content']
    assert '重点高亮：人类基线明显高于 GPT-4' in prompt
    assert '关注实验结果与能力差距' in prompt
    assert 'Original paper text and method.' in prompt
    assert result['available']
    assert result['used_highlights'] == 1
    assert '当前用户高亮 1 条' in result['basis']
    assert paper_analysis.get_analysis(key, user)['questions'][0]['answer'].startswith('针对')

    # 生成失败时，个人分析文件里的上一版必须保持可用。
    monkeypatch.setattr(paper_analysis, 'chat_with_provider', lambda **_kwargs: {'content': 'not json'})
    with pytest.raises(HTTPException) as exc:
        paper_analysis.regenerate_analysis(key, user)
    assert exc.value.status_code == 502
    assert paper_analysis.get_analysis(key, user)['questions'][0]['answer'].startswith('针对')
    assert not (src / paper_analysis.ANALYSIS_FILE).exists()


def test_revise_existing_analysis_preserves_sources_and_public_original(library):
    key, src = library
    raw = {
        'template': paper_analysis.TEMPLATE_ID, 'analyzed_at': '2026-11-12',
        'basis': ['原文', '高亮'], 'used_highlights': 2,
        'answers': {q['id']: {'answer': '原答案', 'evidence': ['§4']} for q in paper_analysis.QUESTIONS},
    }
    path = src / paper_analysis.ANALYSIS_FILE
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
    user = SimpleNamespace(id=17, username='reader')
    revised = paper_analysis.revise_analysis_answers(key, {'q4': '研究分类：\n\n1. 软件工程\n2. GUI 基准'}, user)
    assert revised['questions'][3]['answer'].splitlines()[-1] == '2. GUI 基准'
    assert revised['questions'][3]['evidence'] == ['§4']
    assert revised['analyzed_at'] == raw['analyzed_at']
    assert revised['basis'] == raw['basis'] and revised['used_highlights'] == 2
    assert json.loads(path.read_text(encoding='utf-8')) == raw
    with pytest.raises(ValueError):
        paper_analysis.revise_analysis_answers(key, {'q11': '不存在的问题'}, user)
    assert paper_analysis.get_analysis(key, user)['questions'][0]['answer'] == '原答案'


def test_highlights_are_per_user(library):
    key, _ = library
    one = SimpleNamespace(username='reader-one')
    two = SimpleNamespace(username='reader-two')
    body = paper_highlights.Highlight(id='h1', block='b1', lang='en', text='quote')
    paper_highlights.put_highlight(key, 'h1', body, one)
    assert len(paper_highlights.get_highlights(key, one)['items']) == 1
    assert paper_highlights.get_highlights(key, two)['items'] == []


def test_paper_research_route_ownership_excludes_computer_use():
    paths = {r.path for r in router.routes}
    assert '/papers' in paths
    assert '/papers/{key}/analysis' in paths
    assert {'/authors', '/authors/{author_id}'} <= paths
    assert not any('/computer-use' in p for p in paths)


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


def test_reference_enrichment_requires_strict_identity_and_preserves_manual_fields():
    from backend.core.paper_research import references as refs

    reference = {"title": "World of bits: An open-domain platform for web-based agents", "authors": "Tianlin Shi, Andrej Karpathy", "year": 2017, "abstract": "", "url": "manual"}
    exact = {"title": "World of Bits: An Open-Domain Platform for Web-Based Agents", "authors": ["Tianlin Shi"], "year": 2017, "abstract": "verified"}
    wrong_author = {**exact, "authors": ["Marius Pasca"]}
    assert refs.publication_matches(reference, exact)
    assert not refs.publication_matches(reference, wrong_author)
    assert refs._apply_publication(reference, exact)
    assert reference["abstract"] == "verified"
    assert reference["url"] == "manual"
    assert refs._arxiv_id({"url": "https://doi.org/10.48550/arXiv.2310.06825"}) == "2310.06825"
    assert refs._arxiv_id({"venue": "arXiv preprint arXiv:2401.06209"}) == "2401.06209"
    expanded = {**exact, "title": "World of Bits: An Open-Domain Platform for Web-Based Agents at Scale", "authors": ["Tianlin Shi"]}
    assert refs.identified_publication_matches(reference, expanded)
    assert not refs.identified_publication_matches(reference, {**expanded, "authors": ["Marius Pasca"]})


def test_reference_enrichment_deduplicates_across_papers(tmp_path, monkeypatch):
    from backend.core.paper_research import references as refs

    paths = [tmp_path / "projects" / name / "sources" / "paper_html" / "refs.json" for name in ("one", "two")]
    for path in paths:
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"same": {
            "n": 1, "title": "Shared Paper", "authors": "Ada Lovelace",
            "year": 2024, "abstract": "", "abstract_zh": "",
        }}), encoding="utf-8")
    monkeypatch.setattr(refs, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path, projects_dir=tmp_path / "projects"))
    calls = []
    def fetch(reference, cache):
        calls.append(reference["title"])
        return ({
            "title": reference["title"], "authors": [reference["authors"]],
            "year": reference["year"], "abstract": "Shared abstract", "provider": "test",
        }, [])
    monkeypatch.setattr(refs, "fetch_publication", fetch)
    monkeypatch.setattr(refs, "_translate_batch", lambda items: {
        item["id"]: {"title_zh": "共享论文", "abstract_zh": "共享摘要"} for item in items
    })

    result = refs.enrich_references_once(limit=10)
    assert result["network_checked"] == 1
    assert calls == ["Shared Paper"]
    for path in paths:
        reference = json.loads(path.read_text(encoding="utf-8"))["same"]
        assert reference["abstract"] == "Shared abstract"
        assert reference["abstract_zh"] == "共享摘要"


def test_reference_enrichment_batch_is_bounded_and_idempotent(tmp_path, monkeypatch):
    from backend.core.paper_research import references as refs

    refs_path = tmp_path / "projects" / "demo" / "sources" / "paper_html" / "refs.json"
    refs_path.parent.mkdir(parents=True)
    original = {
        "ref1": {"n": 1, "title": "Verified Paper", "authors": "Ada Lovelace", "year": 2024, "abstract": "", "abstract_zh": ""},
        "ref2": {"n": 2, "title": "Manual Paper", "authors": "Grace Hopper", "year": 2023, "abstract": "", "abstract_zh": "人工摘要"},
    }
    refs_path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(refs, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path, projects_dir=tmp_path / "projects"))
    monkeypatch.setattr(refs, "fetch_publication", lambda reference, cache: ({
        "title": reference["title"], "authors": [reference["authors"]], "year": reference["year"],
        "abstract": "Source abstract", "url": "https://example.com/paper", "provider": "test",
    }, []))
    def translate(items):
        return {item["id"]: {"title_zh": "已验证论文", "abstract_zh": "来源摘要"} for item in items}
    monkeypatch.setattr(refs, "_translate_batch", translate)

    first = refs.enrich_references_once(limit=1)
    data = json.loads(refs_path.read_text(encoding="utf-8"))
    assert first["unique_missing"] == 1
    assert data["ref1"]["abstract"] == "Source abstract"
    assert data["ref1"]["abstract_zh"] == "来源摘要"
    assert data["ref2"]["abstract_zh"] == "人工摘要"

    second = refs.enrich_references_once(limit=10)
    assert second["unique_missing"] == 0


def test_reference_api_cooldown_avoids_repeated_429(monkeypatch):
    from backend.core.paper_research import references as refs

    calls = []
    class Response:
        status_code = 429
        ok = False
    def get(*args, **kwargs):
        calls.append((args, kwargs))
        return Response()
    monkeypatch.setattr(refs._HTTP, "get", get)
    cache = {"version": 1, "entries": {}, "provider_cooldowns": {}}
    assert refs._request_json("semantic_scholar", "https://example.test", cache)[1] == "semantic_scholar:http-429"
    assert refs._request_json("semantic_scholar", "https://example.test", cache)[1] == "semantic_scholar:cooldown"
    assert len(calls) == 1



def test_reference_enrichment_red_priority_uses_reader_venue_policy(tmp_path, monkeypatch):
    from backend.core.paper_research import references as refs
    from backend.core.paper_research.venue_ranks import venue_rank

    root = tmp_path / 'projects/demo/sources'
    path = root / 'paper_html/refs.json'
    path.parent.mkdir(parents=True)
    # A venue supplied by metrics takes precedence over a raw arXiv venue.
    data = {
        'ordinary': {'title': 'Ordinary', 'year': 2025, 'arxiv': '2501.12345'},
        'red': {'title': 'Priority', 'year': 2025, 'venue': 'arXiv'},
    }
    path.write_text(json.dumps(data), encoding='utf-8')
    (root / 'paper_metrics.json').write_text(json.dumps({'refs': {'red': {'venue': {'name': 'ICLR 2025'}}}}), encoding='utf-8')
    monkeypatch.setattr(refs, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    calls = []
    monkeypatch.setattr(refs, 'fetch_publication', lambda reference, cache: (calls.append(reference['title']) or None, []))
    refs.enrich_references_once(limit=1, translate=False)
    assert calls == ['Priority']
    assert venue_rank('https://example.ai') == 'unknown'
    assert venue_rank('ICLR Workshop') == 'unknown'
    assert venue_rank('EMNLP') == 'b'
    assert venue_rank('AISTATS') == 'c'


def test_reference_source_uses_verified_venue_fallback(monkeypatch):
    from backend.core.paper_research import references as refs
    calls = []
    def fetch(reference, cache):
        calls.append(reference['url'])
        return ({'abstract': 'Official abstract'} if 'openreview.net/pdf?' in reference['url'] else None), None
    monkeypatch.setattr(refs, '_publication_from_source_url', fetch)
    result, error = refs._publication_from_source({
        'url': 'https://www.semanticscholar.org/paper/example',
        'source_urls': ['https://openreview.net/forum?id=example', 'https://openreview.net/pdf?id=example'],
    }, {})
    assert result['abstract'] == 'Official abstract'
    assert len(calls) == 3
    assert error is None
