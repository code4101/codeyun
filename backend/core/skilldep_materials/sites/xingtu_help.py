"""巨量星图帮助中心平台规则与审核规范（sd-d74e33cd3af4）续采适配器。

首轮（dl_sd-d74e33cd3af4.py）用无头浏览器渲染 4 端帮助中心的 __NUXT__ 目录树，按
平台协议/平台规则/审核规范取 176 篇正文 HTML，并下载正文引用图片。本适配器沿用同一
目录、同一 manifest、同一 12–18 秒请求间隔，跳过已落盘文件，只补未取部分（主要是
257 张图片）。403/412/429/限流文案立即 site_guard.trip 并停；验证码/登录页停且不熔断；
单素材 20GB 上限。

``python -m backend.core.skilldep_materials.sites.xingtu_help [--max-bytes N] [--max-docs N] [--no-register]``
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..codehub import CodeHubSkillDep
from ..page_set import CAPTCHA_TEXTS
from ..progress import bytes_on_disk
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-d74e33cd3af4'
SOURCE_URL = 'https://www.xingtu.cn/help-center/mcn/11215'
B = 'https://www.xingtu.cn/help-center/'
ENDS = ['mcn', 'author', 'demander', 'facilitator']
TOPS = ('平台协议', '平台规则', '审核规范')
GAP = (12, 18)
PKG = Path(r'F:\data\m2610skilldep\市场营销\活动与整合营销执行\巨量星图帮助中心平台规则与审核规范_sd-d74e33cd3af4')
OUT = PKG / 'originals' / MATERIAL_ID
MAX_BYTES = 20 * 1024 ** 3
LOGIN_TEXTS = ('请登录', '登录后', '付费', '购买', '会员', '授权申请')

log = logging.getLogger('xingtu_help')


class StopRun(RuntimeError):
    def __init__(self, msg: str, code: int = 1, throttle: bool = False):
        super().__init__(msg)
        self.code = code
        self.throttle = throttle


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.part')
    tmp.write_bytes(data)
    os.replace(tmp, path)


def find_tree(obj: Any):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from find_tree(v)
    elif isinstance(obj, list):
        if obj and all(isinstance(x, dict) and 'mappingName' in x for x in obj):
            yield obj
        else:
            for v in obj:
                yield from find_tree(v)


def leaves(nodes, path=()):
    for n in nodes or []:
        p = path + (n.get('mappingName') or '',)
        ch = n.get('children') or []
        if ch:
            yield from leaves(ch, p)
        else:
            yield str(n.get('mappingId')), p


def _manifest_path(out: Path) -> Path:
    return out / 'manifest.json'


def load_manifest(out: Path) -> dict[str, Any]:
    p = _manifest_path(out)
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding='utf-8'))
        except Exception:  # noqa: BLE001
            pass
    return {'material_id': MATERIAL_ID, 'files': {}, 'plan': []}


def save_manifest(out: Path, manifest: dict[str, Any]) -> None:
    manifest.update(file_count=len(manifest['files']),
                    payload_bytes=sum(e.get('size_bytes', 0) + e.get('text_bytes', 0) for e in manifest['files'].values()),
                    updated_at=now())
    write_atomic(_manifest_path(out), json.dumps(manifest, ensure_ascii=False, indent=1).encode('utf-8'))


def has_entry(out: Path, manifest: dict[str, Any], key: str) -> bool:
    e = manifest['files'].get(key)
    if not e:
        return False
    p = out / e['path']
    return p.is_file() and p.stat().st_size == e.get('size_bytes', -1)


def put_entry(out: Path, manifest: dict[str, Any], key: str, rel: str, body: bytes, ctype: str = '', **meta) -> dict[str, Any]:
    p = out / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)
    e = {'path': rel, 'source_url': meta.pop('url', key), 'size_bytes': len(body),
         'sha256': hashlib.sha256(body).hexdigest(), 'content_type': ctype, 'fetched_at': now(), **meta}
    manifest['files'][key] = e
    return e


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.xingtu_help')
    ap.add_argument('--max-bytes', type=int, default=MAX_BYTES)
    ap.add_argument('--max-docs', type=int, default=None)
    ap.add_argument('--out', type=Path, default=None)
    ap.add_argument('--no-register', action='store_true')
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = bool(trial_dir)
    trial_budget = 0
    if trial:
        try:
            trial_budget = int(os.environ.get('SKILLDEP_RESUME_TRIAL', '0'))
        except ValueError:
            trial_budget = 0
        out = Path(trial_dir)
    else:
        out = Path(args.out) if args.out else OUT
    out.mkdir(parents=True, exist_ok=True)

    max_bytes = int(args.max_bytes)
    hub = None
    if not trial:
        hub = CodeHubSkillDep()
        try:
            assert_open(hub, SOURCE_URL)
        except SiteBlocked as exc:
            print(str(exc))
            return 2

    manifest = load_manifest(out)
    last_request = {'t': 0.0}
    requests_used = {'n': 0}

    def can_request() -> bool:
        if trial and trial_budget > 0 and requests_used['n'] >= trial_budget:
            return False
        return True

    def count_request() -> None:
        requests_used['n'] += 1

    def wait_gap() -> None:
        if last_request['t']:
            d = random.uniform(*GAP) - (time.time() - last_request['t'])
            if d > 0:
                time.sleep(d)
        last_request['t'] = time.time()

    page = None
    try:
        from DrissionPage import ChromiumOptions, ChromiumPage
        co = ChromiumOptions().headless(True).auto_port(True)
        co.set_argument('--no-sandbox')
        page = ChromiumPage(co)
    except Exception as exc:  # noqa: BLE001
        print(f'浏览器启动失败：{type(exc).__name__}: {exc}')
        return 1

    ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'
    try:
        ua = page.user_agent or ua
    except Exception:  # noqa: BLE001
        pass

    def render(url: str, settle_sel: str = '.page-content', min_chars: int = 200, max_wait: int = 15):
        nonlocal page
        if hub is not None:
            assert_open(hub, url)
        if not can_request():
            raise StopRun('试跑请求预算已用完', 0)
        wait_gap()
        count_request()
        try:
            page.get(url, timeout=60)
        except Exception as exc:  # noqa: BLE001
            raise StopRun(f'页面打开失败 {type(exc).__name__}: {exc}', 1)
        t0 = time.time()
        prev = -1
        txt = ''
        while time.time() - t0 < max_wait:
            time.sleep(2)
            e = page.ele(f'css:{settle_sel}', timeout=1)
            txt = e.text if e else ''
            if len(txt) == prev and len(txt) >= min_chars:
                break
            prev = len(txt)
        html = page.html
        try:
            body = page.ele('tag:body').text if page.ele('tag:body', timeout=1) else ''
        except Exception:  # noqa: BLE001
            body = ''
        low = (body or '').lower()
        if any(t.lower() in low for t in CAPTCHA_TEXTS):
            raise StopRun(f'验证码页，停止且不绕过：{url}', 3)
        if any(t in (body or '') for t in LOGIN_TEXTS) and len((txt or '').strip()) < 200:
            raise StopRun(f'需要登录/付费，停止：{url}', 3)
        if '访问过于频繁' in (body or '') or '限制访问' in (body or '') or not (body or '').strip():
            if hub is not None:
                trip(hub, url, '访问过于频繁/空白页')
            raise StopRun(f'限流：{url}', 2, throttle=True)
        last_request['t'] = time.time()
        return html, txt

    gaps: list[str] = []
    docs_ok = 0
    imgs: dict[str, str] = {}
    stopped_code = 0
    stopped_msg = ''

    try:
        # Build plan (reuse manifest.plan if present)
        plan = manifest.get('plan') or []
        if not plan:
            built = []
            for e in ENDS:
                key = f'{B}{e}#nuxt-tree'
                if key in manifest['files'] and has_entry(out, manifest, key):
                    try:
                        tree = json.loads((out / manifest['files'][key]['path']).read_text(encoding='utf-8'))
                    except Exception:  # noqa: BLE001
                        tree = None
                else:
                    tree = None
                if tree is None:
                    html, txt = render(B + e, settle_sel='body', min_chars=50)
                    try:
                        nuxt = page.run_js('return JSON.stringify(window.__NUXT__ || null)')
                        cands = list(find_tree(json.loads(nuxt or 'null')))
                        tree = max(cands, key=lambda l: len(json.dumps(l, ensure_ascii=False))) if cands else []
                    except Exception as exc:  # noqa: BLE001
                        log.warning('nuxt parse failed %s: %s', e, exc)
                        tree = []
                    rel = f'files/{e}/tree.json'
                    put_entry(out, manifest, key, rel, json.dumps(tree, ensure_ascii=False).encode('utf-8'),
                              'application/json', url=B + e, check_empty=False)
                    save_manifest(out, manifest)
                docs = [(m, p) for m, p in leaves(tree) if p and p[0] in TOPS]
                for m, p in docs:
                    built.append({'end': e, 'id': m, 'path': '/'.join(p)})
            plan = built
            manifest['plan'] = plan
            save_manifest(out, manifest)

        if trial:
            # Trial: keep plan full but stop after a couple of docs; still build all trees first.
            pass

        max_docs = args.max_docs
        processed_docs = 0
        for item in plan:
            if max_docs is not None and processed_docs >= max_docs:
                break
            if trial and requests_used['n'] >= trial_budget and processed_docs > 0:
                break
            if bytes_on_disk(out) >= max_bytes:
                raise StopRun(f'达到单素材上限 {max_bytes} 字节', 4)
            e = item['end']
            m = item['id']
            p = item['path']
            path_str = p if isinstance(p, str) else '/'.join(p)
            title = path_str.split('/')[-1]
            u = f'{B}{e}/{m}'
            if not has_entry(out, manifest, u):
                try:
                    html, txt = render(u)
                except StopRun:
                    raise
                except Exception as exc:  # noqa: BLE001
                    log.warning('render error, restart browser: %s %s', type(exc).__name__, u)
                    try:
                        page.quit()
                    except Exception:  # noqa: BLE001
                        pass
                    from DrissionPage import ChromiumOptions, ChromiumPage
                    co = ChromiumOptions().headless(True).auto_port(True)
                    co.set_argument('--no-sandbox')
                    page = ChromiumPage(co)
                    try:
                        html, txt = render(u)
                    except StopRun:
                        raise
                    except Exception as exc2:  # noqa: BLE001
                        gaps.append(f'{e}/{m} {title}（渲染失败 {type(exc2).__name__}）')
                        save_manifest(out, manifest)
                        continue
                ent = put_entry(out, manifest, u, f'files/{e}/{m}.html', html.encode('utf-8'), 'text/html',
                                url=u, check_empty=False, rendered=True, body_chars=len(txt), title=title,
                                nav=path_str, end=e)
                if len(txt) < 200:
                    ent['empty'] = f'渲染后正文 {len(txt)} 字'
                save_manifest(out, manifest)
            ent = manifest['files'].get(u, {})
            if ent.get('body_chars', 0) >= 200:
                docs_ok += 1
                try:
                    s = BeautifulSoup((out / ent['path']).read_text(encoding='utf-8', errors='replace'), 'html.parser')
                    pc = s.select_one('.page-content')
                    for im in (pc.find_all('img') if pc else []):
                        src = im.get('src') or im.get('data-src') or ''
                        if src.startswith('data:') or not src:
                            continue
                        imgs.setdefault(urljoin(u, src), u)
                except Exception as exc:  # noqa: BLE001
                    log.warning('parse images failed %s: %s', u, exc)
            else:
                gaps.append(f'{e}/{m} {title}（正文 {ent.get("body_chars")} 字）')
            processed_docs += 1

            if processed_docs % 20 == 0:
                log.info('doc %d/%d %s %s', processed_docs, len(plan), e, m)
                save_manifest(out, manifest)

        # Download images
        http = None
        try:
            import requests
            http = requests.Session()
            http.trust_env = False
            http.headers['User-Agent'] = ua
        except Exception:  # noqa: BLE001
            http = None

        for j, (iu, ref) in enumerate(list(imgs.items())):
            if has_entry(out, manifest, iu):
                continue
            if bytes_on_disk(out) >= max_bytes:
                raise StopRun(f'达到单素材上限 {max_bytes} 字节', 4)
            if trial and requests_used['n'] >= trial_budget:
                break
            if not can_request():
                break
            if http is None:
                break
            assert_open(hub, iu) if hub is not None else None
            wait_gap()
            count_request()
            try:
                r = http.get(iu, timeout=60, headers={'Referer': ref})
            except Exception as exc:  # noqa: BLE001
                gaps.append(f'图片 {iu}（{type(exc).__name__}）')
                continue
            body = r.content
            reason = throttle_reason(r.status_code, body)
            if reason:
                if hub is not None:
                    trip(hub, iu, reason)
                raise StopRun(f'限流：{iu} {reason}', 2, throttle=True)
            if r.status_code >= 400 or len(body) < 200:
                gaps.append(f'图片 {iu}（HTTP {r.status_code}）')
                continue
            fn = re.sub(r'[^\w.\-]', '_', iu.split('?')[0].rsplit('/', 1)[-1])[-80:] or f'img{j}'
            idx = sum(1 for v in manifest['files'].values() if 'images/' in (v.get('path') or ''))
            rel = f'files/images/{idx:04d}_{fn}'
            put_entry(out, manifest, iu, rel, body, r.headers.get('Content-Type', ''), url=iu, referer=ref)
            if (j + 1) % 20 == 0:
                save_manifest(out, manifest)
        save_manifest(out, manifest)

    except SiteBlocked as exc:
        stopped_code = 2
        stopped_msg = str(exc)
        log.error('REFUSED %s', exc)
    except StopRun as exc:
        stopped_code = exc.code if exc.code else (2 if exc.throttle else 3)
        stopped_msg = str(exc)
        log.error('STOP %s', exc)
    except Exception as exc:  # noqa: BLE001
        stopped_code = 1
        stopped_msg = f'{type(exc).__name__}: {exc}'
        log.error('FAILED %s', exc)
    finally:
        if page is not None:
            try:
                page.quit()
            except Exception:  # noqa: BLE001
                pass
        save_manifest(out, manifest)

    # Registration (formal mode only)
    if trial:
        files = [p for p in out.rglob('*') if p.is_file()]
        print(json.dumps({'trial': True, 'requests': requests_used['n'], 'files': len(files),
                          'out': str(out)}, ensure_ascii=False, indent=2))
        return 0 if files else 1

    total_imgs = len(imgs)
    downloaded_imgs = sum(1 for u in imgs if has_entry(out, manifest, u))
    all_docs_ok = (len(plan) > 0 and docs_ok >= len(plan))
    all_imgs_ok = (total_imgs == 0 or downloaded_imgs >= total_imgs)
    cap_hit = bytes_on_disk(out) >= max_bytes and (not all_docs_ok or not all_imgs_ok)

    if stopped_code in (2, 3):
        status = 'partial' if any(has_entry(out, manifest, u) for u in [x['end'] and f"{B}{x['end']}/{x['id']}" for x in (manifest.get('plan') or [])]) else 'failed'
    elif cap_hit:
        status = 'partial'
    elif all_docs_ok and all_imgs_ok and not gaps:
        status = 'downloaded'
    else:
        status = 'partial'

    note = f'星图帮助中心 4 端 {len(plan)} 篇，正文 {docs_ok} 篇；图片 {downloaded_imgs}/{total_imgs}'
    if gaps:
        note += '；缺：' + '；'.join(gaps[:30])
    if stopped_msg:
        note += f'；{stopped_msg}'
    if cap_hit:
        note += f'；达到 20GB 上限，余量约 {(max_bytes - bytes_on_disk(out)) / 1024**3:.2f}GB'
    else:
        note += f'；余量约 {(max_bytes - bytes_on_disk(out)) / 1024**3:.2f}GB'
    note = note[:2000]

    if args.no_register or hub is None:
        print(json.dumps({'status': status, 'docs_ok': docs_ok, 'images': f'{downloaded_imgs}/{total_imgs}',
                          'bytes': bytes_on_disk(out)}, ensure_ascii=False, indent=2))
        return 0 if status == 'downloaded' else (stopped_code or 1)

    rec: dict[str, Any] = {'device_id': hub.device_id, 'device_name': hub.device_name,
                           'availability': 'windows_local', 'source_url': SOURCE_URL, 'finished_at': now(),
                           'status': status, 'path': out.as_posix(), 'size_bytes': bytes_on_disk(out),
                           'manifest_path': _manifest_path(out).as_posix(),
                           'manifest_sha256': hashlib.sha256(_manifest_path(out).read_bytes()).hexdigest()}
    if status != 'downloaded' or note:
        rec['scope'] = {'items': len(manifest['files']), 'note': note}
    if status == 'failed':
        rec['error'] = (stopped_msg or '没有取到任何文件')[:500]

    try:
        res = register_and_verify(hub, MATERIAL_ID, rec)
    except Exception as exc:  # noqa: BLE001
        res = {'registered': False, 'register_error': f'{type(exc).__name__}: {exc}'}
    print(json.dumps({'status': status, 'registered': res.get('registered'),
                      'register_error': res.get('register_error'), 'docs_ok': docs_ok,
                      'images': f'{downloaded_imgs}/{total_imgs}', 'bytes': bytes_on_disk(out)},
                     ensure_ascii=False, indent=2))
    if res.get('registered'):
        return 0
    return stopped_code or 1


if __name__ == '__main__':
    raise SystemExit(main())
