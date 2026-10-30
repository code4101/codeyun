"""SkillDep resume queue: carry partial first-round samples (CodeHub stage ``downloading``) on to the full source.

Candidates are the CodeHub '下载中' materials (``progress.stage == 'downloading'``). Tiers:
``config`` (a listing_crawl config exists: rerun it uncapped, it skips verified files), ``adapter`` (no
resumable crawler yet: Claude Code sonnet writes one once, then it runs mechanically), ``login`` (login /
purchase / captcha: never crawled, registered ``failed`` with the reason) and ``running`` (a live process
already owns it). A material's resumable command lives in ``<queue>/adapters/<id>.json`` (``{"argv": [...]}``).

Scheduling: one job per site at a time (site = ``site_guard.site_name``), different sites in parallel, at most
``concurrency`` (default 8, ``config.json``) mechanical jobs plus ``adapter_writers`` (default 2) sonnet writers.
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
    if (root / 'adapters' / f'{mid}.json').is_file():
        return 'config', 'resume adapter ready'
    if cfg := config_for(mid):
        return 'config', f'listing_crawl config {cfg.name}'
    if any(t in text for t in LOGIN_TEXTS):
        return 'login', f'首轮记录提示需登录/验证码：{text.strip()[:120]}'
    return 'adapter', 'no resumable crawler; sonnet writes adapter once'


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
        f"{adapter_file}，格式 {{\"argv\": [\"<python>\", \"-m\", ...]}}（python 用 sys.executable 等价的 "
        f"{sys.executable}，cwd 为仓库根），可先用极小上限跑通一页验证。")


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        import psutil
        return psutil.pid_exists(pid) and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except Exception:  # noqa: BLE001
        return False


def _resume_argv(item: dict[str, Any], root: Path, cap: int) -> list[str]:
    adapter = _rj(root / 'adapters' / f"{item['material_id']}.json", None)
    if adapter:
        return list(adapter['argv'])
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


def _spawn(argv: list[str], log: Path, stdin_file: Path | None = None) -> int:
    fh = log.open('a', encoding='utf-8')
    fh.write(f'\n== {_now()} {argv}\n')
    fh.flush()
    flags = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    env = {**os.environ, 'PYTHONIOENCODING': 'utf-8', 'PYTHONUNBUFFERED': '1'}
    return subprocess.Popen(argv, cwd=REPO_ROOT, stdout=fh, stderr=subprocess.STDOUT,
                            stdin=stdin_file.open('rb') if stdin_file else subprocess.DEVNULL,
                            creationflags=flags, env=env).pid


def tick(*, dry_run: bool = False, hub=None) -> dict[str, Any]:
    """Reap finished jobs, reconcile stale records, then fill free site slots up to the concurrency limits."""
    from .codehub import CodeHubSkillDep
    hub = hub or CodeHubSkillDep()
    root = queue_dir()
    cfg = load_config(root)
    with FileLock(str(root / 'tick.lock'), timeout=60):
        state = _rj(root / 'state.json', {'materials': {}})
        reaped = []
        for mid, st in state['materials'].items():
            if st.get('running') and not _alive(st.get('pid')):
                st['running'] = False
                st['finished_at'] = _now()
                if st.get('kind') == 'adapter' and not (root / 'adapters' / f'{mid}.json').is_file():
                    st['failures'] = st.get('failures', 0) + 1
                if st.get('kind') == 'crawl':
                    st['crawl_exits'] = st.get('crawl_exits', 0) + 1
                    st['adapter_done'] = bool(st.get('via_adapter'))
                reaped.append({'material_id': mid, 'kind': st.get('kind')})
        if not dry_run:
            _wj(root / 'state.json', state)
        report = scan(hub, root)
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
        busy_sites = {st.get('site') for st in running.values() if st.get('kind') == 'crawl'}
        busy_sites |= {it['site'] for it in report['items'] if it['tier'] == 'running'}
        crawls = sum(1 for st in running.values() if st.get('kind') == 'crawl')
        writers = sum(1 for st in running.values() if st.get('kind') == 'adapter')
        started = []
        for it in report['items']:
            mid, st = it['material_id'], state['materials'].setdefault(it['material_id'], {})
            if (st.get('running') or st.get('failures', 0) >= cfg['max_failures'] or it['blocked']
                    or it['have_bytes'] >= cfg['max_bytes']):
                continue
            has_adapter = (root / 'adapters' / f'{mid}.json').is_file()
            if it['tier'] == 'config' and st.get('adapter_done'):
                continue  # the adapter crawled all it reaches; stays partial with its scope.note
            if it['tier'] == 'config' and st.get('crawl_exits') and not has_adapter:
                it = {**it, 'tier': 'adapter', 'scope_note': f"{it['scope_note'] or ''}（现有 listing_crawl 配置已跑完仍未全量，需更完整的爬虫）"}
            if it['tier'] == 'config' and crawls < cfg['concurrency'] and it['site'] not in busy_sites:
                argv, kind, stdin_file = _resume_argv(it, root, cfg['max_bytes']), 'crawl', None
                crawls += 1
                busy_sites.add(it['site'])
            elif it['tier'] == 'adapter' and writers < cfg['adapter_writers']:
                # The prompt goes through stdin: claude.CMD on Windows cannot take a long multi-line argument.
                stdin_file = root / 'adapters' / f'{mid}.prompt.md'
                stdin_file.write_text(adapter_prompt(it, cfg['max_bytes'], root / 'adapters' / f'{mid}.json'), encoding='utf-8')
                argv, kind = [shutil.which('claude') or 'claude', '-p', '--model', 'sonnet', '--permission-mode', 'bypassPermissions'], 'adapter'
                writers += 1
            else:
                continue
            pid = _spawn(argv, root / 'logs' / f'{mid}.log', stdin_file)
            st.update(running=True, pid=pid, kind=kind, site=it['site'], started_at=_now(), via_adapter=has_adapter)
            started.append({'material_id': mid, 'name': it['name'], 'site': it['site'], 'kind': kind, 'pid': pid})
            _wj(root / 'state.json', state)
        _wj(root / 'state.json', state)
        entry = {'event': 'tick', 'reaped': reaped, 'reconciled': reconciled, 'login_failed': logins,
                 'started': started, 'running_crawls': crawls, 'running_writers': writers}
        append_log(root, entry)
        return {**summary, **entry}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('command', choices=['dry-run', 'tick', 'state'])
    args = p.parse_args(argv)
    if args.command == 'state':
        out = _rj(queue_dir() / 'state.json', {})
    else:
        out = tick(dry_run=args.command == 'dry-run')
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
