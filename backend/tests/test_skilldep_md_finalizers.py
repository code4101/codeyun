from backend.core.skilldep_materials.biligame_wiki_finalizer import iter_pages, wikitext_to_md
from backend.core.skilldep_materials.nmpa_warning_finalizer import decode_html, parse_article

XML = """<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/"><siteinfo/>
<page><title>攻略</title><ns>0</ns><id>7</id><revision><id>9</id><timestamp>2022-01-01T00:00:00Z</timestamp>
<text>== 介绍 ==\n'''粗体''' 见 [[地图|大地图]] 与 [https://x.cn 站外]\n* 一\n** 二\n{{模板|a}}</text></revision></page>
<page><title>旧名</title><ns>0</ns><id>8</id><redirect title="攻略"/><revision><id>10</id><text>#REDIRECT</text></revision></page>
</mediawiki>""".encode()


def test_iter_pages_and_wikitext_to_md():
    pages = list(iter_pages(XML))
    assert [p['title'] for p in pages] == ['攻略', '旧名'] and pages[1]['redirect'] == '攻略'
    assert pages[0]['revision_id'] == '9'
    md = wikitext_to_md(pages[0]['text'])
    assert '## 介绍' in md and '**粗体**' in md and '大地图' in md and '[站外](https://x.cn)' in md
    assert '- 一' in md and '  - 二' in md and '{{模板|a}}' in md


def test_parse_article_gbk_and_absolute_links():
    html = ('<html><title>t</title><body><div><div style="color:#0951C1">信息通报第1期</div>'
            '<div style="margin-bottom:10px">发布日期：2026-10-21</div><div class="detailCss">'
            '<div class="TRS_Editor"><p>正文<a href="./a.pdf">附件</a></p></div></div></div></body></html>')
    a = parse_article(decode_html(html.encode('gbk')), 'https://www.cdr-adr.org.cn/x/y/t.html')
    assert a['title'] == '信息通报第1期' and a['date'] == '2026-10-21'
    assert '正文' in a['body_md'] and 'https://www.cdr-adr.org.cn/x/y/a.pdf' in a['body_md']
