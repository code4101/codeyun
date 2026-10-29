"""Shared plumbing of the offline finalizers whose package already holds only ``originals/``.

The download lane lands files straight in ``<package>/originals/<sd-id>/files/...`` with a download
``manifest.json`` beside them.  A finalizer built on this module reads those originals (SHA-256 checked
against that manifest), derives ``data/`` Markdown from them offline, and writes the derived files plus
``provenance.json`` / ``schema.json`` with :func:`finalize_in_place` (no byte of an original is copied or moved).
Registration mirrors ``nppa_finalizer``: put the CodeHub local finalization record, then read it back.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import storage_layout as layout
from .finalize import (finalize_in_place, layout_source, password_problems, rewrite_package, sha256_bytes, sha256_file,
                       verify_package)

FRONT_MATTER_FIELDS = ('title', 'source_url', 'fetched_at')
_WINDOWS_RESERVED = re.compile(r'^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$', re.I)


def file_name(name: str, limit: int = 80) -> str:
    """Windows/NTFS-safe single path component derived from ``name`` (never empty, never a device name)."""
    value = layout.safe_name(re.sub(r'\s+', ' ', name))[:limit].strip(' .')
    value = value or 'untitled'
    return '_' + value if _WINDOWS_RESERVED.match(value) else value


def unique_names(candidates: list[tuple[str, str]]) -> dict[str, str]:
    """Deterministic, case-insensitively unique file names.

    ``candidates`` are ``(key, wanted_name)`` in a stable order; the first holder keeps the name, later ones get
    ``_<n>`` appended (n counts up from 2).  Returns ``{key: final_name}``."""
    used: set[str] = set()
    out: dict[str, str] = {}
    for key, name in candidates:
        final, n = name, 1
        while final.lower() in used:
            n += 1
            final = f'{name}_{n}'
        used.add(final.lower())
        out[key] = final
    return out


def front_matter(fields: dict[str, Any]) -> str:
    """Small YAML header; values are JSON-quoted (valid YAML) so titles with ``:`` or quotes stay unambiguous."""
    lines = ['---'] + [f'{k}: {json.dumps(v, ensure_ascii=False)}' for k, v in fields.items() if v not in (None, '')]
    return '\n'.join(lines + ['---', ''])


def load_originals(target: Path, material_id: str) -> tuple[Path, dict[str, dict[str, Any]], dict[str, Any]]:
    """``(originals_dir, files_by_key, whole_manifest)`` of the download manifest, no hashing yet."""
    base = Path(target) / 'originals' / material_id
    manifest = json.loads((base / 'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('material_id') != material_id:
        raise ValueError(f'{base}/manifest.json belongs to {manifest.get("material_id")}')
    return base, manifest['files'], manifest


def verify_originals(base: Path, files: dict[str, dict[str, Any]]) -> int:
    """Re-hash every original against the download manifest; raise on the first mismatch list.  Returns the count."""
    bad = []
    for key, rec in files.items():
        path = base / rec['path']
        if not path.is_file() or path.stat().st_size != rec['size_bytes'] or sha256_file(path) != rec['sha256']:
            bad.append(key)
    if bad:
        raise ValueError(f'{len(bad)} originals differ from the download manifest, e.g. {bad[:5]}')
    return len(files)


def package_dir(material_id: str, root: Path = layout.FINAL_LOCAL_ROOT, naming_path: str | None = None):
    """``(dir, layout_source_fields)`` from the CodeHub naming snapshot; the directory must already exist."""
    naming = layout.load_naming(naming_path or layout.DEFAULT_NAMING)
    where = layout.resolve(material_id, naming, root)
    target = Path(where['local_dir'])
    if not target.is_dir():
        raise FileNotFoundError(target)
    return target, layout_source(where)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def write_trial(out_dir: Path, files: dict[str, bytes]) -> list[str]:
    """Write sample files (relative POSIX paths) below ``out_dir``; returns the written paths."""
    written = []
    for rel, data in files.items():
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        written.append(str(dst))
    return written


def build_package(target: Path, material_id: str, built: dict[str, Any]) -> dict[str, Any]:
    """Write ``built`` (``files``, ``records``, ``scope``, ``source``) into the existing package in place."""
    rels = list(built['files'])
    if bad := password_problems(target, rels):
        raise ValueError(f'password-protected content: {bad[:5]}')
    if (target / 'manifest.json').exists():  # re-render of a finalized package: new manifest revision
        result = rewrite_existing(target, material_id, built)
    else:
        from .md_package import reset_data_dir
        reset_data_dir(target)  # drop leftovers of an interrupted render
        result = finalize_in_place(target, material_id, write=built['files'], records=built['records'],
                                   scope=built['scope'], status='finalized', source=built['source'])
    check = verify_package(target)
    if check['status'] != 'verified':
        raise ValueError(f'package not verified after finalize: {check}')
    if password_problems(target, [p.relative_to(target).as_posix() for p in target.rglob('*') if p.is_file()]):
        raise ValueError('password-protected content in finished package')
    return result


def rewrite_existing(target: Path, material_id: str, built: dict[str, Any]) -> dict[str, Any]:
    """``rewrite_package`` with the regenerated ``data/`` set; ``originals/`` and ``provenance.json`` bytes are
    carried over unchanged (``preserve``).  Old revision backed up under the CodeYun temp root."""
    from ..temp_paths import codeyun_temp_root
    old = json.loads((target / 'manifest.json').read_text(encoding='utf-8'))
    keep = [e['path'] for e in old['files'] if e['path'].startswith('originals/') or e['path'] == 'provenance.json']
    files = {rel: (target / rel).read_bytes() for rel in keep} | built['files']
    preserve = [rel for rel in keep if rel not in built['files']]
    result = rewrite_package(target, files, records=built['records'], scope=built['scope'], status='finalized',
                             source=built['source'], reason='re-render data/ with the current converter',
                             backup_dir=codeyun_temp_root('skilldep-rewrite-backup', material_id), preserve=preserve)
    check = verify_package(target)
    return check | {'rewrite': result['status']}


def finalization_record(target: Path, material_id: str, previous: dict[str, Any]) -> dict[str, Any]:
    """CodeHub local finalization record of the verified package (status ``finalized``)."""
    target = Path(target)
    check = verify_package(target)
    if check['status'] != 'verified':
        raise ValueError(f'package not verified: {check}')
    mbytes = (target / 'manifest.json').read_bytes()
    manifest = json.loads(mbytes)
    files = [p for p in target.rglob('*') if p.is_file()]
    note = manifest['scope'].get('summary') or ''
    return {'status': 'finalized', 'path': target.as_posix(),
            'size_bytes': sum(p.stat().st_size for p in files), 'file_count': len(files),
            'manifest_path': (target / 'manifest.json').as_posix(), 'manifest_sha256': sha256_bytes(mbytes),
            'source_acquisition_device_id': previous.get('source_acquisition_device_id'),
            'expected_resource_version': previous.get('expected_resource_version'),
            'finished_at': (manifest.get('revised_at') or manifest['finalized_at']).replace('+00:00', 'Z'),
            'note': note, 'error': None}


def register(hub: Any, material_id: str, target: Path, source_device_id: str | None = None) -> dict[str, Any]:
    """PUT the local finalization record and read it back; ``ack`` only when every sent field matches."""
    def current() -> dict[str, Any]:
        items = hub.finalizations()['items']
        items = items.values() if isinstance(items, dict) else items
        return next((i for i in items if i.get('material_id') == material_id and i.get('root') == 'local'), {})
    previous = current() or {'source_acquisition_device_id': source_device_id}
    record = finalization_record(target, material_id, previous)
    put = hub.put_finalization(material_id, 'local', record)
    back = current()
    mismatch = sorted(k for k, v in record.items() if back.get(k) != v)
    return {'ack': not mismatch, 'mismatch': mismatch, 'record': record, 'put_response': put, 'read_back': back}


def run_cli(description: str, materials: list[str], build: Callable[..., dict[str, Any]],
            trial: Callable[..., dict[str, bytes]], argv: list[str] | None = None) -> int:
    """Shared CLI: ``--material`` (default all), ``--trial N``, ``--build``, ``--register``.

    ``build(target, material_id)`` returns the finished package contents; ``trial(target, material_id, n)``
    returns up to ``n`` sample files (relative path -> bytes) read from the originals only."""
    p = argparse.ArgumentParser(description=description)
    p.add_argument('--material', action='append', choices=materials, help='material id (repeatable; default: all)')
    p.add_argument('--root', default=str(layout.FINAL_LOCAL_ROOT))
    p.add_argument('--naming', default=str(layout.DEFAULT_NAMING), help='cached CodeHub naming snapshot')
    p.add_argument('--trial', type=int, metavar='N', help='write N sample md files to a temp dir (package untouched)')
    p.add_argument('--build', action='store_true', help='verify originals and finalize the package in place')
    p.add_argument('--register', action='store_true', help='PUT the CodeHub local finalization and read it back '
                   '(needs a finalized package; may be combined with --build)')
    a = p.parse_args(argv)
    if not (a.trial or a.build or a.register):
        p.error('give --trial N, --build and/or --register')
    sys.stdout.reconfigure(encoding='utf-8')
    ok, report = True, {}
    for material_id in a.material or materials:
        target, where = package_dir(material_id, Path(a.root), a.naming)
        item: dict[str, Any] = {'path': str(target)}
        if a.trial:
            from ..temp_paths import codeyun_temp_root
            out = codeyun_temp_root('skilldep-trial', material_id)
            item['trial_dir'] = str(out)
            item['trial_files'] = write_trial(out, trial(target, material_id, a.trial))
        if a.build:
            built = build(target, material_id)
            built['source'] |= where
            result = build_package(target, material_id, built)
            item['build'] = {k: result[k] for k in ('status', 'package_status', 'records_total', 'fingerprint')}
            item['build']['files'] = len(built['files'])
            ok &= result['status'] == 'verified'
        if a.register:
            from .codehub import CodeHubSkillDep
            hub = CodeHubSkillDep()
            hub.verify_peer()
            item['codehub'] = register(hub, material_id, target)
            ok &= item['codehub']['ack']
        report[material_id] = item
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if ok else 2
