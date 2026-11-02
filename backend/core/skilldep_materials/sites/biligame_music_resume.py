"""Resume the eight music wikis' namespace-0, nonredirect HTML + text scope.

The first listing configuration remains the source of site names, output paths and
request intervals. Its 300-item sample cap is deliberately not inherited. A separate
checkpoint keeps each API page's pending items and continuation, including failed
details, so neither a trial budget nor interruption can advance past unsaved pages.
The three obsolete wiki paths are reported as gaps, never followed into /wiki/.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..codehub import CodeHubSkillDep
from ..download import USER_AGENT, sha256_file
from ..progress import ProgressReporter, bytes_on_disk
from ..site_guard import assert_open, throttle_reason, trip

MID = 'sd-62ba34778595'
SOURCE = 'https://wiki.biligame.com/wiki/'
CONFIG = Path(__file__).parents[1] / 'configs' / f'{MID}-biligame-music.json'
CAP = 20 * 1024 ** 3
THROTTLE = ('too many requests', 'rate limit exceeded', 'ratelimited', '访问过于频繁', '请求过于频繁')
ACCESS = ('请先登录', '登录后继续', 'login required', 'readapidenied', 'permissiondenied',
          '付费后', '购买后阅读', 'payment required')
CHALLENGE = ('人机验证', '滑动验证', '安全验证', '请输入验证码', 'verify you are human')


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def read_json(path: Path, default: dict) -> dict:
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


class TrialEnd(Exception):
    pass


class BudgetEnd(Exception):
    pass


class Unavailable(Exception):
    """One list/detail is unavailable; preserve it as an explicit scope gap."""


class Stop(Exception):
    """Access restriction or throttling: stop the entire material immediately."""


class Resume:
    def __init__(self, cfg: dict, out: Path, *, trial_limit: int | None = None,
                 registry=None, session=None, sleep=time.sleep):
        self.cfg, self.out, self.trial_limit = cfg, Path(out).resolve(), trial_limit
        self.registry, self.session, self.sleep = registry, session or requests.Session(), sleep
        self.session.headers.update({'User-Agent': USER_AGENT})
        self.requests = 0
        self.out.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.out / 'manifest.json'
        self.state_path = self.out / 'music-resume-state.json'
        self.manifest = read_json(self.manifest_path, {'material_id': MID, 'files': {}})
        if self.manifest.get('material_id') != MID:
            raise ValueError('输出目录中的 manifest 不属于目标素材')
        self.state = read_json(self.state_path, {'material_id': MID, 'sections': {}})
        self.disk_bytes = bytes_on_disk(self.out)
        self.reporter = None
        self.new_bytes = 0

    def write(self, rel: str, data: bytes) -> None:
        path = (self.out / rel).resolve()
        if not path.is_relative_to(self.out):
            raise ValueError(f'文件超出输出目录：{rel}')
        # Include the atomic replacement's temporary bytes in the 20GB disk cap.
        if self.disk_bytes + len(data) > CAP:
            raise BudgetEnd('达到单素材 20GB 上限')
        previous = path.stat().st_size if path.is_file() else 0
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + '.tmp')
        part.write_bytes(data)
        os.replace(part, path)
        self.disk_bytes += len(data) - previous

    def write_json(self, rel: str, data: dict) -> None:
        self.write(rel, json.dumps(data, ensure_ascii=False, indent=1).encode('utf-8'))

    def save(self) -> None:
        entries = self.manifest['files'].values()
        self.manifest.update(file_count=len(self.manifest['files']), updated_at=now(),
                             payload_bytes=sum(e['size_bytes'] + e.get('text_bytes', 0) for e in entries))
        self.write_json('manifest.json', self.manifest)
        self.write_json(self.state_path.name, self.state)

    def get(self, url: str) -> tuple[int, dict, bytes]:
        for attempt in range(3):
            if self.trial_limit is not None and self.requests >= self.trial_limit:
                raise TrialEnd
            if self.requests:
                self.sleep(random.uniform(*self.cfg['interval_seconds']))
            self.requests += 1  # Count timeouts and redirects too; never auto-follow.
            try:
                with self.session.get(url, allow_redirects=False, stream=True, timeout=60) as response:
                    chunks, size = [], 0
                    for chunk in response.iter_content(65536):
                        chunks.append(chunk)
                        size += len(chunk)
                        # Check throttling before a potentially large/error response hits the cap.
                        if reason := throttle_reason(response.status_code, chunk, expect_body=False):
                            self.block(url, reason)
                        if size > min(64 * 1024 ** 2, max(0, CAP - self.disk_bytes)):
                            raise BudgetEnd('响应超过剩余预算或单页 64MB 安全上限，保留当前游标')
                    body = b''.join(chunks)
                    status, headers = response.status_code, dict(response.headers)
                low = body.decode('utf-8', errors='replace').lower()
                if reason := throttle_reason(status, body):
                    self.block(url, reason)
                if any(t in low for t in THROTTLE):
                    self.block(url, '响应包含限流文案')
                if status in (401, 402) or any(t in low for t in ACCESS):
                    raise Stop(f'需要登录/付费，停止：{url}')
                soup = BeautifulSoup(body, 'html.parser') if '<' in low[:1000] else None
                if soup and (soup.select_one('input[type="password"], .g-recaptcha, .h-captcha')
                             or any(t in low for t in CHALLENGE)
                             or ('captcha' in low and not soup.select_one('.mw-parser-output'))):
                    raise Stop(f'出现登录页/验证码，停止：{url}')
                if status >= 500:
                    raise Unavailable(f'HTTP {status}')
                if status != 200:
                    raise Unavailable(f'HTTP {status}，Location={headers.get("Location", "")}')
                if not body.strip():
                    raise Unavailable('空响应')
                return status, headers, body
            except (requests.Timeout, requests.ConnectionError,
                    requests.exceptions.ChunkedEncodingError, Unavailable) as exc:
                # A redirect to the portal is a permanent missing wiki, not a retryable API.
                if isinstance(exc, Unavailable) and not str(exc).startswith('HTTP 5'):
                    raise
                if attempt == 2:
                    raise Unavailable(f'重试后仍失败：{exc}') from exc
                if self.trial_limit is not None and self.requests >= self.trial_limit:
                    raise TrialEnd
                self.sleep(random.uniform(60, 180))
        raise AssertionError('unreachable')

    def block(self, url: str, reason: str) -> None:
        # Trial mode does not register acquisitions, but real throttles still trip the
        # shared breaker so other devices stop. No further target requests are issued.
        result = trip(self.registry or CodeHubSkillDep(), url, reason)
        self.state['site_block'] = result
        raise Stop(f'限流已熔断：{reason}：{url}')

    def verified(self, url: str) -> bool:
        entry = self.manifest['files'].get(url)
        if not entry:
            return False
        for field, size_field, hash_field in (('path', 'size_bytes', 'sha256'),
                                              ('text_path', 'text_bytes', 'text_sha256')):
            rel = entry.get(field)
            path = (self.out / rel).resolve() if rel else self.out
            if (not path.is_relative_to(self.out) or not path.is_file()
                    or path.stat().st_size != entry.get(size_field)):
                raise Stop(f'首轮/续采文件校验失败：{rel}')
            if entry.get(hash_field) and sha256_file(path) != entry[hash_field]:
                raise Stop(f'首轮/续采文件 SHA256 校验失败：{rel}')
        return True

    def article(self, sec: dict, item: dict) -> None:
        url = sec['article_url'].replace('{pageid}', str(item['pageid']))
        if self.verified(url):
            return
        _, _, body = self.get(url)
        soup = BeautifulSoup(body.decode('utf-8', errors='replace'), 'html.parser')
        content = soup.select_one('.mw-parser-output')
        if (not content or not content.get_text(strip=True)
                or content.select_one('.noarticletext, .mw-noarticletext, .errorbox')):
            raise Unavailable('没有真实的 .mw-parser-output 正文（空壳/错误页），未保存')
        title = item['title']
        text = f'标题：{title}\n原文：{url}\n\n{content.get_text(chr(10), strip=True)}\n'.encode('utf-8')
        # Leave room for both atomic manifest replacements and checkpoint growth.
        reserve = 2 * len(json.dumps(self.manifest, ensure_ascii=False).encode()) + 1024 ** 2
        if self.disk_bytes + len(body) + len(text) + reserve > CAP:
            raise BudgetEnd('达到单素材 20GB 上限，当前条目及后续游标尚未采集')
        site = sec['source_url'].rstrip('/').rsplit('/', 1)[-1]
        rel = f'files/{sec["name"]}/{site}-{item["pageid"]}.html'
        self.write(rel, body)
        self.write(rel[:-5] + '.txt', text)
        self.manifest['files'][url] = {
            'path': rel, 'source_url': url, 'size_bytes': len(body),
            'sha256': hashlib.sha256(body).hexdigest(), 'text_path': rel[:-5] + '.txt',
            'text_bytes': len(text), 'text_sha256': hashlib.sha256(text).hexdigest(),
            'title': title, 'pageid': item['pageid'], 'section': sec['name'], 'fetched_at': now()}
        self.new_bytes += len(body) + len(text)
        self.save()
        if self.reporter:
            self.reporter.update(self.new_bytes)

    def listing(self, sec: dict, state: dict) -> None:
        params = {'action': 'query', 'list': 'allpages', 'apnamespace': 0,
                  'apfilterredir': 'nonredirects', 'aplimit': 50, 'apdir': 'ascending', 'format': 'json'}
        if state.get('cursor') is not None:
            params['apcontinue'] = state['cursor']
        url = sec['source_url'] + 'api.php?' + urlencode(params)
        _, _, body = self.get(url)
        try:
            data = json.loads(body)
        except (ValueError, UnicodeError) as exc:
            raise Unavailable('列表不是合法 JSON，拒绝错误页') from exc
        if not isinstance(data, dict) or data.get('error') or not isinstance(data.get('query'), dict):
            raise Unavailable(f'列表 API 返回错误：{str(data)[:200]}')
        items = data['query'].get('allpages')
        if not isinstance(items, list) or any(not isinstance(it, dict) or not isinstance(it.get('pageid'), int)
                                             or it.get('ns') != 0 or not isinstance(it.get('title'), str)
                                             for it in items):
            raise Unavailable('列表结构不符合 namespace-0 allpages 契约')
        cursor = (data.get('continue') or {}).get('apcontinue')
        if cursor is not None and (not isinstance(cursor, str) or cursor == state.get('cursor')
                                   or cursor in state.get('seen_cursors', [])):
            raise Unavailable('API continuation 重复/非法，保留游标等待核查')
        site = sec['source_url'].rstrip('/').rsplit('/', 1)[-1]
        # A one-request trial has nonempty target data rather than just a status file.
        self.write_json(f'lists/{site}.json', data)
        state.update(pending=items, next_cursor=cursor, loaded=True)
        state.pop('error', None)
        self.save()

    def section(self, sec: dict) -> None:
        state = self.state['sections'].setdefault(sec['name'], {'failures': {}})
        state.pop('error', None)
        # Failed details are retried once per execution, even for an exhausted list.
        for key, failure in list(state['failures'].items()):
            try:
                self.article(sec, failure['item'])
                del state['failures'][key]
            except Unavailable as exc:
                state['failures'][key].update(reason=str(exc), at=now())
            self.save()
        consecutive = 0
        while not state.get('done'):
            if not state.get('loaded'):
                self.listing(sec, state)
            while state['pending']:
                item = state['pending'][0]
                try:
                    self.article(sec, item)
                    consecutive = 0
                except Unavailable as exc:
                    state['failures'][str(item['pageid'])] = {'item': item, 'reason': str(exc), 'at': now()}
                    consecutive += 1
                state['pending'].pop(0)
                self.save()
                if consecutive >= 3:
                    raise Unavailable('连续三个详情失败，本轮停止该站，保留余下条目')
            if state['next_cursor'] is None:
                state['done'] = True
            else:
                state.setdefault('seen_cursors', []).append(state['next_cursor'])
                state['cursor'] = state['next_cursor']
                state['loaded'] = False
            self.save()

    def run(self) -> dict:
        self.state.update(status='running', started_at=now())
        self.state.pop('reason', None)
        exit_code = 0
        try:
            if self.trial_limit is None:
                assert_open(self.registry, SOURCE)
                self.reporter = ProgressReporter(self.registry, MID, self.out, source_url=SOURCE,
                                                 baseline_bytes=self.disk_bytes, announce=True)
                self.reporter.update(0)
            # Start with a known live wiki so a tiny acceptance trial exercises useful data.
            sections = sorted(self.cfg['sections'], key=lambda s: s['name'] != 'md-Muse Dash')
            for sec in sections:
                try:
                    self.section(sec)
                except Unavailable as exc:
                    self.state['sections'][sec['name']]['error'] = str(exc)
                    self.save()
            self.state['status'] = 'done'
        except TrialEnd:
            self.state.update(status='trial_limit', reason=f'请求上限 {self.trial_limit}，保留待采条目')
        except BudgetEnd as exc:
            self.state.update(status='max_bytes', reason=str(exc))
        except Exception as exc:
            self.state.update(status='stopped', reason=f'{type(exc).__name__}: {exc}')
            exit_code = 2
        finally:
            if self.reporter:
                self.reporter.close()
            self.session.close()
            self.state['finished_at'] = now()
            self.save()
        result = {'requests': self.requests, 'trial': self.trial_limit is not None,
                  'files': len(self.manifest['files']), 'state': self.state, 'exit': exit_code}
        if self.trial_limit is not None:
            # Only parsed allpages lists and validated articles are ever written.
            result['exit'] = exit_code or (0 if self.manifest['files'] or (self.out / 'lists').is_dir() else 1)
            return result
        notes, complete = [], self.state['status'] == 'done'
        for sec in self.cfg['sections']:
            s = self.state['sections'].get(sec['name'], {})
            if not s.get('done') or s.get('failures') or s.get('error'):
                complete = False
                notes.append(f'{sec["name"]}：未取余量（列表未结束={not s.get("done", False)}，'
                             f'待采 {len(s.get("pending", []))}，失败 {len(s.get("failures", {}))}，'
                             f'游标={s.get("cursor")!r}）{s.get("error", "")}')
        note = ('8 个音游 wiki 主命名空间非重定向条目 HTML+txt；沿用首轮目录并跳过已校验文件，'
                '按 continuation 取至结束，不再限前 300 条；不含图片/音频原件及其他命名空间。'
                f'单素材上限 20GB，当前剩余预算 {max(0, CAP - self.disk_bytes)} 字节；'
                '站点未提供全量字节数，未取总量未知。' + '；'.join(notes)
                + ('；' + self.state['reason'] if self.state.get('reason') else ''))[:2000]
        body = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
                'status': 'downloaded' if complete else 'partial', 'availability': 'windows_local',
                'source_url': SOURCE, 'path': self.out.as_posix(),
                'size_bytes': self.manifest['payload_bytes'], 'finished_at': now(),
                'manifest_path': self.manifest_path.as_posix(), 'manifest_sha256': sha256_file(self.manifest_path),
                'scope': {'items': len(self.manifest['files']), 'note': note}}
        registration = register_and_verify(self.registry, MID, body)
        self.write_json('music-resume-registration.json', registration)
        result.update(status=body['status'], scope=body['scope'], **registration)
        if not registration.get('registered'):
            result['exit'] = 1
        return result


def main() -> int:
    try:
        cfg = read_json(CONFIG, {})
        trial, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
        if (trial is None) != (trial_dir is None):
            raise ValueError('试跑必须同时设置 SKILLDEP_RESUME_TRIAL 与 SKILLDEP_RESUME_TRIAL_DIR')
        limit = int(trial) if trial is not None else None
        if limit is not None and limit < 1:
            raise ValueError('试跑请求上限必须为正整数')
        out = Path(trial_dir) if trial_dir else Path(cfg['out_dir'])
        formal = Path(cfg['out_dir']).resolve()
        if trial_dir and (out.resolve().is_relative_to(formal) or formal.is_relative_to(out.resolve())):
            raise ValueError('试跑目录必须与正式目录隔离')
        registry = None if limit is not None else CodeHubSkillDep()
        result = Resume(cfg, out, trial_limit=limit, registry=registry).run()
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return result['exit']
    except Exception as exc:
        print(f'{type(exc).__name__}: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
