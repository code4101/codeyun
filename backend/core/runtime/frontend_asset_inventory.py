"""Current build inventories; historical assets are never build inputs."""
from __future__ import annotations

from pathlib import Path


def frontend_asset_closure(root_path: str, entries: list[str]) -> set[str]:
    """Conservative transitive inventory, including lazy imports, workers and CSS URLs.

    Used to migrate older plugin builds without an emitted manifest. Matching all
    existing filename tokens also covers Vite's preload arrays and optional features.
    Bounded tokens avoid quadratic scans of embedded base64 data.
    """
    import re
    from pathlib import Path
    root = Path(root_path).resolve(strict=True)
    files = {}
    for path in (root / 'assets').rglob('*'):
        if path.is_file() and not path.is_symlink() and path.suffix not in {'.gz', '.br'}:
            if not path.resolve().is_relative_to(root):
                raise ValueError('Asset escapes build root')
            files.setdefault(path.name, []).append(path.relative_to(root).as_posix())
    token = re.compile(r'(?<![A-Za-z0-9_.-])([A-Za-z0-9_.-]{1,200}\.[A-Za-z0-9]{1,10})(?![A-Za-z0-9_.-])')
    found, pending = set(), list(entries)
    while pending:
        name = pending.pop()
        path = root / name
        if not path.resolve().is_relative_to(root) or path.is_symlink():
            raise ValueError('Entry escapes build root')
        if not path.is_file():
            raise ValueError(f'Missing build entry: {name}')
        if path.suffix not in {'.html', '.js', '.mjs', '.css', '.json'}:
            continue
        for basename in set(token.findall(path.read_text(encoding='utf-8', errors='replace'))):
            for relative in files.get(basename, []):
                if relative not in found:
                    found.add(relative)
                    pending.append(relative)
    return found


def synchronize_frontend_plugin(build_dir: Path, output: Path, *, dry_run: bool = False) -> dict:
    """Mirror one verified plugin build, preserving its license/source downloads.

    Obsolete generated files are removed, rather than merged into every future build.
    Windows file deletion goes through the reviewed PowerShell cleanup provider.
    """
    import hashlib
    import json
    import shutil
    import tempfile
    import os
    from backend.core.services.launcher import run_quiet
    from backend.core.settings import ROOT_DIR
    from backend.core.temp_paths import codeyun_temp_root

    build_dir, output = build_dir.resolve(strict=True), output.resolve(strict=True)
    if build_dir == output or build_dir.is_relative_to(output) or output.is_relative_to(build_dir):
        raise ValueError('Build and published output must be separate directories')
    if not all((build_dir / name).is_file() for name in ('embed.html', 'plate.html')):
        raise ValueError('Incomplete project-graph build')
    wanted = {}
    for source in build_dir.rglob('*'):
        if source.is_symlink():
            raise ValueError('Plugin build contains a link')
        if source.is_file():
            wanted[source.relative_to(build_dir).as_posix()] = source
    protected = {'LICENSE.txt', 'icon.png', 'source.zip', 'upstream.json', '.build-manifest.json'}
    obsolete = [p for p in output.rglob('*') if p.is_file()
                and p.relative_to(output).as_posix() not in wanted
                and p.relative_to(output).as_posix() not in protected]
    result = {'removed_files': len(obsolete), 'removed_bytes': sum(p.stat().st_size for p in obsolete)}
    if dry_run:
        return result
    # Copy first; a failed copy never removes the old entry's dependencies.
    for name, source in wanted.items():
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file() or target.read_bytes() != source.read_bytes():
            shutil.copy2(source, target)
    if obsolete:
        if os.name == 'nt':
            with tempfile.TemporaryDirectory(dir=codeyun_temp_root('frontend-maintenance')) as temporary:
                plan = Path(temporary) / 'prune.json'
                plan.write_text(json.dumps({'root': str(output), 'files': [str(p) for p in obsolete]}), encoding='utf-8')
                run_quiet(['powershell.exe', '-NoProfile', '-NonInteractive', '-File',
                           str(ROOT_DIR / 'scripts/deploy/prune_frontend_artifacts.ps1'), '-Plan', str(plan), '-Apply'],
                          check=True, capture_output=True)
        else:
            for path in obsolete:
                if path.is_symlink() or not path.resolve().is_relative_to(output):
                    raise ValueError('Obsolete plugin file escapes output')
                path.unlink()
    manifest = {name: hashlib.sha256(source.read_bytes()).hexdigest() for name, source in wanted.items()}
    (output / '.build-manifest.json').write_text(json.dumps(manifest, sort_keys=True), encoding='utf-8')
    return result
