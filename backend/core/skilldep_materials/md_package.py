"""Shared plumbing for page-to-Markdown finalizers (biligame wiki, cdr-adr 安全警示).

The download already landed in the package (``originals/<sd-id>/files/...`` plus the
download ``manifest.json`` with ``source_url``/``fetched_at``/``sha256`` per file).
A finalizer renders one Markdown file per page into ``data/``, writes a page index CSV,
``schema.json`` and ``provenance.json``, and then :func:`finalize_package` indexes the
package in place (:func:`.finalize.finalize_in_place`, originals are never copied).
:func:`register` puts the CodeHub ``local`` finalization record and reads it back.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from .finalize import finalize_in_place, password_problems, sha256_bytes, verify_package

_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_RESERVED = {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}
NAME_MAX = 120  # characters of the file stem; Windows paths stay well under 260 with the package root


def file_stem(title: str) -> str:
    """Windows-safe file stem of a page title (illegal characters -> ``_``, length capped)."""
    stem = _BAD.sub('_', ' '.join(str(title or '').split())).strip(' .') or '无标题'
    if stem.upper() in _RESERVED:
        stem += '_'
    return stem[:NAME_MAX].rstrip(' .')


class StemAllocator:
    """Unique, case-insensitive stems per directory: the second ``A`` becomes ``A_<suffix>``."""

    def __init__(self):
        self.used: dict[str, set[str]] = {}

    def take(self, directory: str, title: str, suffix: str) -> str:
        used = self.used.setdefault(directory, set())
        stem = file_stem(title)
        if stem.lower() in used:
            stem = f'{stem[:NAME_MAX - len(suffix) - 1]}_{suffix}'
        n = 2
        base = stem
        while stem.lower() in used:
            stem, n = f'{base}_{n}', n + 1
        used.add(stem.lower())
        return stem


def download_manifest(target: Path, material_id: str) -> tuple[Path, dict[str, Any]]:
    """``(files_root, manifest)`` of the in-package download (``originals/<sd-id>/manifest.json``)."""
    base = Path(target) / 'originals' / material_id
    return base, json.loads((base / 'manifest.json').read_text(encoding='utf-8'))


def reset_data_dir(target: Path) -> Path:
    """Empty ``<target>/data`` (only that resolved subdirectory) before a (re)render."""
    target = Path(target).resolve()
    data = (target / 'data').resolve()
    if data.parent != target or data.name != 'data' or (target / 'manifest.json').exists():
        raise ValueError(f'refusing to reset {data}')
    if data.exists():
        shutil.rmtree(data)
    data.mkdir()
    return data


def write_text(path: Path, text: str) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode('utf-8')
    path.write_bytes(data)
    return len(data)


def dump_json(obj: Any) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=1) + '\n').encode()


def finalize_package(target: Path, material_id: str, *, write: dict[str, bytes], records: dict[str, int],
                     scope: dict[str, Any], source: dict[str, Any], known: dict[str, tuple[str, int]]) -> dict[str, Any]:
    """Index the rendered package in place, then re-verify every byte and check password problems."""
    res = finalize_in_place(target, material_id, write=write, records=records, scope=scope, status='finalized',
                            source=source, known=known)
    check = verify_package(target)
    on_disk = [p.relative_to(target).as_posix() for p in Path(target).rglob('*') if p.is_file()]
    return {'finalize': res, 'verify': check, 'password_problems': password_problems(target, on_disk)}


def finalization_record(target: Path, previous: dict[str, Any], note: str) -> dict[str, Any]:
    target = Path(target)
    check = verify_package(target)
    if check['status'] != 'verified':
        raise ValueError(f'package not verified: {check}')
    mbytes = (target / 'manifest.json').read_bytes()
    m = json.loads(mbytes)
    if m['status'] == 'finalized' and not any(
            e['path'].startswith('data/') and e['bytes'] > 0 for e in m['files']):
        raise ValueError('finalized package needs non-empty browsable data/ deliverables')
    files = [p for p in target.rglob('*') if p.is_file()]
    return {'status': 'finalized' if m['status'] == 'finalized' else 'cleaning', 'path': target.as_posix(),
            'size_bytes': sum(p.stat().st_size for p in files), 'file_count': len(files),
            'manifest_path': (target / 'manifest.json').as_posix(), 'manifest_sha256': sha256_bytes(mbytes),
            'source_acquisition_device_id': previous.get('source_acquisition_device_id'),
            'expected_resource_version': previous.get('expected_resource_version'),
            'finished_at': (m.get('revised_at') or m['finalized_at']).replace('+00:00', 'Z'), 'note': note,
            'error': None}


def register(hub: Any, material_id: str, target: Path, note: str) -> dict[str, Any]:
    """Put the CodeHub ``local`` finalization record and read it back field by field."""
    def current() -> dict[str, Any]:
        items = hub.finalizations()['items']
        items = items.values() if isinstance(items, dict) else items
        return next((i for i in items if i.get('material_id') == material_id and i.get('root') == 'local'), {})
    record = finalization_record(target, current(), note)
    put = hub.put_finalization(material_id, 'local', record)
    back = current()
    mismatch = sorted(k for k, v in record.items() if back.get(k) != v)
    return {'ack': not mismatch, 'mismatch': mismatch, 'record': record, 'put_response': put}


__all__ = ['StemAllocator', 'download_manifest', 'dump_json', 'file_stem', 'finalization_record', 'finalize_package',
           'register', 'reset_data_dir', 'write_text']
