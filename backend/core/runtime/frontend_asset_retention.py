"""Keep immutable frontend assets reachable by tabs opened before deployment."""
from __future__ import annotations


def retain_frontend_assets(root_path: str, release_path: str, recent: int = 2) -> dict:
    """Keep assets in the current and recent deployment manifests.

    Each release starts as a hard-linked copy of the live release. Copying every old
    asset forward makes the asset directory grow with every deploy and never lets it
    shrink. The deployment manifest also includes emitted Workers omitted by Vite's
    module manifest. Fall back to Vite manifests for older releases, then all files
    when neither manifest is readable.
    """
    import json
    import os
    from pathlib import Path
    import shutil

    def manifest_assets(release: Path) -> set[str] | None:
        deployment = release / '.deploy-manifest.json'
        if deployment.is_file():
            try:
                files = json.loads(deployment.read_text(encoding='utf-8'))
                if isinstance(files, dict) and all(isinstance(value, str) for value in files.values()):
                    return {
                        base_asset_name(name[len('assets/'):]) for name in files
                        if name.startswith('assets/') and '..' not in Path(name).parts
                    }
            except (OSError, ValueError):
                pass
        path = release / '.vite' / 'manifest.json'
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        names: set[str] = set()
        for record in data.values():
            if not isinstance(record, dict):
                continue
            for key in ('file', 'css', 'assets'):
                values = record.get(key)
                for value in values if isinstance(values, list) else [values]:
                    if not isinstance(value, str) or not value:
                        continue
                    name = value.replace('\\', '/').lstrip('/')
                    if name.startswith('assets/'):
                        name = name[len('assets/'):]
                    if name and '..' not in Path(name).parts:
                        names.add(name)
        return names

    def variants(name: str) -> tuple[str, ...]:
        return name, name + '.gz', name + '.br'

    def base_asset_name(name: str) -> str:
        for suffix in ('.gz', '.br'):
            if name.endswith(suffix):
                return name[:-len(suffix)]
        return name

    root = Path(root_path).resolve(strict=True)
    releases = root / 'releases'
    target = Path(release_path).resolve(strict=True)
    if target.parent != releases or not target.is_dir():
        raise ValueError('Asset target must be a release inside the deployment root')

    count, size, pruned = 0, 0, 0
    retained_asset_names: set[str] = set()
    earlier = sorted(
        (item for item in releases.iterdir() if item != target and item.is_dir() and not item.is_symlink()),
        key=lambda item: item.stat().st_mtime_ns,
    )
    for previous in earlier[-recent:] if recent > 0 else []:
        for directory in ('assets', 'plugins/project-graph/assets', 'offline-library/assets'):
            old = previous / directory
            if not old.is_dir() or old.is_symlink():
                continue
            if directory == 'assets':
                names = manifest_assets(previous)
                sources = (
                    [old / variant for name in sorted(names) for variant in variants(name)]
                    if names is not None else list(old.rglob('*'))
                )
            else:
                sources = list(old.rglob('*'))
            for source in sources:
                if not source.is_file() or source.is_symlink() or not source.resolve().is_relative_to(previous):
                    continue
                relative_source = source.relative_to(old).as_posix()
                if directory == 'assets':
                    retained_asset_names.add(base_asset_name(relative_source))
                destination = target / directory / source.relative_to(old)
                if not destination.resolve().is_relative_to(target):
                    raise ValueError('Asset destination escapes the release')
                if destination.exists():
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(source, destination)
                except FileExistsError:
                    continue
                except OSError:
                    shutil.copy2(source, destination)
                count += 1
                size += source.stat().st_size

    current_assets = manifest_assets(target)
    assets_root = target / 'assets'
    if current_assets is not None and assets_root.is_dir():
        allowed = {variant for name in current_assets | retained_asset_names for variant in variants(name)}
        for source in assets_root.rglob('*'):
            if not source.is_file():
                continue
            relative = source.relative_to(assets_root).as_posix()
            if relative in allowed or base_asset_name(relative) in current_assets:
                continue
            source.unlink()
            pruned += 1

    return {
        'release': str(target),
        'retained_assets': count,
        'retained_bytes': size,
        'pruned_assets': pruned,
    }


def asset_retention_program(root: str, target: str) -> str:
    """Generate the identical tested implementation for the remote static host."""
    import inspect
    return inspect.getsource(retain_frontend_assets) + f'\nimport json\nprint(json.dumps(retain_frontend_assets({root!r}, {target!r})))\n'
