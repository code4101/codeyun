"""SkillDep auto-finalize queue: pick downloaded-but-unfinalized materials from CodeHub and dispatch one per tick.

Tiers: ``script`` (dedicated finalizer), ``api`` (fixed native-document workflow + direct content API).
No agent is launched. Unknown formats require a dedicated extractor; failure never upgrades to another paid provider. At most one heavy
job runs at a time; a material failing 3 times becomes ``needs_attention`` and is never retried automatically.
State and the JSONL queue log live under ``<data_dir>/skilldep-auto-finalize``.

CLI: ``uv run python -m backend.core.skilldep_materials.auto_finalize_queue dry-run``
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout

MAX_FAILURES = 3
REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = Path(__file__).with_name('configs')
# Dedicated finalizer modules by material id (python -m backend.core.skilldep_materials.<module>).
FINALIZERS: dict[str, str] = {
    'sd-eb83d93fe1ea': 'biligame_wiki_finalizer', 'sd-6a51ab343040': 'biligame_wiki_finalizer',
    'sd-d2698ea4cc3e': 'biligame_wiki_finalizer', 'sd-87bb50b0166b': 'nmpa_warning_finalizer',
    'sd-b05c6a963661': 'nppa_finalizer', 'sd-8858f4aff1df': 'mathdial_finalizer',
    'sd-98717f83a58b': 'msom_jd_finalizer', 'sd-7c801abe5389': 'nbs_indicators_finalizer',
    'sd-ffb089ebc29a': 'safe_finalizer',
}
PAGE_SUFFIXES = ('.html', '.htm', '.md', '.json', '.jsonl', '.txt')
ARCHIVE_SUFFIXES = ('.zip', '.rar', '.7z', '.tar', '.gz', '.tgz', '.bz2', '.xz')
FILE_PACK_TYPES = ('数据集', '源码', '压缩包', '文件包', '模型')
# Command-line markers of finalize chains that already own materials; the queue yields while any runs.
BUSY_MARKERS = ('md-v2-20261029', 'md-v3-20261029', 'chain.ps1', 'finish.py', '_finalizer', 'skilldep_materials.public_docs',
                'skilldep_materials.finalize', 'auto_finalize_queue run-one')


def queue_dir() -> Path:
    from backend.core.settings import get_settings
    path = get_settings().data_dir / 'skilldep-auto-finalize'
    path.mkdir(parents=True, exist_ok=True)
    return path


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec='seconds')


def load_state(root: Path) -> dict[str, Any]:
    path = root / 'state.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'materials': {}}


def save_state(root: Path, state: dict[str, Any]) -> None:
    tmp = root / 'state.json.tmp'
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(root / 'state.json')


def migrate_to_api() -> dict[str, Any]:
    """Give the fixed API workflow its own retry budget; preserve agent history."""
    root = queue_dir()
    with FileLock(str(root / 'heavy.lock'), timeout=0):
        state = load_state(root)
        changed = []
        for mid, rec in state['materials'].items():
            if rec.get('last_tier') not in ('openai', 'ds', 'sonnet'):
                continue
            rec['legacy_agent_result'] = dict(rec)
            rec.update(failures=0, needs_attention=False, last_tier='api')
            rec.pop('attention_reported', None)
            changed.append(mid)
        save_state(root, state)
        append_log(root, {'event': 'api_migration', 'materials': changed})
        return {'migrated': changed, 'transport': 'api'}


def append_log(root: Path, entry: dict[str, Any]) -> None:
    with (root / 'queue.jsonl').open('a', encoding='utf-8') as fh:
        fh.write(json.dumps({'at': _now(), **entry}, ensure_ascii=False) + '\n')


def local_file_kind(local_dir: str | None) -> str:
    """``archive`` / ``raw_files`` / ``pages`` / ``missing`` from what is actually on disk under ``local_dir``."""
    if not local_dir or not Path(local_dir).is_dir():
        return 'missing'
    archives = raw = pages = 0
    for i, path in enumerate(Path(local_dir).rglob('*')):
        if i > 5000:
            break
        if not path.is_file() or path.name in ('manifest.json', '说明.md'):
            continue
        name = path.name.lower()
        if name.endswith(ARCHIVE_SUFFIXES):
            archives += 1
        elif name.endswith(PAGE_SUFFIXES):
            pages += 1
        else:
            raw += 1
    if archives:
        return 'archive'
    if raw and not pages:
        return 'raw_files'
    return 'pages' if pages else 'missing'


def classify(material: dict[str, Any], file_kind: str = 'missing') -> tuple[str, str]:
    """Return ``(tier, reason)`` for one material."""
    mid = material['id']
    if mid in FINALIZERS:
        return 'script', f'finalizer {FINALIZERS[mid]}'
    if any(p.name.startswith(mid) for p in CONFIG_DIR.glob('*.json')):
        return 'api', 'listing_crawl config exists'
    if file_kind in ('archive', 'raw_files'):
        return 'api', f'native document workflow ({file_kind}); unsupported formats require dedicated extractor'
    url = str(material.get('url') or '').lower().split('?')[0]
    if file_kind == 'missing' and (url.endswith(ARCHIVE_SUFFIXES) or str(material.get('type') or '') in FILE_PACK_TYPES):
        return 'api', 'file package by url/type (local dir not inspected: missing)'
    return 'api', f'fixed native-document workflow (local: {file_kind})'


def candidates(progress: dict[str, dict[str, Any]], materials: dict[str, dict[str, Any]], accepted: set[str],
               state: dict[str, Any], local_dirs: dict[str, str] | None = None,
               busy_ids: set[str] = frozenset()) -> list[dict[str, Any]]:
    """CodeHub page '待整理': ``stage == 'organize'``, minus accepted and materials an existing chain is running."""
    local_dirs = local_dirs or {}
    out = []
    for mid, prog in progress.items():
        if prog.get('stage') != 'organize' or mid in accepted or mid in busy_ids:
            continue
        rec = state['materials'].get(mid, {})
        m = materials.get(mid, {'id': mid})
        # Disk inspection only matters when no finalizer/config already decides the tier.
        kind = 'n/a' if classify(m)[0] == 'script' or classify(m)[1].startswith('listing_crawl')             else local_file_kind(local_dirs.get(mid))
        tier, reason = classify(m, kind)
        out.append({'material_id': mid, 'name': m.get('name'), 'tier': tier, 'reason': reason,
                    'local_dir': local_dirs.get(mid), 'priority': m.get('priority'),
                    'failures': rec.get('failures', 0), 'organize_error': prog.get('organize_error'),
                    'needs_attention': rec.get('failures', 0) >= MAX_FAILURES})
    out.sort(key=lambda c: (c['needs_attention'], -(c['priority'] or 0)))
    return out


def busy_processes() -> list[str]:
    try:
        import psutil
    except ImportError:
        return []
    hits = []
    for proc in psutil.process_iter(['pid', 'cmdline']):
        argv = proc.info.get('cmdline') or []
        exe = Path(argv[0]).name.lower() if argv else ''
        if not exe.startswith(('python', 'uv', 'powershell', 'pwsh')):
            continue
        cmd = ' '.join(argv)
        if any(marker in cmd for marker in BUSY_MARKERS) and 'dry-run' not in cmd:
            hits.append(f"{proc.info['pid']}: {cmd[:160]}")
    return hits


def scan(hub=None) -> dict[str, Any]:
    from .codehub import CodeHubSkillDep
    hub = hub or CodeHubSkillDep()
    progress = hub.progress()
    materials = {m['id']: m for m in hub.materials()}
    local_dirs = {i['material_id']: i.get('desired_local_dir') for i in hub.storage_layout().get('items', [])}
    busy = busy_processes()
    busy_ids = {mid for mid in progress if any(mid in line for line in busy)}
    state = load_state(queue_dir())
    items = candidates(progress, materials, set(hub.accepted()), state, local_dirs, busy_ids)
    return {'scanned_at': _now(), 'count': len(items), 'items': items, 'busy': busy,
            'skipped_running': sorted(i for i in busy_ids if progress[i].get('stage') == 'organize')}


def append_note(local_dir: str | None, line: str) -> bool:
    """Append one record to 说明.md *before* write_package, so packaging carries it into the manifest.

    A package that already has a root ``manifest.json`` is never touched (False); results after the run
    only go to the queue log and CodeHub."""
    if not local_dir or not Path(local_dir).is_dir() or (Path(local_dir) / 'manifest.json').exists():
        return False
    with (Path(local_dir) / '说明.md').open('a', encoding='utf-8') as fh:
        fh.write(f'\n- {line}\n')
    return True


def mark_needs_attention(hub, material_id: str, reason: str) -> dict[str, Any]:
    """Make the stuck material visible on CodeHub; a later ``finalized`` PUT overwrites it."""
    return hub.put_finalization(material_id, 'local', {'status': 'failed', 'error': f'needs_attention：{reason}'[:500]})


def is_registered(hub, material_id: str) -> bool:
    """Read back CodeHub: progress ``organized`` or a ``finalized`` finalization of this material."""
    try:
        if (hub.progress().get(material_id) or {}).get('organized') is True:
            return True
        return any(i.get('material_id') == material_id and i.get('status') == 'finalized'
                   for i in hub.finalizations().get('items', []))
    except Exception:  # read-back failure is not proof of registration
        return False


def _prompt(item: dict[str, Any]) -> str:
    return (f"SkillDep 自动整理队列：整理素材 {item['material_id']}（{item['name']}），分档 {item['tier']}："
            f"{item['reason']}。只负责清洗打包：按仓库 backend/core/skilldep_materials 现有流程把成品用 write_package"
            f" 以 status='finalized' 写到 {item.get('local_dir')}（根目录 manifest.json），去掉密码说明与加密压缩包。"
            "不要调用 put_finalization 或任何 CodeHub 登记接口：模型结束后由队列代码机械执行 verify_package → "
            "password_problems → put_finalization 并读回。accepted 素材不得改动。处理记录由队列写入说明.md。"
            "无法自动完成时说明原因并以非零退出。")


def mechanical_register(hub, item: dict[str, Any]) -> dict[str, Any]:
    """After a model run: verify_package → password_problems → put_finalization with field-by-field read-back."""
    from .finalize import password_problems, verify_package
    from .md_package import register
    target = Path(item['local_dir']) if item.get('local_dir') else None
    if not target or not (target / 'manifest.json').is_file():
        return {'ok': False, 'step': 'package', 'reason': f'成品目录无 manifest.json：{target}'}
    check = verify_package(target)
    if check['status'] != 'verified':
        return {'ok': False, 'step': 'verify_package', 'reason': f"{check.get('reason')} {check.get('bad', [])[:5]}"}
    if check.get('package_status') != 'finalized':
        return {'ok': False, 'step': 'verify_package', 'reason': f"manifest status={check.get('package_status')}"}
    rels = [p.relative_to(target).as_posix() for p in target.rglob('*') if p.is_file()]
    if problems := password_problems(target, rels):
        return {'ok': False, 'step': 'password_problems', 'reason': '；'.join(problems[:5])}
    try:
        res = register(hub, item['material_id'], target, f"自动整理队列（{item['tier']}）清洗打包，队列代码登记")
    except Exception as exc:  # noqa: BLE001 - a failed PUT / read-back is a failed attempt, not a crash
        return {'ok': False, 'step': 'put_finalization', 'reason': f'{type(exc).__name__}: {exc}'[:300]}
    if not res['ack']:
        return {'ok': False, 'step': 'read_back', 'reason': f"读回不一致：{res['mismatch']}"}
    return {'ok': True, 'step': 'read_back'}


def success_rate(root: Path, hours: int = 24) -> dict[str, Any]:
    """Model-tier ``processed`` outcomes in the last ``hours`` from the queue log (current entry included)."""
    since = dt.datetime.now().astimezone() - dt.timedelta(hours=hours)
    total = ok = 0
    path = root / 'queue.jsonl'
    for line in (path.read_text(encoding='utf-8').splitlines() if path.is_file() else []):
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get('event') != 'processed' or e.get('tier') == 'script' or dt.datetime.fromisoformat(e['at']) < since:
            continue
        total += 1
        ok += bool(e.get('ok'))
    return {'hours': hours, 'total': total, 'ok': ok, 'rate': round(ok / total, 3) if total else None}


def model_tier(failures: int) -> str:
    """Retries retain the configured resource; MAX_FAILURES bounds execution."""
    return 'api'


def build_command(item: dict[str, Any], prompt_file: Path) -> list[str]:
    if item['tier'] == 'script':
        module = FINALIZERS[item['material_id']]
        extra = ['--material', item['material_id'], '--build'] if module == 'biligame_wiki_finalizer' else []
        return [sys.executable, '-m', f'backend.core.skilldep_materials.{module}', *extra, '--register']
    if item['tier'] != 'api':
        raise ValueError('SkillDep finalizers require script or direct API transport')
    if not item.get('local_dir'):
        raise ValueError('Missing package directory')
    return [sys.executable, '-m', 'backend.core.skilldep_materials.api_finalize',
            item['material_id'], '--target', item['local_dir']]



def run_one(*, dry_run: bool = False, hub=None) -> dict[str, Any]:
    """One tick: scan, then process the top eligible material unless another finalize chain is running."""
    from .codehub import CodeHubSkillDep
    root = queue_dir()
    hub = hub or CodeHubSkillDep()
    report = scan(hub)
    eligible = [c for c in report['items'] if not c['needs_attention']]
    if dry_run:
        return {**report, 'dry_run': True, 'next': eligible[0] if eligible else None}
    if report['busy']:
        append_log(root, {'event': 'skipped_busy', 'busy': report['busy']})
        return {**report, 'skipped': 'busy'}
    lock = FileLock(str(root / 'heavy.lock'))
    try:
        lock.acquire(timeout=0)
    except Timeout:
        return {**report, 'skipped': 'heavy lock held'}
    try:
        if not eligible:
            return {**report, 'processed': None}
        item = eligible[0]
        if item['tier'] == 'api':
            failures = load_state(root)['materials'].get(item['material_id'], {}).get('failures', 0)
            item = {**item, 'tier': model_tier(failures)}
        prompt_file = root / f"prompt-{item['material_id']}.md"
        noted = append_note(item.get('local_dir'),
                            f"{_now()} 自动整理队列开始处理：档位 {item['tier']}（{item['reason']}）；耗时与结果见队列日志")
        started = time.monotonic()
        command = build_command(item, prompt_file)
        try:
            proc = subprocess.run(command, cwd=REPO_ROOT, capture_output=True,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                                  text=True, encoding='utf-8', errors='replace', timeout=4 * 3600,
                                  env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        except (OSError, subprocess.TimeoutExpired) as exc:
            # A launch failure must consume the same bounded attempt as a model
            # failure, otherwise scheduler retries never reach needs_attention.
            proc = subprocess.CompletedProcess(command, 1, '', f'{type(exc).__name__}: execution failed')
        elapsed = round(time.monotonic() - started, 1)
        state = load_state(root)
        rec = state['materials'].setdefault(item['material_id'], {'failures': 0})
        if proc.returncode == 75:
            rec.update(last_tier=item['tier'], last_at=_now(), deferred=True)
            save_state(root, state)
            entry = {'event': 'deferred', 'material_id': item['material_id'], 'reason': proc.stdout[-500:]}
            append_log(root, entry)
            return {**report, 'processed': entry}
        rec.pop('deferred', None)
        exited_ok = proc.returncode == 0
        if item['tier'] == 'script':  # dedicated finalizers register themselves (--register)
            reg = {'ok': exited_ok and is_registered(hub, item['material_id']), 'step': 'script'}
        else:
            reg = mechanical_register(hub, item) if exited_ok else {'ok': False, 'step': 'api_finalize', 'reason': '固定整理流程非零退出'}
        registered = reg['ok']
        ok = exited_ok and registered
        rec.update(last_tier=item['tier'], last_at=_now(), last_seconds=elapsed, last_ok=ok)
        if not ok:
            rec['failures'] = rec.get('failures', 0) + 1
            rec['needs_attention'] = rec['failures'] >= MAX_FAILURES
        if rec.get('needs_attention') and not rec.get('attention_reported'):
            tail = (proc.stderr or proc.stdout or '').strip().splitlines()[-1:] or ['无输出']
            mark_needs_attention(hub, item['material_id'], f"自动整理（{item['tier']}）连续失败 {rec['failures']} 次：{tail[0][:200]}")
            rec['attention_reported'] = True
        save_state(root, state)
        entry = {'note_appended': noted, 'exit_ok': exited_ok, 'registered': registered,
                 'register_step': reg['step'],
                 **({'error': f"未登记（{reg['step']}）：{reg.get('reason')}"} if exited_ok and not registered else {}),
                 'event': 'processed', 'material_id': item['material_id'], 'tier': item['tier'],
                 'seconds': elapsed, 'ok': ok, 'failures': rec['failures'], 'tail': proc.stdout[-800:] + proc.stderr[-800:]}
        append_log(root, entry)
        rate = success_rate(root)
        append_log(root, {'event': 'success_rate', **rate})
        return {**report, 'processed': entry, 'success_rate': rate}
    finally:
        lock.release()


def retry_material(material_id: str, *, reason: str, hub=None) -> dict[str, Any]:
    """Rearm one failed organizer after maintenance, preserving its prior result.

    Current organize candidates only; accepted packages and active chains are
    excluded. The new attempt retains the normal API budget and failure limit.
    """
    if not reason.strip():
        raise ValueError('retry requires a maintenance reason')
    root = queue_dir()
    with FileLock(str(root / 'heavy.lock'), timeout=0):
        report = scan(hub)
        if report['busy']:
            raise ValueError('finalize chain already running')
        if not any(i['material_id'] == material_id for i in report['items']):
            raise ValueError('material is not an organize candidate')
        state = load_state(root)
        rec = state['materials'].setdefault(material_id, {})
        append_log(root, {'event': 'maintenance_retry', 'material_id': material_id,
                          'reason': reason, 'previous': dict(rec)})
        rec.update(failures=0, needs_attention=False)
        rec.pop('attention_reported', None)
        save_state(root, state)
        return {'material_id': material_id, 'rearmed': True, 'reason': reason}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('command', choices=['dry-run', 'run-one', 'state', 'migrate-api', 'retry'])
    p.add_argument('material_id', nargs='?')
    p.add_argument('--reason', default='', help='retry: reviewed cause and recovery action')
    args = p.parse_args(argv)
    if args.command == 'retry':
        out = retry_material(args.material_id, reason=args.reason)
    elif args.command == 'migrate-api':
        out = migrate_to_api()
    elif args.command == 'state':
        out = load_state(queue_dir())
    else:
        out = run_one(dry_run=args.command == 'dry-run')
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
