"""百度营销学堂文章库续采（sd-d6c78ebb951c）。

首轮仅保存入口 ``details?id=6293``（约 54,949 字节），该入口不代表列表全量。
文章详情是静态 HTML，按 ``details?id=N`` 遍历；样本说明抽查 3000、6000、6293、6400
有效而 6600 为空。只逐页取内容，不采入口页或附件；请求串行，间隔沿用首轮 10–20 秒。
遇限流熔断停止，遇登录/付费/验证码停止且非零退出。输出以逐条 JSON 记录正文和元数据，
校验后可重跑跳过已落盘记录；试跑环境变量下使用临时目录、不登记 CodeHub。
"""
from __future__ import annotations

import argparse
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

MATERIAL_ID = 'sd-d6c78ebb951c'
SOURCE_URL = 'https://yingxiao.baidu.com/new/home/product/details?id=6293'
DETAIL_URL = 'https://yingxiao.baidu.com/new/home/product/details?id={id}'
# The canonical first-round output directory is the SkillDep staging material directory.
ROOT = Path('F:/data/m2610skilldep/市场营销/媒介策划与投放/百度营销学堂 搜索推广产品与操作文章库_sd-d6c78ebb951c/originals/sd-d6c78ebb951c')
GAP = (10.0, 20.0)
MAX_BYTES = 20 * 1024 ** 3
FIRST_ID, LAST_ID = 1, 6599
KNOWN_VALID_START = 6000
ALREADY_FETCHED_IDS = {6293}
CAPTCHA = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
LOGIN = ('请登录', '登录后查看', '立即登录', '会员登录', '付费阅读', '购买后查看', '订阅后查看')
RATE = ('访问过于频繁', '请求过于频繁', '操作过于频繁', '限制访问', '请求频率过高')


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Crawler:
    def __init__(self, registry, root: Path, trial: int | None = None):
        self.registry, self.root, self.trial = registry, Path(root), trial
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.root / 'resume-manifest.json'
        self.manifest = (json.loads(self.manifest_path.read_text('utf-8')) if self.manifest_path.is_file()
                         else {'material_id': MATERIAL_ID, 'files': {}, 'missing_ids': []})
        self.manifest.setdefault('missing_ids', [])
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) CodeYun-SkillDep',
                                     'Referer': SOURCE_URL})
        self.requests = 0
        self.last_request = 0.0
        self.fetched_now: set[int] = set()
        if registry:
            assert_open(registry, SOURCE_URL)

    def bytes_used(self) -> int:
        base = self.root / 'files' / 'entry.html'
        base_bytes = base.stat().st_size if base.is_file() else 0
        return base_bytes + sum(int(entry['size_bytes']) for entry in self.manifest['files'].values())

    def save_manifest(self) -> None:
        self.manifest.update(file_count=len(self.manifest['files']), payload_bytes=self.bytes_used(), updated_at=now())
        tmp = self.manifest_path.with_name(self.manifest_path.name + '.tmp')
        tmp.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, self.manifest_path)

    def valid_saved(self, article_id: int) -> bool:
        entry = self.manifest['files'].get(str(article_id))
        path = self.root / entry['path'] if entry else None
        if not path or not path.is_file() or path.stat().st_size != entry.get('size_bytes'):
            return False
        if sha(path) != entry.get('sha256'):
            return False
        try:
            data = json.loads(path.read_text('utf-8'))
        except (ValueError, OSError):
            return False
        return data.get('article_id') == article_id and bool(data.get('text'))

    def fetch(self, article_id: int) -> None:
        url = DETAIL_URL.format(id=article_id)
        wait = self.last_request + random.uniform(*GAP) - time.monotonic()
        if self.last_request and wait > 0:
            time.sleep(wait)
        self.requests += 1
        response = self.session.get(url, timeout=60)
        self.last_request = time.monotonic()
        body = response.content
        if reason := throttle_reason(response.status_code, body[:65536], expect_body=False):
            breaker = trip(self.registry, url, reason) if self.registry else {'trial': True}
            raise Stop(f'限流熔断 {reason}: {breaker}', 2)
        if response.status_code in (401, 402, 407):
            raise Stop(f'{url} 需要登录/付费（HTTP {response.status_code}），停止且不绕过', 3)
        if response.status_code == 404:
            if article_id not in self.manifest['missing_ids']:
                self.manifest['missing_ids'].append(article_id)
                self.save_manifest()
            return
        if not response.ok:
            raise Stop(f'{url} 请求失败 HTTP {response.status_code}', 1)
        html = body.decode(response.encoding or 'utf-8', errors='replace')
        low = html.lower()
        if any(term.lower() in low for term in CAPTCHA):
            raise Stop(f'{url} 出现验证码，停止且不绕过', 3)
        soup = BeautifulSoup(html, 'html.parser')
        title = soup.title.get_text(' ', strip=True) if soup.title else ''
        for selector in ('article', '.article-content', '.content', '.detail-content', '#content', '.main'):
            if (element := soup.select_one(selector)) and element.get_text(strip=True):
                content = element
                break
        else:
            content = soup.body or soup
        text = content.get_text('\n', strip=True)
        if any(term in text for term in LOGIN) or any(term.lower() in title.lower() for term in LOGIN):
            raise Stop(f'{url} 需要登录/付费，停止且不绕过', 3)
        if soup.select_one('.error') and not title:
            if '登录' in text or '付费' in text:
                raise Stop(f'{url} 需要登录/付费，停止且不绕过', 3)
            if article_id not in self.manifest['missing_ids']:
                self.manifest['missing_ids'].append(article_id)
                self.save_manifest()
            return
        if any(term in text for term in RATE):
            breaker = trip(self.registry, url, '正文含限流文案') if self.registry else {'trial': True}
            raise Stop(f'正文限流熔断: {breaker}', 2)
        # Exclude common portal/login/error shells and empty pages from accepted payloads.
        if len(text) < 100 or not title or ('百度营销学堂' not in html and '百度营销' not in html):
            if not text and (response.status_code == 200):
                return
            raise Stop(f'{url} 返回非目标文章页面（标题={title!r}，正文={len(text)} 字符）', 1)
        published = ''
        for selector in ('time', '.publish-time', '.time', '[class*=date]'):
            el = soup.select_one(selector)
            if el:
                published = el.get('datetime') or el.get_text(' ', strip=True)
                if published:
                    break
        payload = {'article_id': article_id, 'title': title, 'published': published, 'url': url,
                   'text': text, 'html': html}
        encoded = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        if self.bytes_used() + len(encoded) > MAX_BYTES:
            raise Stop('达到单素材 20GB 上限', 4)
        dest = self.root / 'articles' / f'{article_id}.json'
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + '.part')
        tmp.write_bytes(encoded)
        os.replace(tmp, dest)
        self.manifest['files'][str(article_id)] = {'path': dest.relative_to(self.root).as_posix(), 'source_url': url,
            'size_bytes': len(encoded), 'sha256': hashlib.sha256(encoded).hexdigest(), 'fetched_at': now(),
            'title': title, 'published': published}
        self.fetched_now.add(article_id)
        self.save_manifest()

    def run(self) -> dict:
        out: dict = {'requests': 0}
        try:
            # Start with the known-valid sample range so a bounded trial yields real content;
            # then cover the remaining lower IDs during a full run.
            ordered_ids = (*range(KNOWN_VALID_START, LAST_ID + 1), *range(FIRST_ID, KNOWN_VALID_START))
            for article_id in ordered_ids:
                if article_id in ALREADY_FETCHED_IDS:
                    continue
                if article_id in self.manifest['missing_ids']:
                    continue
                if self.valid_saved(article_id):
                    continue
                if self.trial is not None and self.requests >= self.trial:
                    out['stopped'] = f'达到试跑请求上限 {self.trial}'
                    break
                self.fetch(article_id)
            else:
                out['finished'] = True
        except SiteBlocked as exc:
            out.update(stopped=str(exc), exit=2)
        except Stop as exc:
            out.update(stopped=str(exc), exit=exc.code)
        except requests.RequestException as exc:
            out.update(stopped=f'{type(exc).__name__}: {exc}', exit=1)
        finally:
            self.save_manifest()
            out['requests'] = self.requests
            out['bytes'] = self.bytes_used()
            out['items'] = len(self.manifest['files'])
            checked = len(self.manifest['files']) + len(self.manifest['missing_ids']) + len(ALREADY_FETCHED_IDS)
            out['pending'] = max(0, LAST_ID - FIRST_ID + 1 - checked)
        return out

    def register(self, out: dict) -> dict:
        note = ('按 details?id=N 串行续采文章正文及原始 HTML，优先处理已抽查有效的 6000–6599，再补其余编号；'
                '已跳过首轮入口 id=6293，id=6600 已知为空。')
        if out.get('pending'):
            remaining = max(0, MAX_BYTES - self.bytes_used())
            note += f'仍有约 {out["pending"]} 个编号未核验或未取，单素材 20GB 上限余量 {remaining} 字节；重跑续采。'
        if out.get('stopped'):
            note += f' 本轮停止：{out["stopped"]}。'
        rec = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
               'status': 'downloaded' if out.get('finished') and not out.get('pending') else 'partial', 'availability': 'windows_local',
               'path': self.root.as_posix(), 'size_bytes': self.bytes_used(),
               'manifest_path': self.manifest_path.as_posix(), 'manifest_sha256': sha(self.manifest_path),
               'source_url': SOURCE_URL, 'finished_at': now(),
               'scope': {'items': len(self.manifest['files']) + 1, 'note': note[:2000]}}
        return register_and_verify(self.registry, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='百度营销学堂 articles resumable crawl')
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args(argv)
    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = int(trial_n) if trial_n and trial_dir else None
    if trial is not None and trial <= 0:
        print(json.dumps({'error': '试跑请求上限必须为正数'}, ensure_ascii=False))
        return 1
    registry = None
    root = Path(trial_dir) if trial is not None else args.root
    try:
        if trial is None:
            from ..codehub import CodeHubSkillDep
            registry = CodeHubSkillDep()
        crawler = Crawler(registry, root, trial)
        out = crawler.run()
        if registry:
            out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
            if not out['register'].get('registered'):
                out.setdefault('exit', 1)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return int(out.get('exit', 0))
    except SiteBlocked as exc:
        print(json.dumps({'error': str(exc), 'exit': 2}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
