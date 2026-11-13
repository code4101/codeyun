"""论文实体与收藏正交：引用按 arXiv/DOI/标题合并，缓存 PDF 不改变收藏意图。"""
import hashlib
import json
import re
import threading
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query
from types import SimpleNamespace
from functools import lru_cache
from uuid import uuid4
from pydantic import BaseModel
from backend.core.access.feature_access_guard import require_feature_access_dependency
from .paper_library import collections
from .papers import summary, sources, get_refs
from .settings import get_settings

router = APIRouter(prefix='/discovery')
guard = Depends(require_feature_access_dependency('paper-research.papers'))
lock = threading.RLock()


def plain(value):
    return re.sub('<[^>]+>', '', value or '').strip()


def state_path(user):
    return get_settings().data_dir / 'reading-lists' / f'{user.id}.json'


def state(user):
    path = state_path(user)
    return json.loads(path.read_text('utf-8')) if path.exists() else {}


def build_discovery_catalog():
    saved = {}
    items = {}
    aliases = {}
    for collection in collections():
        for p in collection['papers']:
            if p['id'] in items:
                continue
            s = summary(p['id']); m = s.get('meta') or {}
            src = sources(p['id'])
            docfile = src / 'paper_html/doc.json'
            doc = json.loads(docfile.read_text('utf-8')) if docfile.exists() else {}
            blocks = doc.get('blocks', [])
            # Abstract follows its heading, stopping at the next section.
            abstract = []
            active = False
            for b in blocks:
                if b['t'] == 'h':
                    if active: break
                    active = bool(re.search('abstract|摘要', b.get('en', '') + b.get('zh', ''), re.I))
                elif active and b['t'] == 'p': abstract.append(plain(b.get('zh') or b.get('en')))
            local = src / 'discovery.zh.json'
            zh = json.loads(local.read_text('utf-8')) if local.exists() else {}
            item = {**p, **s, 'title': m.get('title') or p['id'],
                    'title_zh': zh.get('title_zh') or s['title_zh'],
                    'abstract_zh': zh.get('abstract_zh') or '\n'.join(abstract),
                    'abstract': m.get('abstract') or '', 'collection': collection['id'],
                    'collection_name': collection['name'], 'mine': saved.get(p['id'], True),
                    'href': f'/paper-research/papers/{p["id"]}', 'cited_by': []}
            items[p['id']] = item
            aliases['arxiv:' + p['arxiv']] = p['id']
            aliases['title:' + re.sub(r'\W', '', item['title'].lower())] = p['id']
    for key in list(items):
        for ref in get_refs(key, None).values():
            if not ref.get('title'): continue
            title_identity = 'title:' + re.sub(r'\W', '', ref['title'].lower())
            identity = 'arxiv:' + ref['arxiv'] if ref.get('arxiv') else title_identity
            rid = aliases.get(identity) or aliases.get(title_identity) or ('ref-' + hashlib.sha256(identity.encode()).hexdigest()[:24])
            aliases[identity] = rid
            aliases[title_identity] = rid
            if rid not in items:
                items[rid] = {'id': rid, 'title': ref['title'], 'title_zh': ref.get('title_zh') or '',
                    'abstract_zh': ref.get('abstract_zh') or '', 'abstract': '',
                    'meta': {'authors': [ref.get('authors') or ''], 'published': str(ref.get('year') or ''),
                             'venue': {'name': ref['venue']} if ref.get('venue') else None},
                    'topic': '', 'collection': 'references', 'collection_name': '引用文献',
                    'has_pdf': bool(ref.get('pdf')), 'has_html': False, 'mine': saved.get(rid, False),
                    'href': f'/paper-research/papers/{key}/ref/{ref["n"]}' if ref.get('pdf') else ref.get('url') or '',
                    'cited_by': []}
            if not any(source['id'] == key for source in items[rid]['cited_by']):
                items[rid]['cited_by'].append({'id': key, 'title': items[key]['title_zh'] or items[key]['title']})
    translations = get_settings().data_dir / 'discovery-translations.json'
    translated = json.loads(translations.read_text('utf-8')) if translations.exists() else {}
    for key, item in items.items():
        item.update({k: v for k, v in translated.get(key, {}).items() if k in ('title_zh', 'abstract_zh') and v})
    return {'items': list(items.values())}


def rebuild_discovery_cache():
    """资料导入／翻译完成后显式重建；页面请求绝不扫描正文和引用文件。"""
    catalog = build_discovery_catalog()
    for item in catalog['items']:
        item.pop('abstract', None)
        item.pop('abstract_zh', None)
        meta = item.get('meta') or {}
        item['meta'] = {k: meta[k] for k in ('authors', 'people', 'published', 'venue') if k in meta}
    path = get_settings().data_dir / 'discovery-index.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.' + uuid4().hex + '.tmp')
    temp.write_text(json.dumps(catalog, ensure_ascii=False, separators=(',', ':')), 'utf-8')
    temp.replace(path)
    return catalog


@lru_cache(maxsize=2)
def _read_index(path: str, modified: int, size: int):
    data = json.loads(Path(path).read_text('utf-8'))
    return data, {p['id'] for p in data['items']}


def cached_catalog():
    path = get_settings().data_dir / 'discovery-index.json'
    if not path.exists():
        raise HTTPException(503, '论文目录尚未生成，请运行论文目录更新任务')
    info = path.stat()
    return _read_index(str(path), info.st_mtime_ns, info.st_size)


def discovery(user, group='all'):
    catalog, _ = cached_catalog()
    saved = state(user)
    items = []
    counts = {'mine': 0, 'references': 0}
    for original in catalog['items']:
        mine = saved.get(original['id'], original['mine'])
        kind = 'mine' if mine else 'references'
        counts[kind] += 1
        if group == 'all' or group == kind:
            items.append({**original, 'mine': mine})
    return {'items': items, 'counts': counts}


@router.get('')
def list_discovery(group: str = Query('all', pattern='^(all|mine|references)$'), user=guard):
    return discovery(user, group)


class Membership(BaseModel):
    mine: bool


@router.put('/{key}/membership')
def set_membership(key: str, body: Membership, user=guard):
    if not user: raise HTTPException(401, '请先登录')
    if key not in cached_catalog()[1]:
        raise HTTPException(404, '没有这篇论文')
    with lock:
        data = state(user); data[key] = body.mine
        path = state_path(user); path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp'); tmp.write_text(json.dumps(data), 'utf-8'); tmp.replace(path)
    return {'mine': body.mine}
