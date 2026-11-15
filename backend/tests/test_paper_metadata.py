import json
from pathlib import Path

from backend.core.paper_research.paper_metadata import extract_arxiv_metadata, enrich_document, refresh_metadata


def test_appendix_affiliations_follow_contributor_superscripts_only():
    html = '''<div class="ltx_authors"><span class="ltx_personname"><img/>XLANG Lab and Collaborators
      <span class="ltx_note">Full list in Appendix A</span></span></div>
    <section class="ltx_appendix"><h2 class="ltx_title_appendix">Appendix A Contributions and Acknowledgments</h2>
      <li class="ltx_item">Author A<span class="ltx_sup">1</span></li>
      <li class="ltx_item">Author B<span class="ltx_sup">2,3</span></li>
      <p>Thanks to Sponsor<span class="ltx_sup">4</span></p></section>
    <span id="footnotex1" class="ltx_note ltx_role_footnotetext"><sup class="ltx_note_mark">1</sup>
      <span class="ltx_note_content"><sup class="ltx_note_mark">1</sup><span class="ltx_note_type">footnotetext:</span>XLANG Lab, University of Hong Kong</span></span>
    <span id="footnotex2" class="ltx_role_footnotetext"><sup class="ltx_note_mark">2</sup><span class="ltx_note_content">Snorkel AI</span></span>
    <span id="footnotex3" class="ltx_role_footnotetext"><sup class="ltx_note_mark">3</sup><span class="ltx_note_content">Future Company</span></span>
    <span id="footnotex4" class="ltx_role_footnotetext"><sup class="ltx_note_mark">4</sup><span class="ltx_note_content">Google Research</span></span>'''
    meta = extract_arxiv_metadata(html)
    assert meta['author_groups'] == ['XLANG Lab and Collaborators']
    assert meta['affiliations'] == ['XLANG Lab, University of Hong Kong', 'Snorkel AI', 'Future Company']
    assert [x['label'] for x in meta['affiliation_notes']] == ['1', '2', '3']


def test_standard_affiliation_and_linked_notes_exclude_contacts_and_funding():
    html = '''<div class="ltx_authors"><span class="ltx_personname">Alice<span class="ltx_sup"><a href="#aff">1</a></span></span>
    <div class="ltx_contact ltx_role_affiliation">Affiliation: Sample University</div>
    <div class="ltx_contact ltx_role_email">Email: alice@example.com</div>
    <span class="ltx_sup">2</span><span class="ltx_sup">3</span></div>
    <span class="ltx_note" id="aff"><span class="ltx_note_content">Example Research</span></span>
    <span class="ltx_role_footnotetext"><sup class="ltx_note_mark">2</sup><span class="ltx_note_content">Supported by Google Research</span></span>
    <span class="ltx_role_footnotetext"><sup class="ltx_note_mark">3</sup><span class="ltx_note_content">alice@example.com</span></span>
    <section><h2 class="ltx_title_section">References</h2><li class="ltx_item">Other University<span class="ltx_sup">9</span></li></section>
    <span class="ltx_role_footnotetext"><sup class="ltx_note_mark">9</sup><span class="ltx_note_content">Other University</span></span>'''
    assert extract_arxiv_metadata(html)['affiliations'] == ['Sample University', 'Example Research']


def test_refresh_preserves_translation_ids_and_is_idempotent(tmp_path, monkeypatch):
    from backend.core.paper_research import papers, paper_chat
    monkeypatch.setattr(papers, 'sources', lambda key: tmp_path)
    monkeypatch.setattr(paper_chat, 'sources', lambda key: tmp_path)
    root = tmp_path / 'paper_html'
    root.mkdir()
    (root / 'arxiv.html').write_text('<div class="ltx_authors"><span class="ltx_personname">Example Team</span><span class="ltx_role_affiliation">University A</span></div>', encoding='utf-8')
    blocks = [{'t': 'title', 'id': 'title', 'en': 'A paper', 'zh': '一篇论文'}, {'t': 'p', 'id': 'b23', 'en': 'Text', 'zh': '译文', 'custom': True}]
    doc = {'blocks': blocks, 'affiliations': [], 'affiliations_original': [], 'custom': {'keep': True}}
    path = root / 'doc.json'
    path.write_text(json.dumps(doc), encoding='utf-8')
    assert refresh_metadata('sample')['changed']
    repaired = json.loads(path.read_text('utf-8'))
    assert repaired['blocks'] == blocks and repaired['custom'] == doc['custom']
    assert repaired['affiliations_original'] == ['University A']
    assert not refresh_metadata('sample')['changed']
    assert enrich_document(repaired, root / 'arxiv.html') == repaired
    text = paper_chat.paper_text('sample')
    assert '署名：Example Team' in text and '作者单位：University A' in text


def test_missing_html_preserves_pdf_document():
    doc = {'affiliations': ['University A'], 'blocks': []}
    assert enrich_document(doc, Path('nonexistent-arxiv.html')) == doc
