"""国家能源局电力可靠性年度报告（sd-915926f2731e）续采。"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-915926f2731e'
SOURCE = 'https://prpq.nea.gov.cn/kkxgl'
OUT_DIR = Path('F:/CodeYun/materials/m2610skilldependency/staging/small-cross-site-20261021/payload/sd-915926f2731e')
FIRST_MANIFEST = Path('F:/CodeYun/materials/m2610skilldependency/staging/small-cross-site-20261021/payload/sd-915926f2731e/manifests/9326c278d88feddbb280b26161b71b3c4a850628d1fed6bc586f74151f8bbf57.json')
MAX_BYTES = 20 * 1024 ** 3
GAP = (10.0, 20.0)
REPORT_TITLE = re.compile(r'(?:全国电力可靠性年度报告|电力可靠性指标报告|年度报告.*(?:勘误|更正)|可靠性.*(?:年度报告|指标报告))')
ACCESS_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '登录后继续', '请先登录', '登录后查看', '付费')
RATE_TEXTS = ('访问过于频繁', '请求过于频繁', '操作过于频繁', '限制访问', '限流', '请求频率',
              'too many requests', 'rate limit')
ALREADY_COVERED_DETAILS = {
    'https://prpq.nea.gov.cn/kkxgl/12011.html',  # 2024 report PDF was already acquired
    'https://prpq.nea.gov.cn/kkxgl/10968.html',  # 2023 report PDF was already acquired
    'https://prpq.nea.gov.cn/kkxgl/8882.html',   # both 2021 uploads were already acquired
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temp, path)


def _load_existing(root: Path) -> dict[str, dict]:
    """Verify the first-round originals; derived text is deliberately excluded."""
    data = json.loads(FIRST_MANIFEST.read_text(encoding='utf-8'))
    if data.get('material_id') != MATERIAL_ID:
        raise ValueError('首轮 manifest 素材 ID 不匹配')
    found = {}
    for e in data.get('files', []):
        path = root / e['path']
        if not path.is_file() or path.stat().st_size != int(e['bytes']):
            raise ValueError(f'首轮原始文件缺失或大小不符：{e["path"]}')
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != e['sha256']:
            raise ValueError(f'首轮原始文件 SHA-256 不符：{e["path"]}')
        url = e.get('url') or e.get('final_url')
        if not url:
            raise ValueError(f'首轮文件缺少 source URL：{e["path"]}')
        found[url] = {'path': e['path'], 'source_url': url, 'size_bytes': int(e['bytes']),
                      'sha256': digest, 'name': e.get('label'), 'first_round': True}
    return found


def _main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description='续采国家能源局电力可靠性年度报告及指标报告')
    parser.add_argument('--out', type=Path, default=OUT_DIR)
    args = parser.parse_args(argv)
    trial_value = os.environ.get('SKILLDEP_RESUME_TRIAL')
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = trial_value is not None and bool(trial_dir)
    limit = int(trial_value) if trial else None
    if limit is not None and limit < 0:
        parser.error('SKILLDEP_RESUME_TRIAL 必须为非负整数')
    root = Path(trial_dir) if trial else args.out

    from ..codehub import CodeHubSkillDep

    registry = None
    if not trial:
        registry = CodeHubSkillDep()
        try:
            assert_open(registry, SOURCE)
        except SiteBlocked as exc:
            print(json.dumps({'status': 'refused', 'error': str(exc)}, ensure_ascii=False))
            return 1

    try:
        files = {} if trial else _load_existing(OUT_DIR)
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1
    # Trial writes only into its scratch directory. Production reuses checked originals as-is.
    root.mkdir(parents=True, exist_ok=True)
    manifest_path = root / 'resume-manifest.json'
    if manifest_path.is_file():
        prior = json.loads(manifest_path.read_text(encoding='utf-8'))
        files.update(prior.get('files', {}))
    session = requests.Session()
    session.headers.update({'User-Agent': 'Mozilla/5.0 (compatible; SkillDepResume/1.0)', 'Referer': SOURCE})
    count = 0
    requested = False
    state = {'material_id': MATERIAL_ID, 'source_url': SOURCE, 'status': 'running', 'files': files}

    def get(url: str):
        nonlocal count, requested
        if limit is not None and count >= limit:
            raise StopIteration
        if requested:
            time.sleep(random.uniform(*GAP))
        requested = True
        count += 1
        response = session.get(url, timeout=60)
        low = response.content[:65536].decode('utf-8', errors='ignore').lower()
        reason = throttle_reason(response.status_code, response.content)
        rate_hit = next((s for s in RATE_TEXTS if s.lower() in low), None)
        reason = reason or (f'响应含限流文案“{rate_hit}”' if rate_hit else None)
        if reason:
            why = reason
            if registry:
                state['site_block'] = trip(registry, url, why)
            state.update(status='blocked', blocked_reason=why, blocked_url=url)
            raise RuntimeError(f'站点限流/访问限制，已熔断并停止：{why}')
        access_hit = next((s for s in ACCESS_TEXTS if s.lower() in low), None)
        if access_hit:
            why = f'响应出现登录/付费/验证码提示“{access_hit}”；停止，不绕过'
            state.update(status='access_required', blocked_reason=why, blocked_url=url)
            raise RuntimeError(why)
        response.raise_for_status()
        if not response.content.strip():
            if registry:
                state['site_block'] = trip(registry, url, '无提示空白页')
            state.update(status='blocked', blocked_reason='无提示空白页', blocked_url=url)
            raise RuntimeError('站点返回空白页，已熔断并停止')
        return response

    def save(url: str, title: str, body: bytes, suffix: str) -> None:
        nonlocal files
        used = sum(int(x['size_bytes']) for x in files.values())
        if used + len(body) > MAX_BYTES:
            state['stopped_reason'] = 'max_bytes'
            state['remaining_bytes'] = max(0, MAX_BYTES - used)
            raise RuntimeError('单素材 20GB 上限将被超过')
        clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', '_', title).strip(' .')[:100] or 'item'
        name = f'{hashlib.sha256(url.encode()).hexdigest()[:12]}-{clean}{suffix}'
        rel = f'files/{name}'
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        entry = {'path': rel, 'source_url': url, 'name': title, 'size_bytes': len(body),
                 'sha256': hashlib.sha256(body).hexdigest(), 'fetched_at': _now()}
        files[url] = entry
        state['files'] = files
        _json(manifest_path, {'material_id': MATERIAL_ID, 'source_url': SOURCE, 'files': files,
                              'updated_at': _now(), 'scope_complete': False})

    try:
        for page in range(1, 12):
            page_url = SOURCE if page == 1 else f'{SOURCE}/p/{page}.html'
            response = get(page_url)
            html = response.content.decode(response.encoding or 'utf-8', errors='replace')
            soup = BeautifulSoup(html, 'html.parser')
            rows = []
            for a in soup.select('div.l_r dl.dl_l dt a[href]'):
                title = a.get_text(' ', strip=True)
                if REPORT_TITLE.search(title):
                    url = urljoin(page_url, a['href'])
                    rows.append({'title': title, 'url': url})
            _json(root / 'listing.json', {'page': page, 'source_url': page_url, 'items': rows})
            if not rows:
                # Continue paging: irrelevant pages can occur between report entries.
                pass
            for row in rows:
                if row['url'] in files or row['url'] in ALREADY_COVERED_DETAILS:
                    continue
                detail = get(row['url'])
                detail_html = detail.content.decode(detail.encoding or 'utf-8', errors='replace')
                detail_soup = BeautifulSoup(detail_html, 'html.parser')
                content = detail_soup.select_one('div.fr.l_r')
                if content is None or not content.get_text(strip=True):
                    raise RuntimeError(f'详情页无有效正文，停止：{row["url"]}')
                save(row['url'], row['title'], detail.content, '.html')
                for anchor in content.select('a[href]'):
                    file_url = urljoin(row['url'], anchor['href'])
                    if not re.search(r'\.(pdf|docx?|xlsx?|zip|rar|ofd)(?:$|\?)', file_url, re.I):
                        continue
                    if file_url in files:
                        continue
                    blob = get(file_url).content
                    suffix = Path(file_url.split('?', 1)[0]).suffix.lower() or '.bin'
                    if suffix == '.pdf' and not blob.startswith(b'%PDF-'):
                        raise RuntimeError(f'附件不是有效 PDF，停止：{file_url}')
                    save(file_url, anchor.get_text(' ', strip=True) or row['title'], blob, suffix)
            state['pages_scanned'] = page
        state['status'] = 'done'
    except StopIteration:
        state['status'] = 'trial_limit'
    except Exception as exc:
        state.setdefault('status', 'failed')
        state['error'] = f'{type(exc).__name__}: {exc}'[:500]
    finally:
        state['finished_at'] = _now()
        state['request_count'] = count
        state['files'] = files
        _json(root / 'state.json', state)
        _json(manifest_path, {'material_id': MATERIAL_ID, 'source_url': SOURCE, 'files': files,
                              'updated_at': _now(), 'scope_complete': False})

    if trial:
        # Persist parseable source data even when the request budget ends after the list page.
        return 0 if (root / 'listing.json').is_file() and json.loads((root / 'listing.json').read_text(encoding='utf-8')).get('items') else 1

    size = sum(int(x['size_bytes']) for x in files.values())
    note = ('按栏目分页检索年报/可靠性指标报告，已核验首轮 6 个原始文件并跳过；' +
            f'本次累计原始文件 {len(files)} 个、{size} 字节。栏目仅有 11 页，年份/历史资料可能不完整。')
    if state.get('error'):
        note += f' 本轮停止原因：{state["error"][:400]}。'
    if state.get('stopped_reason') == 'max_bytes':
        note += f' 达到单素材 20GB 上限，尚余 {state.get("remaining_bytes", 0)} 字节额度，待续采。'
    record = {'device_id': registry.device_id, 'device_name': registry.device_name,
              'status': 'partial', 'availability': 'windows_local', 'source_url': SOURCE,
              'path': root.as_posix(), 'size_bytes': size, 'manifest_path': manifest_path.as_posix(),
              'manifest_sha256': hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
              'finished_at': _now(), 'scope': {'items': len(files), 'note': note}}
    result = register_and_verify(registry, MATERIAL_ID, record)
    print(json.dumps({'status': state['status'], 'requests': count, 'files': len(files),
                      'registered': result.get('registered'), 'register_error': result.get('register_error'),
                      'error': state.get('error')}, ensure_ascii=False))
    return 0 if result.get('registered') and state.get('status') == 'done' else 1


def main(argv=None) -> int:
    try:
        return _main(argv)
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
