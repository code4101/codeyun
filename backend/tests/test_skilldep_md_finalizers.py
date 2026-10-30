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
    assert '- 一' in md and '  - 二' in md and '{{' not in md and 'a' in md


def test_parse_article_gbk_and_absolute_links():
    html = ('<html><title>t</title><body><div><div style="color:#0951C1">信息通报第1期</div>'
            '<div style="margin-bottom:10px">发布日期：2026-10-21</div><div class="detailCss">'
            '<div class="TRS_Editor"><p>正文<a href="./a.pdf">附件</a></p></div></div></div></body></html>')
    a = parse_article(decode_html(html.encode('gbk')), 'https://www.cdr-adr.org.cn/x/y/t.html')
    assert a['title'] == '信息通报第1期' and a['date'] == '2026-10-21'
    assert '正文' in a['body_md'] and 'https://www.cdr-adr.org.cn/x/y/a.pdf' in a['body_md']


def test_wikitext_templates_become_readable_text():
    wt = ('{{面包屑|攻略}}{{文章戳\n|时间=20210827\n|作者=官方运营团\n|来源=官网\n|是否原创=否}}\n'
          '{{故事页/开始|标题=香りを楽しむ}}\n{{故事页/背景|bg.png}}\n{{故事页/对话|弥代衣都|これです}}\n'
          '{{故事页/旁白|持ち上げ、<br>２人にも見える}}\n{{故事页/结束}}\n{{剧情V2|游戏=纸嫁衣|左|宁子服|回想起来|未知=是}}\n'
          '见{{红色|重点}}与{{C|#4F4|可以}}，[[地图|大地图]]、[[File:a.png|25px|link=]]、[[初登场::第六季]]。'
          '{{PAGENAME}}{{clear}}\n{{装备图鉴\n|名称=AK\n|种类=步枪\n|图片=ak.png}}\n<div class=x><big>大字</big></div>\n'
          '{{卡牌一览|编号::307{{!}}{{!}}308}}\n{|class=wikitable\n!名!!值\n|-\n|攻击||10\n|}')
    md = wikitext_to_md(wt, '页名')
    assert '{{' not in md and '}}' not in md and '<' not in md and '[[' not in md
    assert '> 作者：官方运营团 ｜ 时间：20210827 ｜ 来源：官网' in md
    assert '### 香りを楽しむ' in md and '弥代衣都：これです' in md and '持ち上げ、\n２人にも見える' in md
    assert '宁子服：回想起来' in md and 'bg.png' not in md and '攻略' not in md
    assert '见重点与可以，大地图、、第六季。页名' in md
    assert '- 名称：AK' in md and '- 种类：步枪' in md and 'ak.png' not in md and '大字' in md
    assert '307||308' in md and '名 ｜ 值' in md and '攻击 ｜ 10' in md


def test_nmpa_merges_split_bold():
    html = '<html><body><div class="TRS_Editor"><p><strong>2018</strong><strong>年10月</strong></p></div></body></html>'
    a = parse_article(decode_html(html.encode('utf-8')), 'https://www.cdr-adr.org.cn/x/t.html')
    assert '**2018年10月**' in a['body_md']


def test_style_template_with_named_fields_and_gallery_keep_text():
    md = wikitext_to_md('{{道具\n|道具名称=钥匙\n|道具描述=不知道可以用来打开哪把锁。\n}}\n'
                        '<gallery>\na.png|梦之泉物语\nFile:b.png|驭天飞行\nc.png\n</gallery>\n见{{道具|瓶盖}}')
    assert '- 道具名称：钥匙' in md and '- 道具描述：不知道可以用来打开哪把锁。' in md
    assert '- 梦之泉物语' in md and '- 驭天飞行' in md and 'c.png' not in md and '见瓶盖' in md


def test_smw_set_becomes_field_list():
    md = wikitext_to_md('{{#set:\n|产出=\n|矿脉地图=大陆\n|矿脉主0=铁矿\n}}{{#set:等级=3}}')
    assert '- 矿脉地图：大陆' in md and '- 矿脉主0：铁矿' in md and '- 等级：3' in md and '产出' not in md
