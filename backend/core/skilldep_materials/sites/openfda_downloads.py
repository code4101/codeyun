"""openFDA 整包下载（sd-c260ff46095e）续采爬虫。

首轮只取了入口页。数据清单是公开 JSON ``https://api.fda.gov/download.json``（入口页的数据来源），
每个分包一个 zip（``download.open.fda.gov``）。本爬虫读清单，按端点总体积从小到大串行下载，落盘
``files/<endpoint>/<文件名>``，已取且大小匹配 manifest 的跳过；请求间隔沿用 listing_crawl 默认 10–20 秒。
403/412/429/限流文案立即 ``site_guard.trip`` 熔断并停（退出码 2）；验证码页停且不熔断（退出码 3）；
单素材 20GB（``--max-bytes``）达到即停（退出码 4），余量写入 ``scope.note``。

``uv run python -m backend.core.skilldep_materials.sites.openfda_downloads [--max-items N]``，重跑即续；
``--max-items`` 试跑不登记。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests

from ..acquire import register_and_verify
from ..page_set import CAPTCHA_TEXTS
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-c260ff46095e'
ROOT = Path('F:/data/m2610skilldep/医疗/其他医疗领域/openFDA 药品与器械接口_sd-c260ff46095e/originals/sd-c260ff46095e')
SOURCE_URL = 'https://open.fda.gov/data/downloads/'
INDEX_URL = 'https://api.fda.gov/download.json'
INDEX_REL = 'files/download.json'
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0 Safari/537.36'
RETRY_WAITS = (60, 120)

log = logging.getLogger('openfda_downloads')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def plan(index: dict[str, Any]) -> list[dict[str, Any]]:
    """download.json → 待取分包清单；端点按总体积升序，端点内按清单顺序。"""
    groups = []
    for cat, eps in index['results'].items():
        for ep, v in eps.items():
            parts = [{'url': p['file'], 'size_mb': float(p.get('size_mb') or 0), 'endpoint': f'{cat}/{ep}'}
                     for p in v.get('partitions', []) if p.get('file')]
            groups.append((sum(p['size_mb'] for p in parts), parts))
    groups.sort(key=lambda g: g[0])
    return [p for _, parts in groups for p in parts]


def rel_of(item: dict[str, Any]) -> str:
    return f"files/{item['endpoint']}/{urlsplit(item['url']).path.rsplit('/', 1)[-1]}"


class Crawler:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES, progress: bool = True):
        self.reg, self.root, self.max_bytes, self.progress = registry, Path(root), max_bytes, progress
        self.mpath = self.root / 'manifest.json'
        self.m: dict[str, Any] = json.loads(self.mpath.read_text('utf-8'))
        self.m.setdefault('errors', {})
        self.http = requests.Session()
        self.http.headers['User-Agent'] = UA
        self.last = 0.0
        self.n = 0
        self.stored = 0
        self.items: list[dict[str, Any]] = []
        assert_open(registry, SOURCE_URL)

    def bytes(self) -> int:
        return sum(e['size_bytes'] for e in self.m['files'].values())

    def save(self) -> None:
        self.m.update(file_count=len(self.m['files']), payload_bytes=self.bytes(), updated_at=now())
        tmp = self.mpath.with_name('manifest.json.tmp')
        tmp.write_text(json.dumps(self.m, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.mpath)

    def have(self, url: str) -> bool:
        e = self.m['files'].get(url)
        p = self.root / e['path'] if e else None
        return bool(p and p.is_file() and p.stat().st_size == e['size_bytes'])

    def request(self, url: str) -> requests.Response | None:
        """串行限速 GET（流式）；5xx/网络错误按 RETRY_WAITS 重试，限流即熔断。"""
        self.n += 1
        if self.n % 40 == 1:
            try:
                assert_open(self.reg, url)
            except SiteBlocked as exc:
                raise Stop(str(exc)) from exc
        for wait in (*RETRY_WAITS, None):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            try:
                resp = self.http.get(url, timeout=120, stream=True, headers={'Referer': SOURCE_URL})
            except requests.RequestException as exc:
                self.last = time.time()
                if wait is None:
                    self.m['errors'][url] = f'{type(exc).__name__}: {exc}'[:200]
                    return None
                time.sleep(wait)
                continue
            self.last = time.time()
            if resp.status_code >= 500 and wait is not None:
                resp.close()
                time.sleep(wait)
                continue
            break
        if resp.status_code >= 400:
            head = resp.content[:4096]
            if reason := throttle_reason(resp.status_code, head):
                raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}')
            self.m['errors'][url] = f'HTTP {resp.status_code}'
            resp.close()
            return None
        return resp

    def fetch(self, url: str, rel: str) -> bool:
        resp = self.request(url)
        if resp is None:
            self.save()
            return False
        ctype = resp.headers.get('Content-Type', '')
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        part = p.with_name(p.name + '.part')
        h, size = hashlib.sha256(), 0
        try:
            with part.open('wb') as f:
                for chunk in resp.iter_content(1 << 20):
                    f.write(chunk)
                    h.update(chunk)
                    size += len(chunk)
        except requests.RequestException as exc:
            self.m['errors'][url] = f'{type(exc).__name__}: {exc}'[:200]
            part.unlink(missing_ok=True)
            self.save()
            return False
        finally:
            resp.close()
        if 'html' in ctype.lower() and size < 20000:
            low = part.read_bytes().decode('utf-8', 'ignore').lower()
            part.unlink(missing_ok=True)
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                raise Stop(f'验证码页，停止且不绕过：{url}', 3)
            self.m['errors'][url] = '返回 HTML 页面（软 404）'
            self.save()
            return False
        os.replace(part, p)
        self.m['files'][url] = {'path': rel, 'source_url': url, 'final_url': resp.url, 'size_bytes': size,
                                'sha256': h.hexdigest(), 'content_type': ctype, 'fetched_at': now()}
        self.m['errors'].pop(url, None)
        self.save()
        self.stored += 1
        if self.progress and self.stored % 10 == 0:
            report_downloading(self.reg, MATERIAL_ID, self.root, self.bytes(), source_url=SOURCE_URL)
        return True

    def discover(self) -> None:
        if not self.have(INDEX_URL):
            self.fetch(INDEX_URL, INDEX_REL)
        if not self.have(INDEX_URL):
            raise Stop(f'无法取得分包清单 {INDEX_URL}', 1)
        index = json.loads((self.root / self.m['files'][INDEX_URL]['path']).read_text('utf-8'))
        self.items = plan(index)

    def pending(self) -> list[dict[str, Any]]:
        return [i for i in self.items if not self.have(i['url'])]

    def run(self, max_items: int | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {}
        budget = max_items if max_items is not None else 10 ** 9
        try:
            self.discover()
            for it in self.pending():
                if self.bytes() >= self.max_bytes:
                    raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                if budget <= 0:
                    out['stopped'] = f'达到 --max-items {max_items}'
                    break
                budget -= 1
                self.fetch(it['url'], rel_of(it))
            else:
                out['finished'] = not self.pending()
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        finally:
            self.save()
            out['targets'], out['pending'] = len(self.items), len(self.pending())
            out['errors'] = len(self.m['errors'])
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        left = self.pending()
        got = len(self.items) - len(left)
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'downloaded' if not left else 'partial', 'path': self.root.as_posix(),
            'size_bytes': self.bytes(), 'manifest_path': self.mpath.as_posix(),
            'manifest_sha256': hashlib.sha256(self.mpath.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now()}
        if left:
            mb = sum(i['size_mb'] for i in left)
            why = '（单素材 20GB 上限已达）' if out.get('exit') == 4 else ''
            eps = sorted({i['endpoint'] for i in left})
            rec['scope'] = {'items': got, 'note': f'download.json 共 {len(self.items)} 个分包，已取 {got} 个，余 {len(left)} 个'
                                                  f'约 {mb / 1024:.1f}GB{why}；未取端点：{", ".join(eps)}。重跑 openfda_downloads 续采。'}
        elif self.m['errors']:
            rec['scope'] = {'items': got, 'note': f'分包 {len(self.items)} 个全部取完；另有 {len(self.m["errors"])} 个失败记入 manifest.errors。'}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.openfda_downloads',
                                     description='openFDA 整包下载续采（可续跑，熔断即停）')
    parser.add_argument('--max-items', type=int, help='本轮最多请求数（试跑用；试跑不登记）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--no-progress', action='store_true', help='不上报 downloading 进度')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    from ..codehub import CodeHubSkillDep
    crawler = Crawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes, progress=not args.no_progress)
    out = crawler.run(args.max_items)
    if out.get('exit') in (1, 2, 3):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    if args.max_items is None:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') or 'max-items' in str(out.get('stopped')) else out.get('exit', 1)


if __name__ == '__main__':
    raise SystemExit(main())
