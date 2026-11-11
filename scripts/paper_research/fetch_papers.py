"""下载已登记的 arXiv 论文及原始元信息，供 CodeYun 论文库直接阅读。

用法：uv run python scripts/paper_research/fetch_papers.py <论文 id> [...]
先在 paper_library.json 登记，再运行本入口。目录解析统一使用论文库公共接口；
不调用模型，不把未核实的发表位置写进 metadata。重复执行保留已有 PDF。
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import xlproject.loadenv  # noqa: E402,F401
import httpx  # noqa: E402
from bs4 import BeautifulSoup  # noqa: E402
from backend.core.paper_research.paper_library import paper_dir, papers  # noqa: E402


def parse_metadata(html: str, arxiv: str) -> dict:
    soup = BeautifulSoup(html, 'html.parser')
    title = soup.select_one('meta[name="citation_title"]')
    if not title or not title.get('content'):
        raise ValueError('arXiv 页面未包含论文元信息')
    canonical = soup.select_one('meta[name="citation_arxiv_id"]')
    if canonical and str(canonical.get('content', '')).split('v')[0] != arxiv:
        raise ValueError('arXiv 号不一致')
    history = soup.select_one('.dateline')
    history_text = history.get_text(' ', strip=True) if history else ''
    dates = re.findall(r'\d{1,2} [A-Za-z]{3} \d{4}', history_text)
    iso = [datetime.strptime(d, '%d %b %Y').date().isoformat() for d in dates]
    version = re.search(r'this version,\s*v(\d+)', history_text)
    abstract = soup.select_one('blockquote.abstract')
    return {
        'arxiv': arxiv, 'title': title['content'],
        'authors': [m.get('content', '') for m in soup.select('meta[name="citation_author"]')],
        'published': iso[0] if iso else '', 'updated': iso[-1] if iso else '',
        'version': int(version[1]) if version else 1,
        'abstract': re.sub(r'^Abstract:\s*', '', abstract.get_text(' ', strip=True)) if abstract else '',
        'url': f'https://arxiv.org/abs/{arxiv}',
    }


def fetch_paper(key: str) -> dict:
    entry = papers().get(key)
    if entry is None:
        raise ValueError(f'未登记的论文：{key}')
    arxiv = entry['arxiv']
    with httpx.Client(follow_redirects=True, timeout=90, trust_env=False) as client:
        response = client.get(f'https://arxiv.org/abs/{arxiv}')
        response.raise_for_status()
        metadata = parse_metadata(response.text, arxiv)
        src = paper_dir(key) / 'sources'
        src.mkdir(parents=True, exist_ok=True)
        pdf = src / 'paper.pdf'
        if not pdf.exists():
            response = client.get(f'https://arxiv.org/pdf/{arxiv}')
            response.raise_for_status()
            if not response.content.startswith(b'%PDF-'):
                raise ValueError('arXiv 未返回有效 PDF')
            pending = pdf.with_suffix('.part')
            pending.write_bytes(response.content)
            pending.replace(pdf)
        meta = src / 'paper.meta.json'
        existing = json.loads(meta.read_text('utf-8')) if meta.exists() else {}
        pending = meta.with_suffix('.part')
        pending.write_text(json.dumps({**existing, **metadata}, ensure_ascii=False, indent=2), 'utf-8')
        pending.replace(meta)
    return {'id': key, 'title': metadata['title'], 'pdf_bytes': pdf.stat().st_size}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('papers', nargs='+')
    args = parser.parse_args()
    for key in args.papers:
        print(json.dumps(fetch_paper(key), ensure_ascii=False))
    from backend.core.paper_research.discovery import rebuild_discovery_cache
    rebuild_discovery_cache()
