"""Incremental public frontend releases: only files whose content changed travel.

A release carries `.deploy-manifest.json` ({relative path: sha256}). The next deploy reads the
live release's manifest, uploads a small zip of changed files plus the list of removed ones, and
the static host builds the new release from the live one by hard links before applying it.
Any doubt (no manifest, unreadable, verification mismatch) falls back to the whole archive.
"""
from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

MANIFEST = '.deploy-manifest.json'
REMOVED = '.deploy-removed.json'


def dist_manifest(dist_dir: Path, cache_path: Path | None = None) -> dict[str, str]:
    """{relative path: sha256}. With `cache_path`, a file whose size and mtime are unchanged
    reuses its cached digest (only new or touched files are hashed)."""
    cache: dict = {}
    if cache_path is not None:
        try:
            cache = json.loads(cache_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            cache = {}
    manifest, fresh = {}, {}
    for path in sorted(dist_dir.rglob('*')):
        if path.is_file():
            name = path.relative_to(dist_dir).as_posix()
            if name in (MANIFEST, REMOVED):
                continue
            stat = path.stat()
            key = [stat.st_size, stat.st_mtime_ns]
            known = cache.get(name)
            digest = known[2] if isinstance(known, list) and len(known) == 3 and known[:2] == key else hashlib.sha256(path.read_bytes()).hexdigest()
            manifest[name] = digest
            fresh[name] = [*key, digest]
    if cache_path is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(fresh), encoding='utf-8')
    return manifest


GZIP_SUFFIXES = {'.js', '.mjs', '.css', '.json', '.svg', '.wasm', '.html', '.map', '.txt', '.xml'}


def available_deployment_manifest(root_path: str) -> dict[str, str]:
    """Read the deployed inventory, excluding files lost after publication.

    Missing unchanged files must travel in the next delta rather than repeatedly
    fail verification and force a full upload. Runs on the static host.
    """
    import json
    from pathlib import Path
    root = Path(root_path).resolve(strict=True)
    manifest = json.loads((root / '.deploy-manifest.json').read_text(encoding='utf-8'))
    if not isinstance(manifest, dict):
        raise ValueError('manifest is not an object')
    return {name: digest for name, digest in manifest.items()
            if (root / name).resolve().is_relative_to(root) and (root / name).is_file()}


def available_manifest_program(root: str) -> str:
    """Generate the identical deployed-inventory reader for the static host."""
    import inspect
    return inspect.getsource(available_deployment_manifest) + (
        f'\nimport json\nprint(json.dumps(available_deployment_manifest({root!r})))\n')


def capture_frontend_compression(dist_dir: Path) -> dict[str, tuple[str, dict[str, bytes]]]:
    """Retain compressed bytes in memory while Vite replaces dist.

    This is per-run reuse, with no backup directory or persistent cache. A digest
    check below guarantees that a changed source never receives an old sidecar.
    """
    names = {path.relative_to(dist_dir).as_posix()[:-3]
             for path in dist_dir.rglob('*') if path.is_file() and path.suffix in {'.gz', '.br'}}
    snapshot = {}
    for name in names:
        source = dist_dir / name
        if not source.is_file() or source.suffix not in GZIP_SUFFIXES:
            continue
        packed = {suffix: target.read_bytes() for suffix in ('.gz', '.br')
                  if (target := dist_dir / (name + suffix)).is_file()
                  and target.stat().st_mtime_ns == source.stat().st_mtime_ns}
        snapshot[name] = (hashlib.sha256(source.read_bytes()).hexdigest(), packed)
    return snapshot


def precompress(dist_dir: Path, min_size: int = 1024, *, previous: dict | None = None) -> int:
    """Write `<file>.gz` (level 9) and `<file>.br` (quality 5) next to every compressible file
    over `min_size`, for nginx gzip_static / brotli_static. Deterministic bytes (no name, mtime 0) so an unchanged file keeps its digest;
    a .gz whose mtime matches its source is reused; orphans are removed. Returns files written."""
    import gzip
    import os
    try:
        import brotli  # not a declared dependency: without it only .gz is written
    except ImportError:
        brotli = None
    written = 0
    for path in sorted(dist_dir.rglob('*')):
        if not path.is_file() or path.suffix in ('.gz', '.br'):
            continue
        if path.suffix.lower() not in GZIP_SUFFIXES or path.stat().st_size <= min_size:
            continue
        stat = path.stat()
        data = None
        cached = None
        for suffix in ('.gz', '.br') if brotli else ('.gz',):
            target = path.with_name(path.name + suffix)
            if target.is_file() and target.stat().st_mtime_ns == stat.st_mtime_ns:
                continue
            if data is None:
                data = path.read_bytes()
                known = (previous or {}).get(path.relative_to(dist_dir).as_posix())
                if known and known[0] == hashlib.sha256(data).hexdigest():
                    cached = known[1]
            if cached and suffix in cached:
                target.write_bytes(cached[suffix])
            elif suffix == '.gz':
                with open(target, 'wb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, compresslevel=9, mtime=0) as packed:
                    packed.write(data)
            else:  # quality 5 keeps publication responsive; quality 11 costs minutes per build.
                target.write_bytes(brotli.compress(data, quality=5))
            os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            written += 1
    for target in [*dist_dir.rglob('*.gz'), *dist_dir.rglob('*.br')]:
        if not target.with_name(target.name[:-3]).is_file():
            target.unlink()
    return written


def manifest_delta(local: dict[str, str], remote: dict[str, str]) -> tuple[list[str], list[str]]:
    """(changed or new files, files the live release has but this build dropped)."""
    changed = sorted(name for name, digest in local.items() if remote.get(name) != digest)
    removed = sorted(name for name in remote if name not in local)
    return changed, removed


def write_delta_zip(dist_dir: Path, zip_path: Path, manifest: dict[str, str], changed: list[str], removed: list[str]) -> Path:
    with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name in changed:
            archive.write(dist_dir / name, name)
        archive.writestr(MANIFEST, json.dumps(manifest, sort_keys=True))
        archive.writestr(REMOVED, json.dumps(removed))
    return zip_path


def apply_frontend_delta(current_path: str, release_path: str, zip_path: str) -> dict:
    """Static-host side (self-contained, also shipped by source): hard-link the live release into
    the new one, unlink every path the delta touches (so no write reaches a shared inode of the
    live release), extract, drop removed files, then verify every file against the manifest."""
    import hashlib
    import json
    import os
    import shutil
    import zipfile
    from pathlib import Path
    current = Path(current_path).resolve(strict=True)
    release = Path(release_path)
    if release.exists():
        shutil.rmtree(release)
    shutil.copytree(current, release, copy_function=os.link, symlinks=True)
    root = release.resolve()
    with zipfile.ZipFile(zip_path) as archive:
        removed = json.loads(archive.read('.deploy-removed.json'))
        for name in [*archive.namelist(), *removed]:
            target = release / name
            if not target.resolve().is_relative_to(root):
                raise ValueError('delta path escapes the release')
            if target.is_symlink() or target.is_file():
                target.unlink()
        archive.extractall(release)
    (release / '.deploy-removed.json').unlink()
    manifest = json.loads((release / '.deploy-manifest.json').read_text(encoding='utf-8'))
    # nginx 优先使用压缩副本。发布清单未包含的旧副本不能继续覆盖新正文；
    # 它们可能由服务器预压缩生成，因而不在上一版清单的 removed 中。
    for name in manifest:
        if name.endswith(('.gz', '.br')):
            continue
        for suffix in ('.gz', '.br'):
            if name + suffix in manifest:
                continue
            target = release / (name + suffix)
            if not target.resolve().is_relative_to(root):
                raise ValueError('compressed sidecar escapes the release')
            if target.is_file() or target.is_symlink():
                target.unlink()
    bad = [name for name, digest in manifest.items()
           if not (release / name).is_file() or hashlib.sha256((release / name).read_bytes()).hexdigest() != digest]
    if bad:
        shutil.rmtree(release)
        raise SystemExit(f'delta verification failed: {len(bad)} files, e.g. {bad[:3]}')
    return {'release': str(release), 'files': len(manifest), 'removed': len(removed)}


def delta_program(current: str, release: str, zip_path: str) -> str:
    import inspect
    return inspect.getsource(apply_frontend_delta) + (
        f'\nimport json\nprint(json.dumps(apply_frontend_delta({current!r}, {release!r}, {zip_path!r})))\n')
