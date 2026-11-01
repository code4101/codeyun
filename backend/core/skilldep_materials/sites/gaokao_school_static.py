"""Resume the 掌上高考 (gaokao.cn) static school data, one JSON file per request.

Reuses ListingCrawler's request gap, transient retry, breaker (``site_guard``), manifest and
CodeHub registration. The school list ``school/name.json`` gives every school id; per school
``info.json``, ``dic/provincescore.json`` (province/year index) and ``provincescore/{province}.json``
for each province of that index are saved under ``files/school/<id>/``. Files already verified in
the manifest are skipped (the first-round ``files/entry.json`` is school 31's index); a 404
(OSS ``NoSuchKey``) is remembered in ``state['missing']`` and not asked again.
Trial: ``SKILLDEP_RESUME_TRIAL`` / ``SKILLDEP_RESUME_TRIAL_DIR`` cap the request count and
redirect the output; nothing is registered.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

from ..listing_crawl import (CONFIG_DIR, MAX_CONSECUTIVE_SKIPS, Blocked, ListingCrawler, Transient,
                             TrialLimitReached, _now, _wj, check_blocked, load_config)
from ..site_guard import SiteBlocked, assert_open

CONFIG_NAME = 'sd-0eb1f57b8148-gaokao-school.json'
CHALLENGE_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证', '登录')


class GaokaoSchoolCrawler(ListingCrawler):
    def _fetch(self, url: str, rel: str, name: str) -> bytes | None:
        """Fetch ``url`` into ``rel`` and record it; None on 404 (no such key)."""
        def fetch() -> bytes | None:
            resp = self._request('GET', url)
            if resp.status_code == 404:
                return None
            body = resp.content
            if reason := check_blocked(resp.status_code, body):
                self._block(reason, url, throttle=True)
            if resp.status_code != 200:
                raise Transient(f'HTTP {resp.status_code}', resp.status_code)
            try:
                data = json.loads(body)
            except ValueError:
                if any(t in body[:2048].decode('utf-8', errors='ignore') for t in CHALLENGE_TEXTS):
                    self._block('出现验证码/登录页', url)
                raise Transient('响应不是合法 JSON', resp.status_code)
            if not isinstance(data, dict) or data.get('code') != '0000':
                raise Transient(f'接口 code={data.get("code") if isinstance(data, dict) else None}', resp.status_code)
            return body

        body = self._retry(fetch, url)
        if body is None:
            return None
        target = self.out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + '.tmp')
        tmp.write_bytes(body)
        os.replace(tmp, target)
        self.manifest['files'][url] = {
            'path': rel, 'source_url': url, 'name': name, 'size_bytes': len(body),
            'sha256': hashlib.sha256(body).hexdigest(), 'content_type': 'application/json', 'fetched_at': _now()}
        return body

    def _get(self, url: str, rel: str, name: str) -> bytes | None:
        """Bytes of a file, from disk when already verified, else fetched; None when missing or skipped."""
        if self._verified(url):
            return (self.out / self.manifest['files'][url]['path']).read_bytes()
        if url in self.state.setdefault('missing', []):
            return None
        try:
            body = self._fetch(url, rel, name)
        except Transient as exc:
            self.state.setdefault('skipped', []).append(
                {'url': url, 'reason': str(exc), 'status_code': exc.status, 'at': _now()})
            self._skips += 1
            if self._skips >= MAX_CONSECUTIVE_SKIPS:
                self.state.update(status='blocked', blocked_at=_now(), blocked_reason='站点连续出错', throttle=False)
                raise Blocked('站点连续出错') from exc
            return None
        self._skips = 0
        if body is None:
            self.state['missing'].append(url)
        return body

    def _over_cap(self, max_bytes: int) -> bool:
        return bool(max_bytes) and sum(e['size_bytes'] for e in self.manifest['files'].values()) >= max_bytes

    def run(self) -> dict[str, Any]:
        self.state.update(status='running', started_at=_now(), pid=os.getpid(), skipped=[])
        for stale in ('blocked_at', 'blocked_reason', 'blocked_url', 'error', 'finished_at', 'stopped_reason'):
            self.state.pop(stale, None)
        _wj(self.state_path, self.state)
        base = self.cfg['base_url'].rstrip('/')
        max_bytes = int(self.cfg.get('max_bytes') or 0)
        self._skips = 0
        try:
            if self.registry is not None:
                assert_open(self.registry, self._source_url())
                self.report_progress()
            raw = self._get(self.cfg['list_url'], 'files/school-list.json', 'school list')
            if raw is None:
                raise Blocked('院校名录取不到')
            ids = sorted({str(x['school_id']) for x in json.loads(raw)['data']}, key=int)
            self.state['total_schools'] = len(ids)
            done = 0
            for sid in ids:
                if self._over_cap(max_bytes):
                    self.state['stopped_reason'] = 'max_bytes'
                    break
                root = f'{base}/school/{sid}'
                self._get(f'{root}/info.json', f'files/school/{sid}/info.json', f'school {sid} info')
                index = self._get(f'{root}/dic/provincescore.json', f'files/school/{sid}/provincescore-index.json',
                                  f'school {sid} province index')
                provinces: list[Any] = []
                if index is not None:
                    provinces = ((json.loads(index).get('data') or {}).get('newsdata') or {}).get('province') or []
                for pid in provinces:
                    if self._over_cap(max_bytes):
                        break
                    self._get(f'{root}/provincescore/{pid}.json', f'files/school/{sid}/provincescore/{pid}.json',
                              f'school {sid} province {pid} scores')
                done += 1
                self.state['schools_done'] = done
                self._save()
                if done % 25 == 0:
                    self.report_progress()
            else:
                if not self.state.get('skipped'):
                    self.state['total'] = len(self.manifest['files'])
            if self.state.get('status') == 'running':
                self.state['status'] = 'done'
        except SiteBlocked as exc:
            self.state.update(status='refused', error=str(exc))
        except Blocked as exc:
            self.log(f'BLOCKED {exc}')
        except TrialLimitReached as exc:
            self.state.update(status='done', stopped_reason='trial')
            self.log(str(exc))
        except Exception as exc:  # noqa: BLE001
            self.state.update(status='failed', error=f'{type(exc).__name__}: {exc}'[:500])
            self.log(f'FAILED {exc}')
        finally:
            self.state['finished_at'] = _now()
            self._save()
        return self.state


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    config_arg = next((a for a in args if not a.startswith('-')), CONFIG_NAME)
    cfg_path = Path(config_arg)
    if not cfg_path.is_file():
        cfg_path = CONFIG_DIR / config_arg
    cfg = load_config(cfg_path)
    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = trial_n is not None and bool(trial_dir)
    registry = None
    if trial:
        cfg['out_dir'] = trial_dir
    elif '--no-register' not in args:
        from ..codehub import CodeHubSkillDep
        registry = CodeHubSkillDep()
    crawler = GaokaoSchoolCrawler(cfg, registry=registry, log=lambda m: print(f'{_now()} {m}', flush=True))
    state = crawler.run()
    print(json.dumps({k: state.get(k) for k in ('status', 'schools_done', 'stopped_reason', 'blocked_reason', 'error')},
                     ensure_ascii=False), flush=True)
    if registry is not None and state.get('status') != 'refused':
        res = crawler.register()
        print(json.dumps({'registered': res.get('registered'), 'error': res.get('register_error')},
                         ensure_ascii=False), flush=True)
    if state.get('status') == 'blocked' and not state.get('throttle'):
        return 3
    return 0 if state.get('status') in ('done', 'blocked', 'refused') else 1


if __name__ == '__main__':
    raise SystemExit(main())
