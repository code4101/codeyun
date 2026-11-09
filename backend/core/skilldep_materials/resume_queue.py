"""SkillDep resume queue: carry partial first-round samples (CodeHub stage ``downloading``) on to the full source.

Candidates are the CodeHub '下载中' materials (``progress.stage == 'downloading'``). Tiers:
``config`` (a listing_crawl config exists: rerun it uncapped, it skips verified files), ``adapter`` (no resumable crawler yet: wait for development; no agent is launched), ``login`` (login /
purchase / captcha: never crawled, registered ``failed`` with the reason) and ``running`` (a live process
already owns it). A material's resumable command lives in ``<queue>/adapters/<id>.json`` (``{"argv": [...]}``).

Scheduling: one job per site at a time (site = ``site_guard.site_name``), different sites in parallel, at most
``concurrency`` (default 8, ``config.json``) mechanical jobs; ``adapter_writers`` (legacy name, default 2) bounds adapter acceptance trials.
Crawlers keep their own request gaps and trip ``site_guard`` themselves; a site with an active breaker is
skipped until it expires. Each item is capped at ``max_bytes`` (default 20GB); crawlers register the result
(``downloaded`` or ``partial`` + scope.note with what is left) and ``skilldep_auto_finalize`` takes over.
State, logs and config live under ``<data_dir>/skilldep-resume``.

CLI: ``uv run python -m backend.core.skilldep_materials.resume_queue dry-run|tick|state``
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from filelock import FileLock

from .site_guard import matching_block, site_name

GB = 1024 ** 3
DEFAULTS = {'concurrency': 8, 'adapter_writers': 2, 'max_bytes': 20 * GB, 'max_failures': 3}
REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = Path(__file__).with_name('configs')
LOGIN_TEXTS = ('登录', '付费', '购买', '验证码', 'captcha', '会员', '授权申请', '注册后')
ID_RE = re.compile(r'sd-[0-9a-f]{12}')


def queue_dir() -> Path:
    from backend.core.settings import get_settings
    path = get_settings().data_dir / 'skilldep-resume'
    (path / 'adapters').mkdir(parents=True, exist_ok=True)
    (path / 'logs').mkdir(parents=True, exist_ok=True)
    return path


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec='seconds')


def _rj(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def _wj(path: Path, data: Any) -> None:
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


def load_config(root: Path) -> dict[str, Any]:
    cfg = {**DEFAULTS, **_rj(root / 'config.json', {})}
    if not (root / 'config.json').exists():
        _wj(root / 'config.json', cfg)
    return cfg


def append_log(root: Path, entry: dict[str, Any]) -> None:
    with (root / 'queue.jsonl').open('a', encoding='utf-8') as fh:
        fh.write(json.dumps({'at': _now(), **entry}, ensure_ascii=False) + '\n')


def live_material_processes() -> dict[str, list[int]]:
    """Material id -> PIDs of live python/uv/bash processes whose command line (or script body) names it."""
    import psutil
    out: dict[str, list[int]] = {}
    for proc in psutil.process_iter(['pid', 'cmdline']):
        argv = proc.info.get('cmdline') or []
        exe = Path(argv[0]).name.lower() if argv else ''
        if not exe.startswith(('python', 'uv', 'bash', 'claude', 'node')):
            continue
        text = ' '.join(argv)
        ids = set(ID_RE.findall(text))  # watchers that only name ids in their script body do not count
        for mid in ids:
            out.setdefault(mid, []).append(proc.info['pid'])
    return out


def config_for(material_id: str) -> Path | None:
    return next((p for p in sorted(CONFIG_DIR.glob(f'{material_id}*.json'))), None)


def classify(material: dict[str, Any], record: dict[str, Any], root: Path) -> tuple[str, str]:
    mid = material['id']
    text = f"{(record.get('scope') or {}).get('note') or ''} {record.get('error') or ''}"
    if material.get('requires_login_or_purchase'):
        return 'login', '方案标注需要登录/购买'
    if not material.get('url'):
        return 'login', '方案无直链'
    if load_adapter(root / 'adapters' / f'{mid}.json') is not None:
        return 'config', 'resume adapter ready'
    if cfg := config_for(mid):
        return 'config', f'listing_crawl config {cfg.name}'
    if any(t in text for t in LOGIN_TEXTS):
        return 'login', f'首轮记录提示需登录/验证码：{text.strip()[:120]}'
    return 'adapter', 'needs development: no resumable crawler'


def own_record(hub, material_id: str) -> dict[str, Any]:
    recs = hub.acquisitions(material_id)
    return next((r for r in recs if r.get('device_id') == hub.device_id), recs[0] if recs else {})


def scan(hub, root: Path) -> dict[str, Any]:
    progress = hub.progress()
    materials = {m['id']: m for m in hub.materials()}
    blocks = hub.site_blocks()
    live = live_material_processes()
    state = _rj(root / 'state.json', {'materials': {}})
    ids = [mid for mid, prog in progress.items() if prog.get('stage') == 'downloading']
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as pool:
        records = dict(zip(ids, pool.map(lambda mid: own_record(hub, mid), ids)))
    items = []
    for mid in ids:
        prog = progress[mid]
        m = materials.get(mid, {'id': mid})
        rec = records[mid]
        tier, reason = classify(m, rec, root)
        st = state['materials'].get(mid, {})
        if live.get(mid) and st.get('pid') not in live.get(mid, []):
            tier, reason = 'running', f'live process {live[mid][:3]}'
        url = m.get('url') or ''
        block = matching_block(blocks, url) if url else None
        est = m.get('size_mb_est')
        items.append({'material_id': mid, 'name': m.get('name'), 'site': site_name(url) if url else '-',
                      'url': url, 'tier': tier, 'reason': reason, 'status': prog.get('status'),
                      'have_bytes': prog.get('have_bytes') or 0, 'size_mb_est': est,
                      'over_cap': bool(est and est * 1024 * 1024 > DEFAULTS['max_bytes']),
                      'priority': m.get('priority'), 'blocked': block[0] if block else None,
                      'scope_note': (rec.get('scope') or {}).get('note'), 'live_pids': live.get(mid, []),
                      'queue': st, 'record': rec})
    items.sort(key=lambda c: -(c['priority'] or 0))
    return {'scanned_at': _now(), 'items': items}


def summarize(report: dict[str, Any], cap: int) -> dict[str, Any]:
    tiers: dict[str, int] = {}
    sites: dict[str, list[str]] = {}
    est_total = 0.0
    for it in report['items']:
        tiers[it['tier']] = tiers.get(it['tier'], 0) + 1
        sites.setdefault(it['site'], []).append(f"{it['material_id']}[{it['tier']}]")
        if it['tier'] in ('config', 'adapter') and it['size_mb_est']:
            est_total += min(it['size_mb_est'] * 1024 * 1024, cap) - it['have_bytes']
    return {'count': len(report['items']), 'sites': len(sites), 'tiers': tiers,
            'estimated_remaining_gb': round(max(est_total, 0) / GB, 1),
            'over_cap': [f"{i['material_id']} {i['name']} ~{round(i['size_mb_est'] / 1024)}GB"
                         for i in report['items'] if i['over_cap']],
            'by_site': dict(sorted(sites.items(), key=lambda kv: -len(kv[1])))}


def inventory_manifest(root: Path, material_id: str, path: str | None) -> dict[str, Any] | None:
    """File list (relative path + size) of what is on disk, for a partial record; None when nothing is there."""
    import hashlib
    base = Path(path) if path else None
    if not base or not base.exists():
        return None
    files = [base] if base.is_file() else [f for f in base.rglob('*') if f.is_file()]
    entries = [{'path': f.relative_to(base).as_posix() if base.is_dir() else f.name, 'size_bytes': f.stat().st_size}
               for f in files]
    total = sum(e['size_bytes'] for e in entries)
    if not total:
        return None
    target = root / 'manifests' / f'{material_id}.json'
    target.parent.mkdir(exist_ok=True)
    _wj(target, {'material_id': material_id, 'root': str(base), 'generated_at': _now(), 'total_bytes': total,
                 'file_count': len(entries), 'files': entries})
    return {'path': str(base), 'size_bytes': total, 'manifest_path': str(target),
            'manifest_sha256': hashlib.sha256(target.read_bytes()).hexdigest()}


def reconcile(hub, report: dict[str, Any], *, dry_run: bool = False) -> list[dict[str, Any]]:
    """status=downloading with no live owner: re-register as partial (bytes on disk) or failed, with the reason."""
    out = []
    for it in report['items']:
        if it['status'] != 'downloading' or it['live_pids'] or (it['queue'].get('pid') and it['queue'].get('running')):
            continue
        rec = it['record']
        if not rec:
            continue
        new = {k: v for k, v in rec.items() if k in ('device_id', 'device_name', 'availability', 'path', 'source_url',
                                                    'size_bytes', 'sha256', 'manifest_path', 'manifest_sha256')}
        new.update(device_id=hub.device_id, device_name=hub.device_name, finished_at=_now())
        reason = f"{_now()[:16]} 核对：下载进程已不存在（登记于 {str(rec.get('recorded_at') or '')[:16]}），首轮中断"
        inv = None if dry_run else inventory_manifest(queue_dir(), it['material_id'], rec.get('path'))
        if inv or (dry_run and it['have_bytes'] > 0):
            new.update(inv or {})
            note = (rec.get('scope') or {}).get('note') or ''
            new.update(status='partial', scope={**{k: v for k, v in (rec.get('scope') or {}).items()
                                                   if k in ('items', 'pages', 'page_limit')},
                                                'note': f"{note}；{reason}，已取 {(inv or {}).get('size_bytes', it['have_bytes'])} 字节，待续采队列续到全量"[-2000:].lstrip('；')})
        else:
            new.update(status='failed', error=f'{reason}，本地无已下字节')
        entry = {'material_id': it['material_id'], 'name': it['name'], 'to': new['status']}
        if not dry_run:
            from .acquire import register_and_verify
            entry.update(register_and_verify(hub, it['material_id'], new))
            entry.pop('remote_record', None)
        out.append(entry)
    return out


def mark_login(hub, item: dict[str, Any]) -> dict[str, Any]:
    from .acquire import register_and_verify
    rec = item['record']
    new = {'device_id': hub.device_id, 'device_name': hub.device_name, 'status': 'failed',
           'availability': rec.get('availability') or 'windows_local', 'source_url': item['url'] or rec.get('source_url'),
           'finished_at': _now(), 'error': f"续采跳过（不硬爬）：{item['reason']}"[:500]}
    res = register_and_verify(hub, item['material_id'], new)
    res.pop('remote_record', None)
    return res


LOGIN_NOTE = '余下需登录/验证码，未续采'


def mark_login_partial(hub, item: dict[str, Any]) -> dict[str, Any]:
    """Heuristic login/captcha hit with data on disk: keep partial, append the stop reason to scope.note once."""
    from .acquire import register_and_verify
    rec = item['record']
    scope = dict(rec.get('scope') or {})
    note = scope.get('note') or ''
    if LOGIN_NOTE in note:
        return {'registered': True, 'skipped': 'note already present'}
    scope['note'] = f'{note}；{LOGIN_NOTE}'.lstrip('；')[-2000:]
    new = {k: v for k, v in rec.items() if k in ('availability', 'path', 'source_url', 'size_bytes', 'sha256',
                                                'manifest_path', 'manifest_sha256', 'started_at', 'finished_at')}
    new.update(device_id=hub.device_id, device_name=hub.device_name, status='partial', scope=scope)
    res = register_and_verify(hub, item['material_id'], new)
    res.pop('remote_record', None)
    return res


def adapter_prompt(item: dict[str, Any], cap: int, adapter_file: Path) -> str:
    return (
        f"SkillDep 续采队列：为素材 {item['material_id']}（{item['name']}，{item['url']}）写可续采的机械爬虫。"
        f"首轮只取了样本：{item['scope_note'] or '无 scope'}；本地已取 {item['have_bytes']} 字节。"
        "先看 F:/CodeYun/materials/m2610skilldependency/orchestration/old-materials-cc/scripts 下引用该 id 的首轮脚本和"
        " backend/core/skilldep_materials（listing_crawl 配置/acquire/site_guard/progress）。优先写 listing_crawl 配置"
        f"（configs/{item['material_id']}-<短名>.json，out_dir 沿用首轮目录、跳过已下文件）；不适用时在"
        " backend/core/skilldep_materials/sites/ 写适配器模块。要求：只续 scope 未取部分，沿用首轮请求间隔不调快；"
        f"单素材上限 {cap // GB}GB，超出的在 scope.note 写明余量；遇 403/412/429/限流文案用 site_guard.trip 熔断并停；"
        "需要登录/付费/验证码就不写爬虫、以非零退出并说明；结束用 put_acquisition（register_and_verify）登记 downloaded 或 "
        "partial+scope.note 并读回。不要自己跑全量下载、不要 commit。写完后把可直接机械运行的命令写入 "
        f"{adapter_file}（用 json.dump 写，保证路径反斜杠转义合法），格式 {{\"argv\": [\"<python>\", \"-m\", ...]}}（python 用 sys.executable 等价的 "
        f"{sys.executable}，cwd 为仓库根），可先用极小上限跑通一页验证。写完后队列会做验收试跑：设置环境变量 "
        "SKILLDEP_RESUME_TRIAL=<请求数上限> 与 SKILLDEP_RESUME_TRIAL_DIR=<目录> 时，适配器只发不超过该数量的请求"
        "（如列表第 1 页 + 2 条详情），把产出写进该目录、不写正式目录、不登记 CodeHub；listing_crawl 配置由队列自动改写试跑。"
        "产出须非空、JSON 合法、是目标数据而非错误页/登录页/空 HTML，不通过则另交模型重写。")


def _alive(pid: int | None, created: float | None = None, started_at: str | None = None) -> bool:
    """Live and still the process we spawned: a PID reused after a restart/reboot does not count."""
    if not pid:
        return False
    try:
        import psutil
        proc = psutil.Process(pid)
        if created is not None and abs(proc.create_time() - created) > 2:
            return False
        if created is None and started_at and proc.create_time() > dt.datetime.fromisoformat(started_at).timestamp() + 5:
            return False
        return proc.status() != psutil.STATUS_ZOMBIE
    except Exception:  # noqa: BLE001
        return False


def _create_time(pid: int) -> float | None:
    try:
        import psutil
        return psutil.Process(pid).create_time()
    except Exception:  # noqa: BLE001
        return None


def load_adapter(path: Path) -> list[str] | None:
    """argv of a writer-produced adapter file; unescaped Windows backslashes are repaired, anything else is None."""
    if not path.is_file():
        return None
    text = path.read_text(encoding='utf-8-sig')
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        try:
            data = json.loads(text.replace('\\', '/'))
        except json.JSONDecodeError:
            return None
        _wj(path, data)
    argv = data.get('argv') if isinstance(data, dict) else None
    if not (isinstance(argv, list) and argv and all(isinstance(a, str) and a for a in argv)):
        return None
    return argv


def adapter_ready(root: Path, mid: str) -> bool:
    """Usable adapter on disk; an unusable one is set aside so the material goes back to the writer tier."""
    path = root / 'adapters' / f'{mid}.json'
    if load_adapter(path) is not None:
        return True
    if path.is_file():
        path.replace(path.with_name(f'{mid}.invalid.json'))
    return False


def _resume_argv(item: dict[str, Any], root: Path, cap: int) -> list[str]:
    adapter = load_adapter(root / 'adapters' / f"{item['material_id']}.json")
    if adapter:
        return adapter
    cfg = json.loads(config_for(item['material_id']).read_text(encoding='utf-8'))
    for key in ('max_items', 'max_pages', 'max_files'):
        if key in cfg:
            cfg[key] = 10 ** 9
    for sec in cfg.get('sections') or []:
        for key in ('max_items', 'max_pages'):
            if key in sec:
                sec[key] = 10 ** 9
    cfg['max_bytes'] = cap
    path = root / 'adapters' / f"{item['material_id']}.resume-config.json"
    _wj(path, cfg)
    return [sys.executable, '-m', 'backend.core.skilldep_materials.listing_crawl', str(path), '--max-bytes', str(cap)]


def _spawn(argv: list[str], log: Path, stdin_file: Path | None = None, *, header: bool = True) -> int:
    fh = log.open('a' if header else 'w', encoding='utf-8')
    if header:
        fh.write(f'\n== {_now()} {argv}\n')
        fh.flush()
    flags = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    env = {**os.environ, 'PYTHONIOENCODING': 'utf-8', 'PYTHONUNBUFFERED': '1'}
    return subprocess.Popen(argv, cwd=REPO_ROOT, stdout=fh, stderr=subprocess.STDOUT,
                            stdin=stdin_file.open('rb') if stdin_file else subprocess.DEVNULL,
                            creationflags=flags, env=env).pid


def retryable_network_stop(record: dict[str, Any], started_at: str | None) -> bool:
    """Only a fresh partial record explicitly reporting a network exception qualifies.

    Old notes must not rearm a newly exhausted/access-limited crawl. Requests are
    replayed by the crawler's checkpoint logic, within the existing failure cap.
    """
    if record.get('status') != 'partial' or not started_at or not record.get('finished_at'):
        return False
    try:
        if dt.datetime.fromisoformat(record['finished_at']) < dt.datetime.fromisoformat(started_at):
            return False
    except (ValueError, TypeError):
        return False
    note = str((record.get('scope') or {}).get('note') or '')
    stop = note.rsplit('停止原因：', 1)
    return len(stop) == 2 and stop[1].startswith(('SSLError:', 'ConnectTimeout:', 'ReadTimeout:', 'ConnectionError:'))


def tick(*, dry_run: bool = False, hub=None) -> dict[str, Any]:
    """Reap finished jobs, reconcile stale records, then fill free site slots up to the concurrency limits."""
    from .codehub import CodeHubSkillDep
    hub = hub or CodeHubSkillDep()
    root = queue_dir()
    cfg = load_config(root)
    if cfg.get('closed'):
        return {'skipped': 'downloads closed', 'reason': cfg.get('closed_reason', '')}
    with FileLock(str(root / 'tick.lock'), timeout=60):
        state = _rj(root / 'state.json', {'materials': {}})
        reaped = []
        for mid, st in state['materials'].items():
            if st.get('running') and not _alive(st.get('pid'), st.get('pid_created'), st.get('started_at')):
                st['running'] = False
                st['finished_at'] = _now()
                if st.get('kind') == 'adapter' and st.get('writer'):
                    reaped.append(writer_finished(root, mid, st))
                    continue
                if st.get('kind') == 'verify':
                    reaped.append(trial_finished(root, mid, st))
                    continue
                if st.get('kind') == 'adapter' and not adapter_ready(root, mid):
                    st['failures'] = st.get('failures', 0) + 1
                if st.get('kind') == 'crawl':
                    st['crawl_exits'] = st.get('crawl_exits', 0) + 1
                    st['adapter_done'] = bool(st.get('via_adapter'))
                reaped.append({'material_id': mid, 'kind': st.get('kind')})
        if not dry_run:
            _wj(root / 'state.json', state)
        report = scan(hub, root)
        reaped_crawls = {r['material_id'] for r in reaped if r.get('kind') == 'crawl'}
        for item in report['items']:
            mid = item['material_id']
            if mid in reaped_crawls:
                st = state['materials'][mid]
                if retryable_network_stop(item.get('record') or {}, st.get('started_at')):
                    st.update(adapter_done=False, failures=st.get('failures', 0) + 1,
                              last_error='crawler stopped on a transient network exception')
        summary = summarize(report, cfg['max_bytes'])
        if dry_run:
            return {**summary, 'config': cfg, 'reconcile': reconcile(hub, report, dry_run=True),
                    'items': [{k: v for k, v in i.items() if k != 'record'} for i in report['items']]}
        reconciled = reconcile(hub, report)
        logins = []
        for it in report['items']:
            # Plan-flagged login/purchase becomes failed; a heuristic hit keeps partial with LOGIN_NOTE. Never crawled.
            if it['tier'] != 'login' or it['queue'].get('login_marked'):
                continue
            mark = mark_login if it['reason'].startswith('方案') or it['status'] != 'partial' else mark_login_partial
            res = mark(hub, it)
            logins.append({'material_id': it['material_id'], **res})
            if res.get('registered'):
                state['materials'].setdefault(it['material_id'], {})['login_marked'] = _now()
        sites = {it['material_id']: it['site'] for it in report['items']}
        for mid, st in state['materials'].items():  # running jobs keep the current site key after a regrouping
            if st.get('running') and mid in sites:
                st['site'] = sites[mid]
        running = {mid: st for mid, st in state['materials'].items() if st.get('running')}
        busy_sites = {st.get('site') for st in running.values() if st.get('kind') in ('crawl', 'verify')}
        busy_sites |= {it['site'] for it in report['items'] if it['tier'] == 'running'}
        crawls = sum(1 for st in running.values() if st.get('kind') == 'crawl')
        writers = sum(1 for st in running.values() if st.get('kind') in ('adapter', 'verify'))
        started, errors = [], []
        for it in report['items']:
            mid, st = it['material_id'], state['materials'].setdefault(it['material_id'], {})
            if it['tier'] == 'adapter' and not st.get('running'):
                st.update(needs_development=True, development_reason=it['reason'])
                continue
            if (st.get('running') or stopped(st, cfg) or it['blocked']
                    or it['have_bytes'] >= cfg['max_bytes']):
                continue
            try:
                launched = dispatch(it, st, root, cfg, busy_sites=busy_sites, crawls=crawls, writers=writers)
            except Exception as exc:  # noqa: BLE001 - one bad item must not stop the whole queue
                st['failures'] = st.get('failures', 0) + 1
                st['last_error'] = f'{_now()} {type(exc).__name__}: {exc}'[:500]
                errors.append({'material_id': mid, 'error': st['last_error']})
                continue
            if not launched:
                continue
            if launched['kind'] == 'crawl':
                crawls += 1
                busy_sites.add(it['site'])
            else:
                writers += 1
                if launched['kind'] == 'verify':
                    busy_sites.add(it['site'])
            started.append({'material_id': mid, 'name': it['name'], 'site': it['site'], **launched})
            _wj(root / 'state.json', state)
        _wj(root / 'state.json', state)
        entry = {'event': 'tick', 'reaped': reaped, 'reconciled': reconciled, 'login_failed': logins,
                 'started': started, 'errors': errors, 'running_crawls': crawls, 'running_writers': writers,
                 'needs_development': [mid for mid, st in state['materials'].items() if st.get('needs_development')]}
        append_log(root, entry)
        return {**summary, **entry}


def dispatch(it: dict[str, Any], st: dict[str, Any], root: Path, cfg: dict[str, Any], *, busy_sites: set,
             crawls: int, writers: int) -> dict[str, Any] | None:
    """Launch one detached job for ``it`` when a slot is free and return ``{kind, pid}``; never waits for it."""
    mid = it['material_id']
    has_adapter = adapter_ready(root, mid)
    if it['tier'] == 'config':
        st.pop('needs_development', None)
        st.pop('development_reason', None)
    if it['tier'] == 'config' and st.get('adapter_done'):
        return None  # the adapter crawled all it reaches; stays partial with its scope.note
    if it['tier'] == 'config' and not has_adapter and not config_for(mid):
        it = {**it, 'tier': 'adapter'}  # its adapter turned out unusable
    if it['tier'] == 'config' and st.get('crawl_exits') and not has_adapter:
        it = {**it, 'tier': 'adapter', 'scope_note': f"{it['scope_note'] or ''}（现有 listing_crawl 配置已跑完仍未全量，需更完整的爬虫）"}
    if it['tier'] == 'config' and has_adapter and st.get('verify') == 'pending':
        # A writer-made adapter must pass a short trial before the real crawl.
        if writers >= cfg['adapter_writers'] or it['site'] in busy_sites:
            return None
        argv = [sys.executable, '-m', 'backend.core.skilldep_materials.resume_queue', 'trial', mid]
        kind = 'verify'
    elif it['tier'] == 'config' and crawls < cfg['concurrency'] and it['site'] not in busy_sites:
        argv, kind = _resume_argv(it, root, cfg['max_bytes']), 'crawl'
    elif it['tier'] == 'adapter':
        # Routine operation never generates or executes model-written code.
        st.update(needs_development=True, development_reason=it['reason'])
        return None
    else:
        return None
    pid = _spawn(argv, root / 'logs' / f'{mid}.log')
    st.update(running=True, pid=pid, pid_created=_create_time(pid), kind=kind, site=it['site'], started_at=_now(),
              via_adapter=has_adapter)
    return {'kind': kind, 'pid': pid}


WRITER_TIMEOUT = 3600


def stopped(st: dict[str, Any], cfg: dict[str, Any]) -> bool:
    """Bound retries, including legacy state with per-provider failure flags."""
    return st.get('failures', 0) >= cfg['max_failures']


def next_writer(st: dict[str, Any]) -> str:
    """Failures never change the configured billing resource."""
    return 'openai'


def writer_command(writer: str, prompt: Path) -> tuple[list[str], Path | None]:
    """Legacy callers fail closed: routine queues cannot start an agent."""
    raise ValueError('SkillDep uses fixed crawlers and direct content API; adapters require development')


TRIAL_SECONDS = 300
TRIAL_REQUESTS = 20
BAD_PAGE_TEXTS = LOGIN_TEXTS + ('访问过于频繁', '请求过于频繁', '限制访问', '404 Not Found', 'Access Denied', '安全验证',
                                '页面不存在', 'Forbidden')


def writer_result(st: dict[str, Any]) -> dict[str, Any]:
    """provider / model / attempts of a finished writer, from its JSON stdout."""
    out = Path(st['writer_out']) if st.get('writer_out') else None
    text = out.read_text(encoding='utf-8', errors='replace') if out and out.is_file() else ''
    data: dict[str, Any] = {}
    for line in reversed([x for x in text.splitlines() if x.strip().startswith('{')]):
        try:
            data = json.loads(line)
            break
        except json.JSONDecodeError:
            continue
    if st.get('writer') == 'sonnet':
        status = 'error' if data.get('is_error') else ('ok' if data else 'unknown')
        return {'provider': 'claude-code', 'model': 'sonnet', 'status': status,
                'attempts': [{'provider': 'claude-code', 'model': 'sonnet', 'status': status}]}
    return {'provider': data.get('provider'), 'model': data.get('model'), 'status': data.get('status'),
            'attempts': data.get('attempts') or []}


def _writer_failed(root: Path, mid: str, st: dict[str, Any], why: str) -> None:
    """Count one failure; new attempts keep the configured resource and max_failures bound."""
    st['failures'] = st.get('failures', 0) + 1
    st['last_error'] = f"{_now()} {st.get('writer')} {why}"[:500]
    path = root / 'adapters' / f'{mid}.json'
    if path.is_file():
        path.replace(path.with_name(f"{mid}.rejected-{st.get('writer')}.json"))
    st.pop('verify', None)


def migrate_writers(*, restart: bool = False) -> dict[str, Any]:
    """Stop registered legacy model writers at a resource cutover, preserving crawlers and adapters.

    PID creation time must match before stopping a tree. Interrupted work does not
    consume a failure allowance; an existing adapter still has to pass the normal trial.
    """
    import psutil
    root = queue_dir()
    stopped = []
    with FileLock(str(root / 'tick.lock'), timeout=60):
        state = _rj(root / 'state.json', {'materials': {}})
        for mid, st in state['materials'].items():
            if (not st.get('running') or st.get('kind') != 'adapter'
                    or (st.get('writer') == 'openai' and not restart)):
                continue
            pid = st.get('pid')
            if _alive(pid, st.get('pid_created'), st.get('started_at')):
                proc = psutil.Process(pid)
                expected = st.get('pid_created')
                if expected is None or abs(proc.create_time() - expected) > 0.01:
                    raise ValueError(f'{mid}: writer PID identity cannot be verified')
                children = proc.children(recursive=True)
                proc.terminate()
                for child in children:
                    try:
                        child.terminate()
                    except psutil.NoSuchProcess:
                        pass
                _, alive = psutil.wait_procs([proc, *children], timeout=5)
                for child in alive:
                    child.kill()
                _, alive = psutil.wait_procs(alive, timeout=5)
                if alive:
                    raise RuntimeError(f'{mid}: writer process tree is still alive')
            st.update(running=False, finished_at=_now(), resource_migrated=True)
            if adapter_ready(root, mid):
                st['verify'] = 'pending'
            stopped.append(mid)
            _wj(root / 'state.json', state)
        append_log(root, {'event': 'resource_migration', 'resource': 'openai', 'stopped': stopped})
    return {'stopped': stopped, 'resource': 'openai'}


def writer_finished(root: Path, mid: str, st: dict[str, Any]) -> dict[str, Any]:
    info = writer_result(st)
    ok = adapter_ready(root, mid)
    st['writer_info'] = {'provider': info.get('provider'), 'model': info.get('model')}
    if ok:
        st['verify'] = 'pending'
    else:
        _writer_failed(root, mid, st, '未写出可用适配器')
    append_log(root, {'event': 'writer_done', 'material_id': mid, 'writer': st.get('writer'), **info,
                      'adapter_written': ok})
    return {'material_id': mid, 'kind': 'adapter', 'writer': st.get('writer'), 'adapter_written': ok,
            'provider': info.get('provider'), 'model': info.get('model')}


def trial_finished(root: Path, mid: str, st: dict[str, Any]) -> dict[str, Any]:
    res = _rj(root / 'trials' / f'{mid}.json', {'passed': False, 'reason': '试跑无结果文件'})
    passed = bool(res.get('passed'))
    if passed:
        st['verify'] = 'passed'
    else:
        _writer_failed(root, mid, st, f"验收不通过：{res.get('reason')}")
    append_log(root, {'event': 'acceptance', 'material_id': mid, 'writer': st.get('writer'),
                      **(st.get('writer_info') or {}), 'passed': passed, 'reason': res.get('reason'),
                      'files': res.get('files')})
    return {'material_id': mid, 'kind': 'verify', 'writer': st.get('writer'), 'passed': passed,
            'reason': res.get('reason')}


def judge_trial_output(files: list[Path]) -> tuple[bool, str]:
    """Trial output must be non-empty, JSON must parse, and pages must not be error / login / blank HTML."""
    files = [f for f in files if f.is_file()]
    if not files:
        return False, '试跑无产出文件'
    good, bad = 0, []
    for f in files:
        data = f.read_bytes()
        if not data.strip():
            bad.append(f'{f.name}: 空文件')
            continue
        suffix = f.suffix.lower()
        if suffix == '.json':
            try:
                json.loads(data.decode('utf-8-sig'))
            except Exception:  # noqa: BLE001
                bad.append(f'{f.name}: JSON 非法')
                continue
        if suffix in ('.html', '.htm', '.txt', '.md', '.json'):
            head = data[:65536].decode('utf-8', errors='ignore')
            body = re.sub(r'<script.*?</script>|<style.*?</style>|<[^>]+>', ' ', head, flags=re.S | re.I)
            if suffix in ('.html', '.htm') and len(body.split()) < 20:
                bad.append(f'{f.name}: 空 HTML')
                continue
            if len(data) < 4096 and (hit := next((t for t in BAD_PAGE_TEXTS if t in body), None)):
                bad.append(f'{f.name}: 疑似错误/登录页（{hit}）')
                continue
        good += 1
    if not good:
        return False, '；'.join(bad[:5])
    if len(bad) > good:
        return False, '坏文件多于好文件：' + '；'.join(bad[:5])
    return True, f'{good} 个文件合格' + (f'，{len(bad)} 个不合格' if bad else '')


def run_trial(mid: str) -> dict[str, Any]:
    """Short acceptance run of a writer-made adapter into a scratch dir (env contract + listing_crawl rewrite)."""
    import time
    root = queue_dir()
    argv = load_adapter(root / 'adapters' / f'{mid}.json')
    argv_before = list(argv) if argv else []
    out = root / 'trials' / mid
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    result: dict[str, Any] = {'material_id': mid, 'started_at': _now()}
    if not argv:
        result.update(passed=False, reason='适配器不可用')
    else:
        module = 'backend.core.skilldep_materials.listing_crawl'
        if module in argv and argv.index(module) + 1 < len(argv):
            i = argv.index(module) + 1
            cfg_path = Path(argv[i]) if Path(argv[i]).is_absolute() else REPO_ROOT / argv[i]
            cfg = json.loads((cfg_path if cfg_path.is_file() else CONFIG_DIR / argv[i]).read_text(encoding='utf-8'))
            cfg.update(out_dir=str(out / 'files'), max_items=2, max_pages=1)
            for sec in cfg.get('sections') or []:
                sec.update(max_items=2, max_pages=1)
            _wj(out / 'trial-config.json', cfg)
            argv = [*argv[:i], str(out / 'trial-config.json'), '--no-register']
            if '--system-ca' in argv_before:
                argv.append('--system-ca')
        env = {**os.environ, 'PYTHONIOENCODING': 'utf-8', 'SKILLDEP_RESUME_TRIAL': str(TRIAL_REQUESTS),
               'SKILLDEP_RESUME_TRIAL_DIR': str(out / 'files')}
        started = time.time()
        with (out / 'trial.log').open('w', encoding='utf-8') as log:
            proc = subprocess.Popen(argv, cwd=REPO_ROOT, stdout=log, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, env=env,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            try:
                rc: Any = proc.wait(timeout=TRIAL_SECONDS)
            except subprocess.TimeoutExpired:
                proc.kill()
                rc = 'timeout'
        files = list((out / 'files').rglob('*')) if (out / 'files').exists() else []
        passed, reason = judge_trial_output(files)
        result.update(passed=passed, reason=f'退出码 {rc}；{reason}', files=sum(1 for f in files if f.is_file()),
                      seconds=round(time.time() - started, 1))
    result['finished_at'] = _now()
    _wj(root / 'trials' / f'{mid}.json', result)
    return result


def retry_material(material_id: str, *, reason: str, hub=None) -> dict[str, Any]:
    """Rearm one reviewed inactive crawler, preserving history in the queue log.

    Ordinary ticks stop after an adapter exits, including partial scopes. Explicit
    maintenance can resume a recoverable failure without restarting all sources.
    The next tick retains site locks, byte caps, acceptance and concurrency rules.
    """
    if not reason.strip():
        raise ValueError('retry requires a maintenance reason')
    from .codehub import CodeHubSkillDep
    hub = hub or CodeHubSkillDep()
    root = queue_dir()
    with FileLock(str(root / 'tick.lock'), timeout=60):
        report = scan(hub, root)
        item = next((i for i in report['items'] if i['material_id'] == material_id), None)
        if not item or item['tier'] != 'config' or item['blocked']:
            raise ValueError('material is not an eligible resumable source')
        if item['live_pids']:
            raise ValueError('material already has a live process')
        state = _rj(root / 'state.json', {'materials': {}})
        st = state['materials'].setdefault(material_id, {})
        append_log(root, {'event': 'maintenance_retry', 'material_id': material_id,
                          'reason': reason, 'previous': dict(st)})
        st.update(running=False, adapter_done=False, failures=0, crawl_exits=0)
        _wj(root / 'state.json', state)
        return {'material_id': material_id, 'rearmed': True, 'reason': reason}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('command', choices=['dry-run', 'tick', 'state', 'trial', 'migrate-writers', 'retry'])
    p.add_argument('material_id', nargs='?')
    p.add_argument('--restart', action='store_true', help='migrate-writers: also restart current-resource writers')
    p.add_argument('--reason', default='', help='retry: reviewed cause and recovery action')
    args = p.parse_args(argv)
    if args.command == 'retry':
        out = retry_material(args.material_id, reason=args.reason)
    elif args.command == 'migrate-writers':
        out = migrate_writers(restart=args.restart)
    elif args.command == 'trial':
        out = run_trial(args.material_id)
    elif args.command == 'state':
        out = _rj(queue_dir() / 'state.json', {})
    else:
        out = tick(dry_run=args.command == 'dry-run')
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
