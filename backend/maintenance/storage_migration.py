"""Durable cross-volume storage migration: copy, verify, rebind, reclaim.

Sources are ordered from older to authoritative. Different versions sharing a
relative name are retained under _迁移保留/<drive>, never silently overwritten.
The reference service preserves IDs; old roots become compatibility junctions.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from sqlalchemy.exc import OperationalError

from backend.core.services.launcher import background_popen_kwargs
from backend.core.temp_paths import codeyun_temp_root
from backend.maintenance.storage_paths import relocate_storage_references, rewrite_storage_paths


class _MigrationContext:
    """A temporarily locked status database must not terminate a file copy.

    Cancellation and non-lock errors still propagate. The next heartbeat retries
    the normal public status write; a local fallback preserves current progress.
    """
    def __init__(self, context):
        self.context = context
        self.run_id = context.run_id

    def heartbeat(self, **progress):
        try:
            self.context.heartbeat(**progress)
        except OperationalError as exc:
            if 'database is locked' not in str(exc).lower():
                raise
            path = codeyun_temp_root('data-relocation', self.run_id) / 'heartbeat-fallback.json'
            path.write_text(json.dumps({'at': time.time(), **progress}, ensure_ascii=False), encoding='utf-8')


def validate_storage_group(group: dict) -> tuple[list[Path], Path]:
    sources, target = [Path(p).absolute() for p in group['sources']], Path(group['target']).absolute()
    for path in [*sources, target]:
        if path.parent.name.lower() != 'data' or not path.name.startswith('m'):
            raise ValueError('Storage migration is restricted to named datasets directly under a data directory')
        repository = Path(__file__).resolve().parents[2]
        if path.resolve().is_relative_to(repository) or repository.is_relative_to(path.resolve()) or (path / '.git').exists():
            raise ValueError('Repository migration is forbidden')
    if not sources or target in sources or len(set(sources)) != len(sources):
        raise ValueError('Distinct storage roots are required')
    return sources, target


def _files(root: Path):
    for base, dirs, files in os.walk(root):
        if '.git' in dirs or '.git' in files:
            raise ValueError(f'Embedded Git repository: {base}')
        if any((Path(base) / name).is_junction() for name in dirs):
            raise ValueError(f'Nested directory junction requires an explicit migration plan: {base}')
        for name in files:
            path = Path(base) / name
            if path.is_symlink():
                raise ValueError(f'Symbolic file link requires an explicit migration plan: {path}')
            yield path


def _same_content(left: Path, right: Path) -> bool:
    if left.stat().st_size != right.stat().st_size:
        return False
    with left.open('rb') as a, right.open('rb') as b:
        return hashlib.file_digest(a, 'sha256').digest() == hashlib.file_digest(b, 'sha256').digest()


def _copy_tree(context, source: Path, target: Path, log: Path) -> None:
    command = ['robocopy', str(source), str(target), '/E', '/COPY:DAT', '/DCOPY:DAT',
               '/J', '/XJ', '/R:1', '/W:1', '/NP', '/NFL', '/NDL', f'/LOG:{log}']
    process = subprocess.Popen(command, **background_popen_kwargs())
    try:
        while process.poll() is None:
            context.heartbeat(stage='copy', message=f'复制 {source} → {target}',
                              metadata={'source': str(source), 'target': str(target), 'log': str(log)})
            time.sleep(10)
        if process.returncode >= 8:
            raise RuntimeError(f'Copy failed ({process.returncode}); see {log}')
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=30)


def _replace_source_with_junction(source: Path, target: Path, script: Path) -> None:
    # The entire resolve/check/rename/junction/delete sequence stays in one
    # PowerShell process. No shell interpolation or computed recursive target.
    script.write_text(r'''param([string]$Source,[string]$Target)
$ErrorActionPreference='Stop'
$sourceItem=Get-Item -LiteralPath $Source -Force
$sourceFull=$sourceItem.FullName
$targetFull=(Get-Item -LiteralPath $Target -Force).FullName
if ($sourceItem.LinkType -eq 'Junction') { throw 'Source is already a junction' }
if ((Split-Path $sourceFull -Leaf) -notlike 'm*' -or (Split-Path (Split-Path $sourceFull -Parent) -Leaf) -ne 'data') { throw 'Unsafe source' }
if ($targetFull -eq $sourceFull -or (Test-Path -LiteralPath (Join-Path $sourceFull '.git'))) { throw 'Unsafe target' }
$backupFull=$sourceFull+'.migrated-'+[guid]::NewGuid().ToString('N')
if ((Split-Path $backupFull -Parent) -ne (Split-Path $sourceFull -Parent)) { throw 'Unsafe backup parent' }
Move-Item -LiteralPath $sourceFull -Destination $backupFull
try { New-Item -ItemType Junction -Path $sourceFull -Target $targetFull | Out-Null }
catch { Move-Item -LiteralPath $backupFull -Destination $sourceFull; throw }
$resolvedBackup=(Get-Item -LiteralPath $backupFull -Force).FullName
if ($resolvedBackup -ne $backupFull -or (Split-Path $resolvedBackup -Parent) -ne (Split-Path $sourceFull -Parent)) { throw 'Unsafe cleanup path' }
Remove-Item -LiteralPath $resolvedBackup -Recurse -Force
''', encoding='utf-8-sig')
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-File', str(script),
                    '-Source', str(source), '-Target', str(target)],
                   check=True, **background_popen_kwargs())


def run_storage_migration(context, payload: dict) -> dict:
    """Local Job handler; failure retains originals and a reference undo journal.

    Only the explicit reclaim option deletes verified source copies. The worker
    survives chat/backend restarts. Copy is restartable by submitting the same
    payload again; identity rebinding is idempotent.
    """
    context = _MigrationContext(context)
    from backend.db import engine
    reports = []
    evidence = codeyun_temp_root('data-relocation', context.run_id)
    for group in payload['groups']:
        sources, target = validate_storage_group(group)
        if all(source.is_junction() and source.resolve() == target.resolve() for source in sources):
            reports.append({'target': str(target), 'already_completed': True})
            continue
        mappings = {str(source): str(target) for source in sources}
        # Preserve older conflicts before the authoritative copy overwrites them.
        preserved = 0
        authoritative_conflicts = []
        authoritative = sources[-1]
        for source in sources[:-1]:
            for index, path in enumerate(_files(source)):
                other = authoritative / path.relative_to(source)
                if other.is_file() and not _same_content(path, other):
                    retained = target / '_迁移保留' / source.drive.rstrip(':') / path.relative_to(source)
                    retained.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, retained)
                    mappings[str(path)] = str(retained)
                    authoritative_conflicts.append((other, target / path.relative_to(source)))
                    preserved += 1
                if index % 100 == 0:
                    context.heartbeat(stage='compare', message=f'核对重名文件：{source}',
                                      metadata={'checked_files': index, 'preserved_versions': preserved})
        for source in sources:
            if source.is_junction():
                raise ValueError(f'Partially migrated sources require review: {source}')
            _copy_tree(context, source, target, evidence / f'{target.name}-{source.drive[0]}.log')
        # Equal size/timestamp does not prove equal contents. Robocopy may skip
        # exactly those conflicts, so explicitly publish the verified authority.
        for original, destination in authoritative_conflicts:
            shutil.copy2(original, destination)
        count = size = 0
        samples = []
        for source in sources:
            for path in _files(source):
                destination = Path(rewrite_storage_paths(str(path), mappings))
                original = path.stat()
                if not destination.is_file() or destination.stat().st_size != original.st_size:
                    raise RuntimeError(f'Verification failed: {path}')
                count += 1
                size += original.st_size
                if len(samples) < 3 and path.suffix.lower() in {'.mp4', '.mp3', '.jpg', '.png'}:
                    samples.append(destination)
                if count % 250 == 0:
                    context.heartbeat(stage='verify', message=f'核验 {target}',
                                      progress_current=count, metadata={'verified_bytes': size})
        context.heartbeat(stage='rebind', message=f'更新目录引用：{target}')
        result = relocate_storage_references(engine, mappings, apply=True,
                                             journal_path=evidence / f'{target.name}-undo.json')
        # Archive cursors contain absolute paths; browser profiles are opaque and
        # left intact. History/evidence files outside these live states stay history.
        for path in (target / '_下载辅助').glob('*.json'):
            value = json.loads(path.read_text(encoding='utf-8-sig'))
            changed = rewrite_storage_paths(value, mappings)
            if changed != value:
                shutil.copy2(path, evidence / f'{target.name}-{path.name}')
                temporary = path.with_suffix('.migration.tmp')
                temporary.write_text(json.dumps(changed, ensure_ascii=False, indent=2), encoding='utf-8')
                os.replace(temporary, path)
        from backend.core.fanxiu.catalog.guide_video_download_state import load_guide_video_download_snapshot, save_guide_video_download_snapshot
        from backend.core.fanxiu.catalog.guide_video_research import load_guide_video_research_snapshot, save_guide_video_research_snapshot
        for load, save in [(load_guide_video_download_snapshot, save_guide_video_download_snapshot),
                           (load_guide_video_research_snapshot, save_guide_video_research_snapshot)]:
            value = load()
            changed = rewrite_storage_paths(value, mappings)
            if changed != value:
                save(changed)
        # Check the real serving endpoint before reclaiming any source bytes.
        from urllib.request import Request, urlopen
        from urllib.parse import urlencode
        from backend.core.access.auth import create_local_owner_session
        owner = create_local_owner_session(username=payload.get('local_owner_username'), expires_minutes=5)
        headers = {'Authorization': 'Bearer ' + owner['access_token']}
        with urlopen(Request('http://127.0.0.1:8000/api/devices/', headers=headers), timeout=30) as response:
            entries = json.load(response)
        local = next(entry for entry in entries if entry.get('mode') == 'local')
        for path in samples:
            request = Request(f"http://127.0.0.1:8000/api/device-entries/{local['id']}/files/content?"
                              + urlencode({'absolute_path': str(path)}),
                              headers={**headers, 'Range': 'bytes=0-31'})
            with urlopen(request, timeout=30) as response:
                if not response.read(32):
                    raise RuntimeError(f'Empty media response: {path}')
        if payload.get('reclaim_sources'):
            for source in sources:
                context.heartbeat(stage='reclaim', message=f'释放原目录空间：{source}')
                _replace_source_with_junction(source, target, evidence / 'reclaim.ps1')
        remaining = relocate_storage_references(engine, mappings)
        if remaining['rows']:
            raise RuntimeError(f'References were changed concurrently: {remaining}')
        reports.append({'target': str(target), 'verified_files': count, 'verified_bytes': size,
                        'preserved_versions': preserved, 'references': result, 'media_endpoint_verified': True})
        (evidence / 'report.json').write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding='utf-8')
    if payload.get('restart_backend', True):
        from backend.core.services.dev_supervisor_control import request_backend_restart
        request_backend_restart(source='storage-migration')
    return {'groups': reports, 'evidence': str(evidence)}
