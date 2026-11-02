"""Resume README's oversized user-problem JSONL as validated, contiguous byte ranges.

The listing crawler cannot retain a file larger than its remaining allowance. This
adapter preserves complete JSONL records in independently hashed segments instead.
The original listing manifest (including the repository ZIP) remains authoritative.
Run with SKILLDEP_RESUME_TRIAL and SKILLDEP_RESUME_TRIAL_DIR for isolated, bounded
acceptance: only the missing source is sampled, never registered on CodeHub.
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

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..listing_crawl import check_blocked, load_config
from ..progress import ProgressReporter
from ..site_guard import assert_open, trip

CONFIG = 'sd-f4762ca856bb-mooccubex'
URL = 'https://lfs.aminer.cn/misc/moocdata/data/mooccube2/relations/user-problem.json'
CAP = 20 * 1024 ** 3
CHUNK_BYTES = 64 * 1024 ** 2
TRIAL_BYTES = 256 * 1024


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def save_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    with tmp.open('w', encoding='utf-8') as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


class AccessRequired(RuntimeError):
    pass


class Throttled(RuntimeError):
    pass


def validated_prefix(body: bytes, *, eof: bool) -> bytes:
    """Keep complete records only, rejecting HTML, error JSON and wrong datasets."""
    end = len(body) if eof else body.rfind(b'\n') + 1
    data = body[:end]
    if not data.strip():
        raise ValueError('没有完整 JSONL 记录，停止；不把空响应或截断行登记为数据')
    for line in data.splitlines():
        item = json.loads(line)
        if (not isinstance(item, dict) or not {'user_id', 'problem_id', 'log_id'} <= item.keys()
                or not str(item['user_id']).startswith('U_')
                or not str(item['problem_id']).startswith('Pm_')):
            raise ValueError('响应不是 README 定义的 user-problem 记录')
    return data


class Resume:
    def __init__(self, cfg, *, max_bytes=CAP, registry=None, session=None,
                 sleep=time.sleep, rand=random.uniform):
        self.cfg, self.registry = cfg, registry
        trial = os.environ.get('SKILLDEP_RESUME_TRIAL')
        trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
        if (trial is None) != (not bool(trial_dir)):
            raise ValueError('试跑必须同时提供 SKILLDEP_RESUME_TRIAL 与 SKILLDEP_RESUME_TRIAL_DIR')
        self.trial = trial is not None
        if self.trial:
            self.registry = None
        self.limit = int(trial) if self.trial else None
        if self.trial and self.limit < 0:
            raise ValueError('试跑请求数必须非负')
        self.out = Path(trial_dir if self.trial else cfg['out_dir'])
        if self.trial and (self.out.resolve() == Path(cfg['out_dir']).resolve()
                           or self.out.resolve().is_relative_to(Path(cfg['out_dir']).resolve())):
            raise ValueError('试跑目录不能指向正式素材目录')
        self.max_bytes = min(CAP, max_bytes)
        if self.max_bytes <= 0:
            raise ValueError('max_bytes 必须为正整数')
        self.manifest_path = self.out / cfg['manifest_name']
        self.state_path = self.out / 'mooccubex-resume-state.json'
        if self.manifest_path.exists():
            self.manifest = json.loads(self.manifest_path.read_text(encoding='utf-8'))
        elif self.trial:
            self.manifest = {'material_id': cfg['material_id'], 'files': {}}
        else:
            raise ValueError('找不到首轮 listing manifest，拒绝重新下载已有素材')
        self.state = {'status': 'running', 'started_at': now(), 'requests': 0, 'trial': self.trial}
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': USER_AGENT, 'Accept-Encoding': 'identity'})
        self.sleep, self.rand = sleep, rand
        self.gap = tuple(cfg['interval_seconds'])
        if min(self.gap) < 10 or max(self.gap) < 20:
            raise ValueError('同站请求间隔不得短于首轮 10–20 秒')
        self.source_size = None
        self.validator = None
        self.offset = 0

    def checkpoint(self):
        entries = self.manifest['files'].values()
        self.manifest.update(file_count=len(self.manifest['files']),
                             payload_bytes=sum(e['size_bytes'] for e in entries), updated_at=now())
        save_json(self.manifest_path, self.manifest)
        save_json(self.state_path, self.state)

    def used(self):
        return sum(e['size_bytes'] for e in self.manifest['files'].values())

    def prepare(self):
        files = self.manifest['files']
        for entry in files.values():
            path = (self.out / entry['path']).resolve()
            if not path.is_relative_to(self.out.resolve()):
                raise ValueError('manifest 文件路径越出素材目录')
            if not path.is_file() or path.stat().st_size != entry['size_bytes']:
                raise ValueError(f'已登记文件不存在或大小不匹配：{path}')
        if not self.trial:
            missing = [item['url'] for item in self.cfg['list'] if item['url'] != URL and item['url'] not in files]
            if missing:
                raise ValueError(f'首轮清单缺少其他文件，需先核对原目录：{missing}')
        segments = sorted((e for e in files.values() if e.get('kind') == 'user-problem-range'),
                          key=lambda e: e['range_start'])
        for entry in segments:
            if entry['range_start'] != self.offset or entry['range_end'] + 1 != self.offset + entry['size_bytes']:
                raise ValueError('已有分段不连续，拒绝跳过未采区间')
            if sha256_file(self.out / entry['path']) != entry['sha256']:
                raise ValueError('已有续采分段 SHA-256 校验失败')
            if self.source_size is not None and (entry['source_size'] != self.source_size
                                                 or entry['validator'] != self.validator):
                raise ValueError('已有分段源版本不一致')
            self.offset = entry['range_end'] + 1
            self.source_size, self.validator = entry['source_size'], entry['validator']
        if URL in files:
            self.offset = self.source_size = files[URL]['size_bytes']

    def fetch(self, size):
        """One bounded, non-redirecting HTTP request, including failed attempts in trial budget."""
        if self.registry is not None:
            assert_open(self.registry, URL)
        if self.state['requests']:
            self.sleep(self.rand(*self.gap))
        self.state['requests'] += 1
        headers = {'Range': f'bytes={self.offset}-{self.offset + size - 1}'}
        if self.validator:
            headers['If-Range'] = self.validator
        with self.session.get(URL, headers=headers, stream=True, allow_redirects=False, timeout=(30, 120)) as resp:
            if reason := check_blocked(resp.status_code, b''):
                self.state['blocked_reason'] = reason
                if self.registry is not None:
                    self.state['site_block'] = trip(self.registry, URL, reason)
                raise Throttled(reason)
            # Read only a small head before interpreting status, then at most the requested range.
            iterator = resp.iter_content(65536)
            head = next(iterator, b'')
            if reason := check_blocked(resp.status_code, head):
                self.state['blocked_reason'] = reason
                if self.registry is not None:
                    self.state['site_block'] = trip(self.registry, URL, reason)
                raise Throttled(reason)
            low = head.decode('utf-8', errors='ignore').lower()
            if resp.status_code in (301, 302, 303, 307, 308, 401, 402) or low.lstrip().startswith('<'):
                raise AccessRequired('来源跳转、HTML 或登录/付费/验证码页面，停止且不绕过')
            if resp.status_code in (500, 502, 503, 504):
                resp.raise_for_status()
            resp.raise_for_status()
            match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', resp.headers.get('Content-Range', ''))
            if resp.status_code != 206 or not match:
                raise RuntimeError('来源未提供有效 206 Content-Range，不能安全断点续采')
            start, end, total = map(int, match.groups())
            if start != self.offset or end >= self.offset + size or end >= total:
                raise ValueError('Content-Range 与请求区间不一致')
            validator = resp.headers.get('ETag')
            if not validator or validator.startswith('W/'):
                validator = resp.headers.get('Last-Modified')
            if not validator:
                raise ValueError('来源没有稳定版本标记，拒绝混合不同版本的分段')
            if self.source_size is not None and (total != self.source_size or validator != self.validator):
                raise ValueError('源文件大小或版本已变化，停止以免重复/遗漏')
            if resp.headers.get('Content-Encoding', 'identity') != 'identity':
                raise ValueError('来源压缩传输，无法按原始字节续采')
            self.source_size, self.validator = total, validator
            body = bytearray(head)
            for chunk in iterator:
                body.extend(chunk)
                if len(body) > size:
                    raise ValueError('响应超过请求分段上限')
            if len(body) != end - start + 1:
                raise requests.ConnectionError('Range 响应未完整传输')
            return validated_prefix(bytes(body), eof=end + 1 == total)

    def record(self):
        files = self.manifest['files']
        full = sum(item['url'] in files for item in self.cfg['list'])
        if URL not in files and self.source_size is not None and self.offset == self.source_size:
            full += 1
        remaining = self.source_size - self.offset if self.source_size is not None else None
        note = (f'仅续采 README relations/user-problem.json；其他 21 份及 ZIP 沿用首轮 manifest。'
                f'完整文件 {full}/22；user-problem 已保留连续前缀 {self.offset} 字节，'
                f'源大小 {self.source_size if self.source_size is not None else "未知"} 字节，'
                f'未采 {remaining if remaining is not None else "未知（README 标称约 21 GiB）"} 字节。'
                f'单素材上限 {self.max_bytes} 字节（硬上限 20 GiB）；已取 {self.used()} 字节，'
                f'额度余量 {max(0, self.max_bytes - self.used())} 字节。'
                '分段均为逐行校验的原始 JSONL，按 range_start 排序拼接；不把分段算作完整文件。'
                f'停止原因：{self.state.get("reason", self.state["status"])}')
        record = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
                  'status': 'downloaded' if full == 22 and self.state['status'] == 'done' else 'partial',
                  'availability': 'windows_local',
                  'source_url': self.cfg['source_url'], 'path': self.out.as_posix(), 'size_bytes': self.used(),
                  'manifest_path': self.manifest_path.as_posix(), 'manifest_sha256': sha256_file(self.manifest_path),
                  'finished_at': now(), 'scope': {'items': full, 'note': note}}
        if self.source_size is not None:
            record['total_bytes'] = self.used() - self.offset + self.source_size
        return record

    def run(self):
        reporter = None
        code = 0
        try:
            self.prepare()
            if self.registry is not None:
                assert_open(self.registry, URL)
                reporter = ProgressReporter(self.registry, self.cfg['material_id'], self.out,
                                            source_url=self.cfg['source_url'], baseline_bytes=self.used(), announce=True)
                reporter.update(0)
            baseline = self.used()
            while self.source_size is None or self.offset < self.source_size:
                if self.limit is not None and self.state['requests'] >= self.limit:
                    self.state['reason'] = 'trial_request_limit'
                    break
                available = self.max_bytes - self.used()
                if available <= 0:
                    self.state['reason'] = 'max_bytes'
                    break
                size = min(TRIAL_BYTES if self.trial else CHUNK_BYTES, available)
                for attempt in range(3):
                    try:
                        data = self.fetch(size)
                        break
                    except (requests.Timeout, requests.ConnectionError, requests.HTTPError,
                            requests.exceptions.ChunkedEncodingError) as exc:
                        if isinstance(exc, requests.HTTPError) and exc.response.status_code not in (500, 502, 503, 504):
                            raise
                        if attempt == 2 or (self.limit is not None and self.state['requests'] >= self.limit):
                            raise
                        self.sleep(self.rand(60, 180))
                start = self.offset
                self.offset += len(data)
                rel = f'files/user-problem-ranges/{start:012d}-{self.offset - 1:012d}.jsonl'
                target = self.out / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_name(target.name + '.tmp')
                tmp.write_bytes(data)
                os.replace(tmp, target)
                self.manifest['files'][f'{URL}#bytes={start}-{self.offset - 1}'] = {
                    'path': rel, 'source_url': URL, 'kind': 'user-problem-range',
                    'range_start': start, 'range_end': self.offset - 1,
                    'source_size': self.source_size, 'validator': self.validator,
                    'size_bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(), 'fetched_at': now()}
                self.checkpoint()
                if reporter:
                    reporter.total_bytes = self.used() - self.offset + self.source_size
                    reporter.update(self.used() - baseline)
                # A final allowance smaller than one record cannot be consumed safely.
                if len(data) < size and self.offset < self.source_size and size == available:
                    self.state['reason'] = 'max_bytes (不足以容纳下一条完整记录)'
                    break
            self.state['status'] = 'done'
        except Exception as exc:
            code = 1
            self.state.update(status='blocked' if isinstance(exc, Throttled) else 'failed',
                              reason=f'{type(exc).__name__}: {exc}'[:700])
        finally:
            if reporter:
                reporter.close()
            self.state.update(finished_at=now(), next_offset=self.offset, source_size=self.source_size,
                              remaining_bytes=None if self.source_size is None else self.source_size - self.offset)
            self.checkpoint()
            if self.registry is not None:
                result = register_and_verify(self.registry, self.cfg['material_id'], self.record())
                self.state['registration'] = result
                save_json(self.state_path, self.state)
                if not result.get('registered'):
                    code = 1
        return code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--max-bytes', type=int, default=CAP)
    args = parser.parse_args(argv)
    cfg = load_config(CONFIG)
    registry = None
    if os.environ.get('SKILLDEP_RESUME_TRIAL') is None:
        from ..codehub import CodeHubSkillDep
        registry = CodeHubSkillDep()
    runner = Resume(cfg, max_bytes=args.max_bytes, registry=registry)
    code = runner.run()
    print(json.dumps(runner.state, ensure_ascii=False), flush=True)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
