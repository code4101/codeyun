"""Offline finalizer of 国家药品不良反应监测中心「安全警示」栏目 (sd-87bb50b0166b): article HTML -> Markdown.

The download kept every column/list/article page under ``originals/<sd-id>/files/pages/NNNN.html`` and page
attachments under ``files/att/``.  Each ``kind=article`` page becomes ``data/<column>/<date>_<title>.md`` with the
article body (``div.TRS_Editor``/``div.detailCss``) converted to Markdown and links made absolute; attachments stay
in ``originals/`` and are referenced from the article front matter.  ``data/articles.csv`` indexes them.

    uv run python -m backend.core.skilldep_materials.nmpa_warning_finalizer --trial 5
    uv run python -m backend.core.skilldep_materials.nmpa_warning_finalizer --build --register
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from markdownify import markdownify

from .finalize import csv_bytes
from .offline_finalize_common import (file_name, front_matter, load_originals, run_cli, unique_names, utc_now,
                                      verify_originals)

MATERIAL_ID = 'sd-87bb50b0166b'
INDEX = 'data/articles.csv'
INDEX_HEADER = ['column', 'title', 'publish_date', 'source_url', 'original', 'fetched_at', 'attachments', 'md_path',
                'md_bytes']
COLUMNS = {'drug_aqjs_jjkx': '药物警戒快讯', 'drug_aqjs_sjbg': '数据报告', 'drug_aqjs_smssggg': '说明书修订公告',
           'drug_aqjs_xxtb': '信息通报'}
_DATE = re.compile(r'(\d{4}-\d{2}-\d{2})')


def decode_html(data: bytes) -> str:
    """The site declares utf-8 but serves GBK on some pages: strict utf-8 first, then GB18030."""
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return data.decode('gb18030', errors='replace')


def parse_article(html: str, url: str) -> dict[str, Any]:
    """``{title, date, body_md}`` of one article page."""
    soup = BeautifulSoup(html, 'html.parser')
    body = soup.find(class_='TRS_Editor') or soup.find(class_='detailCss')
    title, date = '', ''
    holder = soup.find(class_='detailCss')
    if holder is not None:
        for div in holder.find_all_previous('div', limit=6):
            text = ' '.join(div.get_text(' ', strip=True).split())
            style = div.get('style') or ''
            if not date and 'margin-bottom' in style and _DATE.search(text) and len(text) < 40:
                date = _DATE.search(text).group(1)
            elif not title and '0951C1' in style and text:
                title = text
    if not title and soup.title:
        title = ' '.join(soup.title.get_text().split())
    if body is None:
        return {'title': title, 'date': date, 'body_md': ''}
    for tag in body.find_all(['a', 'img']):
        attr = 'href' if tag.name == 'a' else 'src'
        if tag.get(attr):
            tag[attr] = urljoin(url, tag[attr])
    md = markdownify(str(body), heading_style='ATX', strip=['span', 'font'])
    md = re.sub(r'[ \t\xa0]+\n', '\n', md)
    md = md.replace('****', '')  # adjacent <strong> runs: '**2018****年' -> '**2018年'
    return {'title': title, 'date': date, 'body_md': re.sub(r'\n{3,}', '\n\n', md).strip() + '\n'}


def column_of(url: str) -> str:
    m = re.search(r'/(drug_aqjs_[a-z]+)/', url)
    return COLUMNS.get(m.group(1), m.group(1)) if m else '其他'


def render(target: Path, material_id: str, limit: int | None = None) -> dict[str, Any]:
    base, files, _ = load_originals(target, material_id)
    atts: dict[str, list[str]] = {}
    for rec in files.values():
        if rec['path'].startswith('files/att/') and rec.get('page'):
            atts.setdefault(rec['page'], []).append(f'originals/{material_id}/{rec["path"]}')
    articles = []
    for rec in sorted(files.values(), key=lambda r: r['path']):
        if rec.get('kind') != 'article':
            continue
        a = parse_article(decode_html((base / rec['path']).read_bytes()), rec['source_url'])
        a.update(rec=rec, column=column_of(rec['source_url']))
        articles.append(a)
        if limit and len(articles) >= limit:
            break
    names = unique_names([(a['rec']['path'], f'{a["column"]}/{file_name((a["date"] + "_" if a["date"] else "") + a["title"])}')
                          for a in articles])
    out: dict[str, bytes] = {}
    rows = []
    for a in articles:
        rec = a['rec']
        rel = f'data/{names[rec["path"]]}.md'
        attached = atts.get(rec['source_url'], [])
        head = front_matter({'title': a['title'], 'column': a['column'], 'publish_date': a['date'],
                             'source_url': rec['source_url'], 'fetched_at': rec['fetched_at'],
                             'original': f'originals/{material_id}/{rec["path"]}',
                             'attachments': attached or None})
        data = (head + '\n# ' + a['title'] + '\n\n' + (a['body_md'] or '（页面无正文）\n')).encode('utf-8')
        out[rel] = data
        rows.append([a['column'], a['title'], a['date'], rec['source_url'], f'originals/{material_id}/{rec["path"]}',
                     rec['fetched_at'], ';'.join(attached), rel, len(data)])
    return {'files': out, 'rows': rows}


def trial(target: Path, material_id: str, n: int) -> dict[str, bytes]:
    return render(target, material_id, limit=n)['files']


def build(target: Path, material_id: str) -> dict[str, Any]:
    base, files, _ = load_originals(target, material_id)
    verified = verify_originals(base, files)
    r = render(target, material_id)
    out = dict(r['files'])
    out[INDEX] = csv_bytes(INDEX_HEADER, r['rows'])
    by_col: dict[str, int] = {}
    for row in r['rows']:
        by_col[row[0]] = by_col.get(row[0], 0) + 1
    empty = sum(1 for f in r['files'].values() if f.rstrip().endswith('（页面无正文）'.encode()))
    scope = {'kind': 'full', 'summary': f'国家药品不良反应监测中心安全警示 {len(r["rows"])} 篇文章正文 Markdown',
             'articles': len(r['rows']), 'articles_by_column': by_col, 'empty_articles': empty,
             'undated_articles': sum(1 for row in r['rows'] if not row[2]), 'originals_verified': verified}
    old = target / 'provenance.json'
    download_prov = json.loads(old.read_text(encoding='utf-8')) if old.is_file() else None
    out['schema.json'] = (json.dumps({
        'data/<栏目>/<日期>_<标题>.md': 'one article: YAML front matter (title, column, publish_date, source_url, '
                                    'fetched_at, original, attachments) + Markdown body',
        INDEX: {'columns': INDEX_HEADER}}, ensure_ascii=False, indent=1) + '\n').encode()
    out['provenance.json'] = (json.dumps({
        'material_id': material_id, 'publisher': '国家药品监督管理局药品评价中心（国家药品不良反应监测中心）',
        'source_url': 'https://www.cdr-adr.org.cn/drug_1/aqjs_1/', 'generated_at': utc_now(),
        'originals': f'originals/{material_id}/ (column/list/article HTML + attachments, SHA-256 verified)',
        'converter': 'backend/core/skilldep_materials/nmpa_warning_finalizer.py (offline HTML -> Markdown)',
        'scope': scope, 'download_provenance': download_prov}, ensure_ascii=False, indent=1) + '\n').encode()
    return {'files': out, 'records': {INDEX: len(r['rows'])}, 'scope': scope,
            'source': {'download_manifest': f'originals/{material_id}/manifest.json'}}


def main(argv: list[str] | None = None) -> int:
    return run_cli('药监安全警示 article pages -> Markdown package', [MATERIAL_ID], build, trial, argv)


if __name__ == '__main__':
    raise SystemExit(main())
