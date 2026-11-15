"""Keep only current and previous frontend assets, without recursive inheritance."""
from __future__ import annotations

from backend.core.runtime.frontend_asset_inventory import frontend_asset_closure


def retain_frontend_assets(root_path: str, release_path: str, recent: int = 1, *, dry_run: bool = False) -> dict:
    """Retain one previous build's own inventory, then prune inherited leftovers.

    Build/deployment manifests describe only the producing build. Compatibility
    copies never enter those manifests, so they cannot propagate indefinitely.
    Legacy plugins are migrated by tracing both HTML entries, including lazy chunks.
    """
    import json
    import os
    from pathlib import Path
    import shutil

    def variants(name):
        return name, name + '.gz', name + '.br'

    def base(name):
        return name[:-3] if name.endswith(('.gz', '.br')) else name

    def read_manifest(path):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
                return data
        except (OSError, ValueError):
            pass
        return None

    def own_assets(release, directory):
        folder = release / directory
        if not folder.is_dir() or folder.is_symlink():
            return set()
        if directory == 'plugins/project-graph/assets':
            plugin = folder.parent
            data = read_manifest(plugin / '.build-manifest.json')
            if data is not None:
                return {base(name[len('assets/'):]) for name in data if name.startswith('assets/')}
            entries = [name for name in ('embed.html', 'plate.html') if (plugin / name).is_file()]
            if entries:
                return {name[len('assets/'):] for name in frontend_asset_closure(str(plugin), entries)}
        if directory == 'assets':
            data = read_manifest(release / '.deploy-manifest.json')
            if data is not None:
                return {base(name[len('assets/'):]) for name in data if name.startswith('assets/')}
            manifest = release / '.vite/manifest.json'
            if manifest.is_file():
                names = set()
                for record in json.loads(manifest.read_text(encoding='utf-8')).values():
                    for key in ('file', 'css', 'assets'):
                        value = record.get(key)
                        for name in value if isinstance(value, list) else [value]:
                            if isinstance(name, str):
                                names.add(base(name.removeprefix('assets/')))
                return names
        if directory == 'offline-library/assets' and (folder.parent / 'index.html').is_file():
            return {name[len('assets/'):] for name in frontend_asset_closure(str(folder.parent), ['index.html'])}
        return {base(p.relative_to(folder).as_posix()) for p in folder.rglob('*') if p.is_file() and not p.is_symlink()}

    root = Path(root_path).resolve(strict=True)
    releases = root / 'releases'
    target = Path(release_path).resolve(strict=True)
    if target.parent != releases or not target.is_dir() or releases.is_symlink():
        raise ValueError('Asset target must be a release inside the deployment root')
    # Release IDs are timestamps; repair operations change directory mtimes.
    earlier = sorted(p for p in releases.iterdir()
                     if p != target and p.name < target.name and p.is_dir() and not p.is_symlink())
    previous = earlier[-min(1, max(0, recent)):] if recent > 0 else []
    count, size, pruned, pruned_bytes = 0, 0, 0, 0
    for directory in ('assets', 'plugins/project-graph/assets', 'offline-library/assets'):
        own = own_assets(target, directory)
        allowed = {variant for name in own for variant in variants(name)}
        for old in previous:
            for name in own_assets(old, directory):
                for variant in variants(name):
                    source, destination = old / directory / variant, target / directory / variant
                    if not source.resolve().is_relative_to(old) or not destination.resolve().is_relative_to(target):
                        raise ValueError('Asset path escapes release')
                    if not source.is_file() or source.is_symlink():
                        continue
                    allowed.add(variant)
                    if destination.exists():
                        continue
                    count += 1
                    size += source.stat().st_size
                    if not dry_run:
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        try:
                            os.link(source, destination)
                        except OSError:
                            shutil.copy2(source, destination)
        folder = target / directory
        if folder.is_symlink():
            raise ValueError('Asset directory is a link')
        for path in folder.rglob('*'):
            if not path.is_file():
                continue
            if path.is_symlink() or not path.resolve().is_relative_to(target):
                raise ValueError('Asset path escapes release')
            if path.relative_to(folder).as_posix() not in allowed:
                pruned += 1
                pruned_bytes += path.stat().st_size
                if not dry_run:
                    path.unlink()
    return {'release': str(target), 'retained_assets': count, 'retained_bytes': size,
            'pruned_assets': pruned, 'pruned_bytes': pruned_bytes, 'dry_run': dry_run}


def prune_frontend_releases(root_path: str, current_path: str, *, dry_run: bool = False) -> dict:
    """Keep exactly current and its newest predecessor; reject links and repositories."""
    from pathlib import Path
    import shutil
    root = Path(root_path).resolve(strict=True)
    releases = root / 'releases'
    current = Path(current_path).resolve(strict=True)
    if current.parent != releases or releases.is_symlink():
        raise ValueError('Current release must be inside deployment releases')
    directories = sorted(p for p in releases.iterdir() if p.is_dir() and not p.is_symlink())
    previous = [p for p in directories if p.name < current.name][-1:]
    keep = {current, *previous}
    obsolete = [p for p in directories if p not in keep]
    for path in obsolete:
        if path.resolve().parent != releases or any(p.name == '.git' or p.is_symlink() for p in path.rglob('*')):
            raise ValueError(f'Unsafe release cleanup target: {path}')
    size = sum(p.stat().st_size for path in obsolete for p in path.rglob('*') if p.is_file())
    if not dry_run:
        for path in obsolete:
            shutil.rmtree(path)
    return {'kept_releases': [str(p) for p in sorted(keep)], 'removed_releases': [str(p) for p in obsolete],
            'removed_logical_bytes': size, 'dry_run': dry_run}


def asset_retention_program(root: str, target: str, *, dry_run: bool = False, prune_releases: bool = False) -> str:
    """Ship the identical tested inventory/retention implementation to the static host."""
    import inspect
    program = '\n\n'.join(inspect.getsource(fn) for fn in
                            (frontend_asset_closure, retain_frontend_assets, prune_frontend_releases))
    program += '\nimport json\n'
    if prune_releases:
        program += (
            'import subprocess\n'
            'from pathlib import Path\n'
            f'target = Path({target!r}).resolve(strict=True)\n'
            'allocated_before = int(subprocess.check_output(["du", "-s", "-B1", str(target.parent)]).split()[0])\n'
            'previous = sorted(p for p in target.parent.iterdir() if p.is_dir() and not p.is_symlink() and p.name < target.name)[-1:]\n'
            f'previous_results = [retain_frontend_assets({root!r}, str(p), recent=0, dry_run={dry_run!r}) for p in previous]\n')
    program += f'result = retain_frontend_assets({root!r}, {target!r}, dry_run={dry_run!r})\n'
    if prune_releases:
        program += 'result["previous_cleanup"] = previous_results\n'
        program += f'result["releases"] = prune_frontend_releases({root!r}, {target!r}, dry_run={dry_run!r})\n'
        program += ('result["allocated_bytes_before"] = allocated_before\n'
                    'result["allocated_bytes_after"] = int(subprocess.check_output(["du", "-s", "-B1", str(target.parent)]).split()[0])\n')
    return program + 'print(json.dumps(result))\n'
