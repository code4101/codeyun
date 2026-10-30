"""Offline finalizer of the biligame wiki site-group materials (MediaWiki XML exports -> one Markdown per page).

Each package holds ``originals/<sd-id>/files/<site>/export-NNNN.xml`` (``Special:Export`` of main-namespace,
non-redirect pages) plus ``siteinfo.json``.  The latest revision's wikitext of every page becomes
``data/<site>/<title>.md`` (wikitext -> readable Markdown: templates expanded to text or ``k：v`` lists,
presentational templates and HTML tags dropped, tables flattened to rows), indexed by ``data/pages.csv``.  Originals stay untouched.

    uv run python -m backend.core.skilldep_materials.biligame_wiki_finalizer --trial 5
    uv run python -m backend.core.skilldep_materials.biligame_wiki_finalizer --build --register
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterator

from .finalize import csv_bytes
from .offline_finalize_common import (file_name, front_matter, load_originals, run_cli, unique_names, utc_now,
                                      verify_originals)

MATERIALS = ['sd-eb83d93fe1ea', 'sd-6a51ab343040', 'sd-d2698ea4cc3e']
INDEX = 'data/pages.csv'
DROPPED = 'evidence/dropped_pages.csv'
DROPPED_HEADER = ['site', 'title', 'page_id', 'revision_id', 'source_url', 'reason', 'wikitext_chars']
INDEX_HEADER = ['site', 'title', 'page_id', 'revision_id', 'revision_timestamp', 'source_url', 'export_file',
                'fetched_at', 'md_path', 'md_bytes']


def _local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1]


def iter_pages(xml: bytes) -> Iterator[dict[str, Any]]:
    """``{title, ns, page_id, revision_id, timestamp, text}`` of every page in a MediaWiki export."""
    root = ET.fromstring(xml)
    for page in root:
        if _local(page.tag) != 'page':
            continue
        out: dict[str, Any] = {'title': '', 'ns': '0', 'page_id': '', 'revision_id': '', 'timestamp': '', 'text': ''}
        for child in page:
            name = _local(child.tag)
            if name == 'title':
                out['title'] = child.text or ''
            elif name == 'ns':
                out['ns'] = child.text or '0'
            elif name == 'id':
                out['page_id'] = child.text or ''
            elif name == 'redirect':
                out['redirect'] = child.get('title')
            elif name == 'revision':  # exports carry the latest revision; keep the last one seen
                for r in child:
                    rn = _local(r.tag)
                    if rn == 'id':
                        out['revision_id'] = r.text or ''
                    elif rn == 'timestamp':
                        out['timestamp'] = r.text or ''
                    elif rn == 'text':
                        out['text'] = r.text or ''
        yield out


_HEADING = re.compile(r'^(={1,6})\s*(.*?)\s*\1\s*$')
_FILE_LINK = re.compile(r'\[\[\s*(?:文件|File|Image|图像|分类|Category|媒体文件|Media)\s*:[^\[\]]*(?:\[\[[^\[\]]*\]\][^\[\]]*)*\]\]',
                        re.I)
_INTERNAL = re.compile(r'\[\[([^\[\]|]+)(?:\|([^\[\]]*))?\]\]')
_EXTERNAL = re.compile(r'\[(https?://[^\s\]]+)\s+([^\]]+)\]')
_BOLD = re.compile(r"'''(.+?)'''")
_ITALIC = re.compile(r"''(.+?)''")
_COMMENT = re.compile(r'<!--.*?-->', re.S)
_TEMPLATE = re.compile(r'\{\{(?!\{)((?:[^{}]|\{(?!\{)|\}(?!\}))*)\}\}')
_PIPE = '\x00'  # {{!}} and pipes inside converted links, restored after template expansion
_DROP_BLOCKS = re.compile(r'<(bilicontributors|bvideo|references|templatestyles|style|script)\b[^>]*?'
                          r'(?:/>|>.*?</\1\s*>)', re.S | re.I)

# Purely presentational / navigation templates: dropped with their arguments.
DROP_TEMPLATES = {'故事页/背景', '故事页/结束', '导航', '面包屑', 'clear', '施工中', 'fa', '图片放大', '民译', '筛选项',
                  '勿滥用说明', '进度条', '版权声明', 'i', 'toc', 'notoc', '轮播图', '首页计时', '待补充'}
# Story/dialogue templates: positional ``[side,] speaker, line`` -> ``speaker：line``.
DIALOGUE_TEMPLATES = {'故事页/对话', '剧情v2', '剧情', '人物对话'}
# Inline styling templates whose last positional argument is the visible text.
STYLE_TEMPLATES = {'红色', '蓝色', '天蓝色', '绿色', '黄色', '紫色', '橙色', '灰色', '强调', '黑幕', '毕方字体', '隐藏',
                   'c', 'color', 'font', '颜色', '字体', 'ruby', '注音', 'tf', 'lj', 'lang', '道具', '悬浮', '悬浮框'}
# Control keywords of block templates ({{板块|内容开始}}, {{剧情|结束}} ...): no visible text.
CONTROL_ARGS = {'开始', '结束', '内容开始', '内容结束', '按钮', '左', '右', '中', 'left', 'right'}
STAMP_FIELDS = [('作者', '作者'), ('时间', '时间'), ('来源', '来源'), ('原文地址', '原文')]
MAGIC_WORDS = {'pagename', 'fullpagename', 'basepagename', 'subpagename'}


def _args(body: str) -> tuple[str, list[str], dict[str, str]]:
    parts = body.split('|')
    name, positional, named = parts[0].strip(), [], {}
    for part in parts[1:]:
        k, eq, v = part.partition('=')
        if eq and k.strip() and '\n' not in k.strip() and not re.search(r'[<\[{]', k):
            named[k.strip()] = v.strip()
        else:
            positional.append(part.strip())
    return name, positional, named


def _expand(body: str, title: str) -> str:
    """Readable text of one innermost template call ``{{body}}`` (arguments already expanded)."""
    name, pos, named = _args(body)
    key = re.sub(r'^(?:模板|template)\s*:', '', name, flags=re.I).strip().lower()
    if key in MAGIC_WORDS:
        return title
    if key == '!':
        return _PIPE
    if key.startswith(('#set:', '#subobject:')):  # SMW property values are the page's data: k：v list
        head = name.split(':', 1)[1]
        k, eq, v = head.partition('=')
        fields = ({k.strip(): v.strip()} if eq else {}) | named
        rows = [f'- {k}：{v}' for k, v in fields.items() if v]
        return '\n\n' + '\n'.join(rows) + '\n\n' if rows else ''
    if not key or key.startswith(('#', ':')) or key in DROP_TEMPLATES or (key.endswith(('开始', '结束')) and key != '故事页/开始'):
        return ''
    text_args = [a for a in pos if a and a.lower() not in CONTROL_ARGS]
    if key in DIALOGUE_TEMPLATES:
        if len(text_args) >= 2:
            return f'\n\n{text_args[-2]}：{text_args[-1]}\n\n'
        return f'\n\n{text_args[0]}\n\n' if text_args else ''
    if key == '故事页/旁白':
        return f'\n\n{text_args[0]}\n\n' if text_args else ''
    if key in ('故事页/开始', '折叠面板', '板块'):
        head = named.get('标题') or (text_args[0] if key == '故事页/开始' and text_args else '')
        if head:
            return f'\n\n=== {head} ===\n\n'  # wiki heading syntax: becomes ``###`` with the other headings
        return '\n\n- ' + text_args[-1] + '\n' if key == '板块' and pos[:1] == ['文章'] and text_args else ''
    if key == '简单折叠':
        return f'\n{text_args[0]}\n' if pos[:1] == ['内容'] and text_args else ''
    if key == '文章戳':
        line = ' ｜ '.join(f'{label}：{named[k]}' for k, label in STAMP_FIELDS if named.get(k))
        return f'\n\n> {line}\n\n' if line else ''
    if key == '引用':
        return '\n\n> ' + text_args[0] + (f' —— {text_args[1]}' if len(text_args) > 1 else '') + '\n\n' if text_args else ''
    if key in ('参考', 'ref', '注释'):
        return f'（{text_args[0]}）' if text_args else ''
    if key in STYLE_TEMPLATES and not named:  # with named fields ({{道具|道具名称=…}}) it is an infobox
        return text_args[-1] if text_args else ''
    if named:
        rows = [f'- {k}：{v}' for k, v in named.items() if v and not re.fullmatch(r'[\w.-]+\.(?:png|jpe?g|gif|webp)', v, re.I)]
        lead = ' '.join(text_args)
        return '\n\n' + (lead + '\n' if lead else '') + '\n'.join(rows) + '\n\n'
    return ' '.join(text_args)


def _expand_templates(text: str, title: str) -> str:
    text = text.replace('{{!}}', _PIPE)
    for _ in range(50):
        new = _TEMPLATE.sub(lambda m: _expand(m.group(1), title), text)
        if new == text:
            break
        text = new
    return text.replace('{{', '').replace('}}', '').replace(_PIPE, '|')


def _gallery(m: re.Match) -> str:
    """``<gallery>`` image list -> its captions as a list (the images themselves are not shipped)."""
    caps = [line.split('|')[-1].strip() for line in m.group(1).split('\n') if '|' in line]
    return '\n' + ''.join(f'- {c}\n' for c in caps if c and not re.fullmatch(r'\d+px|link=.*', c)) + '\n'


def _html(text: str) -> str:
    text = re.sub(r'<gallery\b[^>]*>(.*?)</gallery\s*>', _gallery, text, flags=re.S | re.I)
    text = _DROP_BLOCKS.sub('', text)
    text = re.sub(r'<br\s*/?\s*>', '\n', text, flags=re.I)
    text = re.sub(r'<h([1-6])[^>]*>(.*?)</h\1\s*>', lambda m: '\n' + '=' * int(m.group(1)) + m.group(2) + '=' * int(m.group(1)) + '\n',
                  text, flags=re.I | re.S)
    text = re.sub(r'</?(?:p|div|li|tr|center|section|pre)\b[^>]*>', '\n', text, flags=re.I)
    text = re.sub(r'</?(?:b|strong)\s*>', '**', text, flags=re.I)
    return re.sub(r'</?[a-zA-Z][^<>\n]*>', '', text)  # also story markers such as ``<ex=fe@1.5>``


def _table_line(line: str) -> str | None:
    """Wiki table syntax -> plain ``a ｜ b`` rows; ``None`` drops the line."""
    s = line.strip()
    if s.startswith(('{|', '|}', '|-')):
        return None
    if s.startswith('|+'):
        return '**' + s[2:].strip() + '**'
    if s[:1] in ('|', '!'):
        cells = re.split(r'\|\||!!', s[1:])
        cells = [c.split('|', 1)[1] if '|' in c and re.match(r'\s*[\w-]+\s*=', c) else c for c in cells]
        return ' ｜ '.join(c.strip() for c in cells if c.strip())
    return line


def wikitext_to_md(text: str, title: str = '') -> str:
    """Readable Markdown: templates expanded to text (see ``_expand``), HTML stripped, wiki structure as Markdown."""
    text = _COMMENT.sub('', text.replace('\r\n', '\n'))
    text = re.sub(r'__[A-Z]+__', '', text)
    text = re.sub(r'<(nowiki|pre|code)>(.*?)</\1>', lambda m: m.group(2).replace('{', '&#123;').replace('[', '&#91;'),
                  text, flags=re.S | re.I)
    text = re.sub(r'<ref\b[^>]*/>', '', text, flags=re.I)
    text = re.sub(r'<ref\b[^>]*>(.*?)</ref\s*>', r'（注：\1）', text, flags=re.I | re.S)
    for _ in range(3):  # nested links in file captions
        text = _FILE_LINK.sub('', text)
    text = _INTERNAL.sub(lambda m: (m.group(2) or m.group(1).split('::')[-1]).replace('|', _PIPE), text)
    text = _expand_templates(text, title)
    text = _html(text).replace('&#123;', '{').replace('&#91;', '[').replace('&nbsp;', ' ')
    lines = []
    for line in text.split('\n'):
        line = _table_line(line)
        if line is None:
            continue
        if m := _HEADING.match(line):
            line = '#' * len(m.group(1)) + ' ' + m.group(2)
        elif m := re.match(r'^([*#]+)\s*(.*)$', line):
            depth, body = len(m.group(1)), m.group(2)
            line = '  ' * (depth - 1) + ('1. ' if m.group(1)[-1] == '#' else '- ') + body
        elif m := re.match(r'^;\s*(.*)$', line):
            line = '**' + m.group(1).strip() + '**'
        elif m := re.match(r'^:+\s*(.*)$', line):
            line = m.group(1)
        line = _EXTERNAL.sub(r'[\2](\1)', line)
        line = _ITALIC.sub(r'*\1*', _BOLD.sub(r'**\1**', line)).replace('****', '')
        lines.append(line.strip() if not line.startswith('  ') else line.rstrip())
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip() + '\n'


def page_url(site: str, title: str) -> str:
    from urllib.parse import quote
    return f'https://wiki.biligame.com/{site}/{quote(title.replace(" ", "_"), safe="/:")}'


def _exports(files: dict[str, dict[str, Any]]) -> list[tuple[str, int, dict[str, Any]]]:
    out = []
    for key, rec in files.items():
        parts = key.split('#')
        if len(parts) == 3 and parts[1] == 'export':
            out.append((parts[0], int(parts[2]), rec))
    return sorted(out, key=lambda x: (x[0], x[1]))


def render(target: Path, material_id: str, limit: int | None = None) -> dict[str, Any]:
    base, files, manifest = load_originals(target, material_id)
    pages: list[dict[str, Any]] = []
    skipped: dict[str, int] = {}
    sites: dict[str, dict[str, Any]] = {}
    for site, _, rec in _exports(files):
        info = sites.setdefault(site, {'exports': 0, 'pages': 0})
        info['exports'] += 1
        for p in iter_pages((base / rec['path']).read_bytes()):
            if p['ns'] != '0' or p.get('redirect') or not p['title']:
                skipped[site] = skipped.get(site, 0) + 1
                continue
            p.update(site=site, export=rec)
            pages.append(p)
            info['pages'] += 1
            if limit and len(pages) >= limit:
                break
        if limit and len(pages) >= limit:
            break
    names = unique_names([(f'{p["site"]}#{p["page_id"]}#{i}', f'{p["site"]}/{file_name(p["title"])}')
                          for i, p in enumerate(pages)])
    out: dict[str, bytes] = {}
    rows, dropped = [], []
    for i, p in enumerate(pages):
        rel = f'data/{names[f"{p["site"]}#{p["page_id"]}#{i}"]}.md'
        url = page_url(p['site'], p['title'])
        body = wikitext_to_md(p['text'], p['title']) if p['text'].strip() else ''
        if not re.sub(r'[\s#>*|｜：:-]', '', body):  # nothing readable: not shipped, listed in evidence/
            reason = 'empty_wikitext' if not p['text'].strip() else 'no_text_after_conversion'
            dropped.append([p['site'], p['title'], p['page_id'], p['revision_id'], url, reason, len(p['text'])])
            continue
        md = front_matter({'title': p['title'], 'site': p['site'], 'page_id': p['page_id'],
                           'revision_id': p['revision_id'], 'revision_timestamp': p['timestamp'],
                           'source_url': url, 'fetched_at': p['export']['fetched_at']})
        data = (md + '\n# ' + p['title'] + '\n\n' + body).encode('utf-8')
        out[rel] = data
        rows.append([p['site'], p['title'], p['page_id'], p['revision_id'], p['timestamp'], url,
                     p['export']['path'], p['export']['fetched_at'], rel, len(data)])
    return {'files': out, 'rows': rows, 'dropped': dropped, 'sites': sites, 'skipped': skipped, 'manifest': manifest}


def trial(target: Path, material_id: str, n: int) -> dict[str, bytes]:
    return dict(list(render(target, material_id, limit=n)['files'].items())[:n])


def build(target: Path, material_id: str) -> dict[str, Any]:
    base, files, _ = load_originals(target, material_id)
    verified = verify_originals(base, files)
    r = render(target, material_id)
    out = dict(r['files'])
    out[INDEX] = csv_bytes(INDEX_HEADER, r['rows'])
    out[DROPPED] = csv_bytes(DROPPED_HEADER, r['dropped'])
    reasons = {k: sum(1 for d in r['dropped'] if d[5] == k) for k in ('empty_wikitext', 'no_text_after_conversion')}
    skipped = sum(r['skipped'].values())
    scope = {'kind': 'full', 'summary': f'biligame wiki {len(r["sites"])} 站 {len(r["rows"])} 页正文 Markdown',
             'sites': len(r['sites']), 'pages': len(r['rows']), 'dropped_pages': reasons,
             'pages_by_site': {s: v['pages'] for s, v in sorted(r['sites'].items())},
             'skipped_non_article': r['skipped'], 'originals_verified': verified}
    out['schema.json'] = (json.dumps({
        'data/<site>/<title>.md': 'one main-namespace page: YAML front matter (title, site, page_id, revision_id, '
                                  'revision_timestamp, source_url, fetched_at) + Markdown body converted from wikitext; '
                                  'templates expanded to text or k：v lists, tables flattened, HTML stripped',
        INDEX: {'columns': INDEX_HEADER},
        DROPPED: {'columns': DROPPED_HEADER, 'note': 'pages with no readable text; not in data/'}}, ensure_ascii=False, indent=1) + '\n').encode()
    out['provenance.json'] = (json.dumps({
        'material_id': material_id, 'publisher': 'wiki.biligame.com (BWIKI)', 'generated_at': utc_now(),
        'originals': f'originals/{material_id}/ (MediaWiki API export XML + siteinfo, SHA-256 verified)',
        'converter': 'backend/core/skilldep_materials/biligame_wiki_finalizer.py (offline, latest revision wikitext)',
        'scope': scope}, ensure_ascii=False, indent=1) + '\n').encode()
    out['说明.md'] = (f'# {material_id} 整理说明\n\n'
                     f'- {utc_now()} 离线整理（biligame_wiki_finalizer）：{len(r["sites"])} 站，'
                     f'{len(r["rows"])} 页主命名空间正文转 Markdown（data/<站>/<标题>.md，索引 {INDEX}）。\n'
                     f'- 未作为正文交付：重定向/非主命名空间页 {skipped} 个（解析时跳过）；原始 wikitext 为空 '
                     f'{reasons["empty_wikitext"]} 页、转换后无可读文字（空模板/占位页）'
                     f'{reasons["no_text_after_conversion"]} 页，清单见 {DROPPED}。\n'
                     '- 目录/列表页与一句话短词条保留在 data/。\n').encode()
    return {'files': out, 'records': {INDEX: len(r['rows'])}, 'scope': scope, 'source': {'download_manifest':
            f'originals/{material_id}/manifest.json'}}


def main(argv: list[str] | None = None) -> int:
    return run_cli('biligame wiki exports -> Markdown package', MATERIALS, build, trial, argv)


if __name__ == '__main__':
    raise SystemExit(main())
