"""Resume the 4byte.directory event-signature API, one JSON file per page (100 entries).

Reuses ListingCrawler's request gap, transient retry, breaker (``site_guard``), manifest and
CodeHub registration; only the page loop is specific: every page is kept raw in
``files/event-signatures-page-00001.json`` and pages already verified in the manifest are skipped.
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

CONFIG_NAME = 'sd-960329522f7a-4byte.json'
CHALLENGE_TEXTS = ('Just a moment', 'cf-chl', 'captcha', 'Attention Required')


class FourByteCrawler(ListingCrawler):
    def _page(self, page: int) -> dict[str, Any] | None:
        """Fetch and save one page; None when it is past the end (404)."""
        url = self.cfg['list_url'].replace('{page}', str(page))

        def fetch() -> Any:
            resp = self._request('GET', url)
            if resp.status_code == 404:
                return None
            body = resp.content
            if reason := check_blocked(resp.status_code, body):
                self._block(reason, url, throttle=True)
            if resp.status_code in (500, 502, 503, 504):
                raise Transient(f'HTTP {resp.status_code}', resp.status_code)
            head = body[:2048].decode('utf-8', errors='ignore')
            if any(t in head for t in CHALLENGE_TEXTS):
                self._block('出现 Cloudflare/验证码挑战页', url)
            try:
                data = json.loads(body)
            except ValueError:
                raise Transient('响应不是合法 JSON', resp.status_code)
            if not isinstance(data, dict) or not isinstance(data.get('results'), list):
                raise Transient('JSON 缺少 results', resp.status_code)
            return body, data

        got = self._retry(fetch, url)
        if got is None:
            return None
        body, data = got
        rel = f'files/event-signatures-page-{page:05d}.json'
        target = self.out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + '.tmp')
        tmp.write_bytes(body)
        os.replace(tmp, target)
        self.manifest['files'][url] = {
            'path': rel, 'source_url': url, 'name': f'event-signatures page {page}', 'size_bytes': len(body),
            'sha256': hashlib.sha256(body).hexdigest(), 'fetched_at': _now(), 'items': len(data['results'])}
        return data

    def run(self) -> dict[str, Any]:
        self.state.update(status='running', started_at=_now(), pid=os.getpid(), skipped=[])
        for stale in ('blocked_at', 'blocked_reason', 'blocked_url', 'error', 'finished_at', 'stopped_reason'):
            self.state.pop(stale, None)
        _wj(self.state_path, self.state)
        max_bytes = int(self.cfg.get('max_bytes') or 0)
        try:
            if self.registry is not None:
                assert_open(self.registry, self._source_url())
                self.report_progress()
            page, skips = 1, 0
            while True:
                url = self.cfg['list_url'].replace('{page}', str(page))
                if self.state.get('total') and page > self.state['total']:
                    break
                if self._verified(url):
                    page += 1
                    continue
                if max_bytes and sum(e['size_bytes'] for e in self.manifest['files'].values()) >= max_bytes:
                    self.state['stopped_reason'] = 'max_bytes'
                    break
                try:
                    data = self._page(page)
                except Transient as exc:
                    self.state['skipped'].append({'url': url, 'reason': str(exc), 'status_code': exc.status,
                                                  'at': _now()})
                    skips += 1
                    if skips >= MAX_CONSECUTIVE_SKIPS:
                        self.state.update(status='blocked', blocked_at=_now(), blocked_reason='站点连续出错',
                                          throttle=False)
                        raise Blocked('站点连续出错') from exc
                    page += 1
                    continue
                skips = 0
                if data is None:  # past the last page
                    break
                if count := data.get('count'):
                    self.state['total'] = -(-int(count) // int(self.cfg.get('page_size', 100)))
                    self.state['item_total'] = int(count)
                self._save()
                if page % 20 == 0:
                    self.report_progress()
                if not data.get('next'):
                    break
                page += 1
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
    crawler = FourByteCrawler(cfg, registry=registry, log=lambda m: print(f'{_now()} {m}', flush=True))
    state = crawler.run()
    print(json.dumps({k: state.get(k) for k in ('status', 'total', 'stopped_reason', 'blocked_reason', 'error')},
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
