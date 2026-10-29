"""Offline finalizer of the biligame wiki site-group materials (MediaWiki XML exports -> one Markdown per page).

Each package holds ``originals/<sd-id>/files/<site>/export-NNNN.xml`` (``Special:Export`` of main-namespace,
non-redirect pages) plus ``siteinfo.json``.  The latest revision's wikitext of every page becomes
``data/<site>/<title>.md`` (light wikitext -> Markdown: headings, emphasis, links, lists; templates and tables
are kept as wikitext so no content is dropped), indexed by ``data/pages.csv``.  Originals stay untouched.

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
_INTERNAL = re.compile(r'\[\[(?!(?:文件|File|Image|图像|分类|Category|媒体文件|Media):)([^\[\]|]+)(?:\|([^\[\]]*))?\]\]', re.I)
_EXTERNAL = re.compile(r'\[(https?://[^\s\]]+)\s+([^\]]+)\]')
_BOLD = re.compile(r"'''(.+?)'''")
_ITALIC = re.compile(r"''(.+?)''")
_COMMENT = re.compile(r'<!--.*?-->', re.S)


def wikitext_to_md(text: str) -> str:
    """Light, lossless-in-spirit conversion: structure becomes Markdown, everything else stays as wikitext."""
    text = _COMMENT.sub('', text.replace('\r\n', '\n'))
    lines = []
    for line in text.split('\n'):
        if m := _HEADING.match(line):
            line = '#' * len(m.group(1)) + ' ' + m.group(2)
        elif m := re.match(r'^([*#]+)\s*(.*)$', line):
            depth, body = len(m.group(1)), m.group(2)
            line = '  ' * (depth - 1) + ('1. ' if m.group(1)[-1] == '#' else '- ') + body
        line = _INTERNAL.sub(lambda m: m.group(2) if m.group(2) else m.group(1), line)
        line = _EXTERNAL.sub(r'[\2](\1)', line)
        line = _ITALIC.sub(r'*\1*', _BOLD.sub(r'**\1**', line))
        lines.append(line.rstrip())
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
    rows = []
    for i, p in enumerate(pages):
        rel = f'data/{names[f"{p["site"]}#{p["page_id"]}#{i}"]}.md'
        url = page_url(p['site'], p['title'])
        body = wikitext_to_md(p['text']) if p['text'].strip() else '（页面正文为空）\n'
        md = front_matter({'title': p['title'], 'site': p['site'], 'page_id': p['page_id'],
                           'revision_id': p['revision_id'], 'revision_timestamp': p['timestamp'],
                           'source_url': url, 'fetched_at': p['export']['fetched_at']})
        data = (md + '\n# ' + p['title'] + '\n\n' + body).encode('utf-8')
        out[rel] = data
        rows.append([p['site'], p['title'], p['page_id'], p['revision_id'], p['timestamp'], url,
                     p['export']['path'], p['export']['fetched_at'], rel, len(data)])
    return {'files': out, 'rows': rows, 'sites': sites, 'skipped': skipped, 'manifest': manifest}


def trial(target: Path, material_id: str, n: int) -> dict[str, bytes]:
    return dict(list(render(target, material_id, limit=n)['files'].items())[:n])


def build(target: Path, material_id: str) -> dict[str, Any]:
    base, files, _ = load_originals(target, material_id)
    verified = verify_originals(base, files)
    r = render(target, material_id)
    out = dict(r['files'])
    out[INDEX] = csv_bytes(INDEX_HEADER, r['rows'])
    empty = sum(1 for f in r['files'].values() if f.rstrip().endswith('（页面正文为空）'.encode()))
    scope = {'kind': 'full', 'summary': f'biligame wiki {len(r["sites"])} 站 {len(r["rows"])} 页正文 Markdown',
             'sites': len(r['sites']), 'pages': len(r['rows']), 'empty_pages': empty,
             'pages_by_site': {s: v['pages'] for s, v in sorted(r['sites'].items())},
             'skipped_non_article': r['skipped'], 'originals_verified': verified}
    out['schema.json'] = (json.dumps({
        'data/<site>/<title>.md': 'one main-namespace page: YAML front matter (title, site, page_id, revision_id, '
                                  'revision_timestamp, source_url, fetched_at) + Markdown body converted from wikitext; '
                                  'templates/tables kept as wikitext',
        INDEX: {'columns': INDEX_HEADER}}, ensure_ascii=False, indent=1) + '\n').encode()
    out['provenance.json'] = (json.dumps({
        'material_id': material_id, 'publisher': 'wiki.biligame.com (BWIKI)', 'generated_at': utc_now(),
        'originals': f'originals/{material_id}/ (MediaWiki API export XML + siteinfo, SHA-256 verified)',
        'converter': 'backend/core/skilldep_materials/biligame_wiki_finalizer.py (offline, latest revision wikitext)',
        'scope': scope}, ensure_ascii=False, indent=1) + '\n').encode()
    return {'files': out, 'records': {INDEX: len(r['rows'])}, 'scope': scope, 'source': {'download_manifest':
            f'originals/{material_id}/manifest.json'}}


def main(argv: list[str] | None = None) -> int:
    return run_cli('biligame wiki exports -> Markdown package', MATERIALS, build, trial, argv)


if __name__ == '__main__':
    raise SystemExit(main())
