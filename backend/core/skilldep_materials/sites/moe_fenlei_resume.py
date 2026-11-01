"""Resume MOE's topic tree, including TRS pagination and missing article attachments.

The fixed-URL first-round listing config cannot express the category graph or
createPageHTML pagination. Keep its payload manifest, but use a separate durable
work queue. No browser, authentication, or challenge bypass is used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..codehub import CodeHubSkillDep
from ..download import USER_AGENT, sha256_file
from ..listing_crawl import check_blocked, load_config
from ..progress import ProgressReporter
from ..site_guard import assert_open, trip

MID = 'sd-8e99257a2719'
ROOT = 'http://www.moe.gov.cn/jyb_xxgk/xxgk/neirong/fenlei/'
CAP = 20 * 1024 ** 3
ARTICLE = re.compile(r'/t\d{8}_\d+(?:_\d+)?\.s?html?$', re.I)
ATTACHMENT = re.compile(r'\.(?:pdf|docx?|xlsx?|pptx?|wps|et|zip|rar|7z|ofd|csv|txt)$', re.I)
CONTENT = '#downloadContent, .TRS_Editor, #moe-detail-page-con, .moe-detail-box'


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    with tmp.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def canonical(url):
    """HTTP/HTTPS aliases on the same publisher must reuse first-round entries."""
    p = urlsplit(urldefrag(url)[0])
    path = re.sub(r'/index\.html?$', '/', p.path, flags=re.I)
    return urlunsplit(('http', p.netloc.lower(), path, p.query, ''))


def allowed(url):
    p = urlsplit(url)
    return p.scheme in ('http', 'https') and bool(p.hostname) and (
        p.hostname == 'moe.gov.cn' or p.hostname.endswith('.moe.gov.cn'))


def pagination(soup, base, article=False):
    """Expand only publisher-declared TRS pages; never probe guessed page numbers."""
    script = '\n'.join(s.get_text() for s in soup.find_all('script'))
    pattern = r'create' + ('Cont' if article else '') + r'PageHTML\s*\(\s*(\w+)\s*,\s*\w+\s*,\s*[\"\x27]([^\"\x27]+)[\"\x27]\s*,\s*[\"\x27](\w+)[\"\x27]'
    pages = []
    declared = False
    for count, stem, ext in re.findall(pattern, script, re.I):
        if not count.isdigit():
            match = re.search(r'\b' + re.escape(count) + r'\s*=\s*(\d+)', script)
            if not match:
                continue
            count = match[1]
        declared = True
        pages.extend(urljoin(base, f'{stem}{"_" + str(i) if i else ""}.{ext}')
                     for i in range(int(count)))
    return pages, declared


class Stop(RuntimeError):
    pass


class Budget(Stop):
    pass


class Crawler:
    def __init__(self, cfg, *, registry=None, guard_registry=None, session=None, sleep=time.sleep):
        self.cfg, self.registry, self.sleep = cfg, registry, sleep
        self.guard_registry = guard_registry or registry
        self.out = Path(cfg['out_dir'])
        self.trial = os.environ.get('SKILLDEP_RESUME_TRIAL') is not None
        self.limit = int(os.environ['SKILLDEP_RESUME_TRIAL']) if self.trial else None
        self.requests = 0
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': USER_AGENT})
        self.manifest_path = self.out / 'manifest.json'
        self.state_path = self.out / 'moe-resume-state.json'
        self.manifest = self.read(self.manifest_path, {'material_id': MID, 'files': {}})
        self.state = self.read(self.state_path, {})
        self.entries = self.manifest['files']
        # Validate the existing payload once, including both halves of each article.
        self.verified = set()
        for key, entry in self.entries.items():
            target = self.out / entry['path']
            text = self.out / entry.get('text_path', entry['path'])
            if (target.is_file() and target.stat().st_size == entry['size_bytes']
                    and sha256_file(target) == entry['sha256'] and text.is_file()
                    and (not entry.get('text_path') or text.stat().st_size == entry.get('text_bytes'))):
                self.verified.add(canonical(entry.get('source_url', key)))
        self.by_url = {canonical(e.get('source_url', k)): e for k, e in self.entries.items()}
        self.reporter = ProgressReporter(registry, MID, self.out, source_url=ROOT,
                                        baseline_bytes=0, announce=True) if registry else None

    @staticmethod
    def read(path, default):
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default

    def used(self):
        return sum(e['size_bytes'] + e.get('text_bytes', 0) for e in self.entries.values())

    def save(self):
        self.manifest.update(payload_bytes=self.used(), file_count=len(self.entries), updated_at=now())
        write_json(self.manifest_path, self.manifest)
        write_json(self.state_path, self.state)

    def enqueue(self, url, kind, front=False, parent=None):
        if not allowed(url):
            return
        url = canonical(url)
        token = f'{kind}:{url}'
        if token in self.state['seen']:
            return
        self.state['seen'].append(token)
        job = {'url': url, 'kind': kind, 'parent': parent}
        self.state['pending'].insert(0, job) if front else self.state['pending'].append(job)

    def fetch(self, url):
        """Every HTTP hop consumes the trial budget, redirects included."""
        for _ in range(6):
            if self.limit is not None and self.requests >= self.limit:
                raise Budget('trial_request_limit')
            if self.guard_registry:
                assert_open(self.guard_registry, url)
            if self.requests:
                self.sleep(random.uniform(*self.cfg['interval_seconds']))
            self.requests += 1
            with self.session.get(url, timeout=60, stream=True, allow_redirects=False) as response:
                head = bytearray()
                remaining = CAP - self.used()
                for chunk in response.iter_content(65536):
                    head.extend(chunk)
                    # Inspect the first chunk before reading a potentially large block page.
                    if reason := check_blocked(response.status_code, bytes(head[:65536])):
                        self.state['site_block'] = trip(self.guard_registry, url, reason) if self.guard_registry else {
                            'tripped': False, 'reason': 'trial: no CodeHub writes'}
                        raise Stop(f'{reason}: {url}')
                    if len(head) > remaining:
                        raise Budget('max_bytes')
                if reason := check_blocked(response.status_code, bytes(head)):
                    self.state['site_block'] = trip(self.guard_registry, url, reason) if self.guard_registry else {
                        'tripped': False, 'reason': 'trial: no CodeHub writes'}
                    raise Stop(f'{reason}: {url}')
                if 300 <= response.status_code < 400:
                    target = urljoin(url, response.headers.get('Location', ''))
                    if not allowed(target) or target == url:
                        raise Stop(f'需要登录或站外跳转，停止：{target}')
                    url = target
                    continue
                response.raise_for_status()
                if not head.strip():
                    raise Stop(f'空响应：{url}')
                return bytes(head)
        raise Stop('重定向超过 6 次')

    def store(self, job, body, txt=None, title=None):
        url, kind = job['url'], job['kind']
        suffix = Path(urlsplit(url).path).suffix or '.html'
        rel = f'files/moe-resume/{kind}/{hashlib.sha256(url.encode()).hexdigest()[:24]}{suffix}'
        if self.used() + len(body) + len(txt or b'') > CAP:
            raise Budget('max_bytes')
        path = self.out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        entry = {'path': rel, 'source_url': url, 'size_bytes': len(body),
                 'sha256': hashlib.sha256(body).hexdigest(), 'kind': kind, 'fetched_at': now()}
        if txt is not None:
            path.with_suffix('.txt').write_bytes(txt)
            entry.update(text_path=str(Path(rel).with_suffix('.txt')).replace('\\', '/'),
                         text_bytes=len(txt), title=title)
        if job.get('parent'):
            entry['attachment_of'] = job['parent']
        self.entries[url] = entry
        self.by_url[url] = entry
        self.verified.add(url)

    def process(self, job):
        url, kind = job['url'], job['kind']
        cached = url in self.verified
        if cached and kind == 'attachment':
            return
        body = (self.out / self.by_url[url]['path']).read_bytes() if cached else self.fetch(url)
        if kind == 'attachment':
            if b'<html' in body[:2048].lower() or b'<!doctype html' in body[:2048].lower():
                raise Stop(f'附件返回 HTML（登录/错误页），拒绝保存：{url}')
            self.store(job, body)
            return
        soup = BeautifulSoup(body, 'html.parser')
        title = soup.title.get_text(' ', strip=True) if soup.title else ''
        # Do not confuse the public site's global login navigation with a gated document.
        if re.search(r'验证码|人机验证|安全验证|captcha|请先登录|登录后|付费|购买后|access denied|^403|^404|error', title, re.I):
            raise Stop(f'登录/付费/验证码或错误页：{title}: {url}')
        pages, declared = pagination(soup, url, kind == 'article')
        if kind == 'article':
            content = soup.select_one(CONTENT)
            if content is None or not content.get_text(strip=True):
                raise Stop(f'未找到政策正文，拒绝保存：{url}')
            for tag in content.select('script, style, noscript'):
                tag.decompose()
            txt = f'标题：{title}\n原文：{url}\n\n{content.get_text(chr(10), strip=True)}\n'.encode()
            if not cached:
                self.store(job, body, txt, title)
            for link in content.select('a[href]'):
                target = urljoin(url, link['href'])
                if ATTACHMENT.search(urlsplit(target).path):
                    self.enqueue(target, 'attachment', front=True, parent=url)
            for page in pages:
                self.enqueue(page, 'article', front=True)
            return
        listing = soup.select_one('#list')
        category_links = []
        for a in soup.select('a[href]'):
            target = canonical(urljoin(url, a['href']))
            if allowed(target) and urlsplit(target).path.startswith(urlsplit(ROOT).path):
                path = urlsplit(target).path
                if path.endswith('/') or re.search(r'/index(?:_\d+)?\.s?html?$', path):
                    category_links.append(target)
        articles = [urljoin(url, a['href']) for a in soup.select('#list dd a[href], #list li a[href]')
                    if ARTICLE.search(urlsplit(urljoin(url, a['href'])).path)]
        if not listing and not category_links:
            raise Stop(f'分类/列表结构未识别，拒绝保存：{url}')
        if not cached:
            self.store(job, body)
        for target in [*category_links, *pages]:
            self.enqueue(target, 'listing')
        # Unknown pagination must never be silently labelled complete.
        if articles and not declared and not any(re.search(r'index_\d+', p) for p in category_links):
            if url not in self.state['uncertain']:
                self.state['uncertain'].append(url)
        for target in reversed(articles):
            self.enqueue(target, 'article', front=True)

    def run(self):
        if not self.state.get('pending'):
            self.state = {'pending': [], 'seen': [], 'uncertain': []}
            # Start with a known content-bearing list so a 3-request trial yields articles.
            for section in self.cfg['sections']:
                self.enqueue(section['list_url'], 'listing')
            self.enqueue(ROOT, 'listing')
            # Parse cached articles again locally to recover previously missed attachments.
            if not self.trial:
                for url, entry in self.by_url.items():
                    if entry.get('text_path'):
                        self.enqueue(url, 'article')
        self.state.update(status='running', started_at=now(), error=None, stopped_reason=None)
        try:
            if self.guard_registry:
                assert_open(self.guard_registry, ROOT)
            while self.state['pending']:
                if self.reporter:
                    self.reporter.update(self.used())
                job = self.state['pending'][0]
                self.process(job)
                # process() may prepend children; remove exactly the completed job.
                self.state['pending'].remove(job)
                self.save()
            self.state['status'] = 'done'
        except Budget as exc:
            self.state.update(status='partial', stopped_reason=str(exc))
        except Exception as exc:
            self.state.update(status='partial', error=f'{type(exc).__name__}: {exc}'[:600])
        finally:
            self.state.update(finished_at=now(), requests_this_run=self.requests)
            self.save()
            if self.reporter:
                self.reporter.close()
        if self.registry:
            complete = self.state['status'] == 'done' and not self.state['uncertain']
            note = (f'按主题分类树及站点声明的全部分页；含首轮已验文件；待处理 {len(self.state["pending"])} 项；'
                    f'分页未确认 {len(self.state["uncertain"])} 栏（详见 moe-resume-state.json）。')
            if self.state.get('stopped_reason') == 'max_bytes':
                note += '达到单素材 20GB 上限；余量为待处理队列及其尚未展开的分类/分页，来源未提供总字节。'
            note += self.state.get('error') or self.state.get('stopped_reason') or ''
            record = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
                      'status': 'downloaded' if complete else 'partial', 'availability': 'windows_local',
                      'source_url': ROOT, 'path': self.out.as_posix(), 'size_bytes': self.used(),
                      'manifest_path': self.manifest_path.as_posix(),
                      'manifest_sha256': sha256_file(self.manifest_path), 'finished_at': now(),
                      'scope': {'items': sum(bool(e.get('text_path')) for e in self.entries.values()),
                                'note': note[:2000]}}
            self.state['registration'] = register_and_verify(self.registry, MID, record)
            write_json(self.state_path, self.state)
        print(json.dumps({**{key: self.state.get(key) for key in (
            'status', 'error', 'stopped_reason', 'requests_this_run', 'registration')},
            'pending_count': len(self.state['pending']), 'payload_bytes': self.used()},
            ensure_ascii=False), flush=True)
        registered = not self.registry or self.state.get('registration', {}).get('registered')
        return 0 if registered and not self.state.get('error') and self.state.get('stopped_reason') != 'max_bytes' else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='sd-8e99257a2719-moe-fenlei')
    args = parser.parse_args(argv)
    trial = os.environ.get('SKILLDEP_RESUME_TRIAL') is not None
    if trial and (not os.environ.get('SKILLDEP_RESUME_TRIAL_DIR') or int(os.environ['SKILLDEP_RESUME_TRIAL']) < 0):
        parser.error('试跑需要非负请求上限及 SKILLDEP_RESUME_TRIAL_DIR')
    cfg = load_config(args.config)
    if trial:
        destination = Path(os.environ['SKILLDEP_RESUME_TRIAL_DIR']).resolve()
        if destination == Path(cfg['out_dir']).resolve() or destination.is_relative_to(Path(cfg['out_dir']).resolve()):
            parser.error('试跑目录必须独立于正式素材目录')
        cfg['out_dir'] = str(destination)
    hub = CodeHubSkillDep()
    return Crawler(cfg, registry=None if trial else hub, guard_registry=hub).run()


if __name__ == '__main__':
    raise SystemExit(main())
