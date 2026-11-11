"""Backup and retire the optional media acquisition plugin.

Archives contain source, private runtime files, database schema/rows and media.
Deletion is a separate operation and must follow full archive verification.
The shared image viewer and shared database are never removed.
"""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

from sqlalchemy import MetaData, create_engine, select, inspect, cast, String, or_


def database_inventory(database_url: str) -> dict:
    """Export plugin tables and identify shared records that reference acquisition.

    Uses SQLAlchemy's database contract. Shared records are review candidates;
    they are not implicitly deleted when their text happens to mention media.
    """
    engine = create_engine(database_url)
    metadata = MetaData()
    names = [name for name in inspect(engine).get_table_names()
             if name.startswith('private_media_sync_') or name in {
                 'devicefile', 'devicefile_legacy_v10', 'appsetting', 'task',
                 'localjobrun', 'notenode', 'userdeviceentry'}]
    metadata.reflect(engine, only=names, resolve_fks=False)
    tables, references = {}, {}
    markers = ('m2510mn', 'private-media-sync', 'media_sync', 'private.media-sync',
               'media.daily-downloads', 'media.membership', 'media.pixiv', 'media-sync:')
    with engine.connect() as connection:
        for name, table in metadata.tables.items():
            if name.startswith('private_media_sync_'):
                tables[name] = {
                    'columns': [{'name': c.name, 'type': str(c.type),
                                 'primary_key': c.primary_key} for c in table.columns],
                    'rows': [dict(row) for row in connection.execute(select(table)).mappings()],
                }
            elif name in {'devicefile', 'devicefile_legacy_v10', 'appsetting', 'task',
                          'localjobrun', 'notenode', 'userdeviceentry'}:
                matches = []
                predicates = [cast(c, String).ilike('%' + marker + '%')
                              for c in table.columns if str(c.type).upper() in {'TEXT', 'VARCHAR', 'JSON'}
                              for marker in markers]
                if not predicates:
                    continue
                for row in connection.execute(select(table).where(or_(*predicates))).mappings():
                    value = dict(row)
                    if any(m in json.dumps(value, default=str).lower() for m in markers):
                        matches.append(value)
                if matches:
                    references[name] = matches
    engine.dispose()
    return {'tables': tables, 'shared_reference_candidates': references}


def create_archive(destination: Path, roots: list[Path], database: dict) -> dict:
    """Create a ZIP64 archive, then read every member and verify SHA-256.

    Fail closed on links, changing files, duplicate paths or archive corruption.
    Paths retain drive/root identity so restoration never relies on basenames.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(destination)
    files = []
    for root in roots:
        root = root.absolute()
        if not root.exists():
            continue
        candidates = list(root.rglob('*')) if root.is_dir() else [root]
        for path in candidates:
            if path.is_symlink() or path.is_junction():
                raise ValueError(f'Link requires explicit treatment: {path}')
            if path.is_file():
                files.append(path)
    manifest = []
    def encode(value):
        if isinstance(value, bytes):
            return {'base64': base64.b64encode(value).decode()}
        return str(value)
    with ZipFile(destination, 'x', compression=ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
        archive.writestr('database.json', json.dumps(database, ensure_ascii=False, default=encode))
        for index, path in enumerate(files):
            stat = path.stat()
            name = 'files/' + path.as_posix().replace(':', '')
            digest = hashlib.sha256()
            with path.open('rb') as source, archive.open(name, 'w', force_zip64=True) as target:
                while chunk := source.read(8 * 1024 * 1024):
                    digest.update(chunk)
                    target.write(chunk)
            if path.stat().st_mtime_ns != stat.st_mtime_ns or path.stat().st_size != stat.st_size:
                raise RuntimeError(f'File changed during backup: {path}')
            manifest.append({'source': str(path), 'member': name, 'size': stat.st_size,
                             'sha256': digest.hexdigest()})
            if index % 100 == 0:
                print(f'archived {index + 1}/{len(files)}', flush=True)
        archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False))
    with ZipFile(destination) as archive:
        for entry in manifest:
            digest = hashlib.sha256()
            with archive.open(entry['member']) as source:
                while chunk := source.read(8 * 1024 * 1024):
                    digest.update(chunk)
            if digest.hexdigest() != entry['sha256']:
                raise RuntimeError(f'Backup checksum mismatch: {entry["source"]}')
        archive.read('database.json')
    return {'archive': str(destination), 'files': len(manifest),
            'source_bytes': sum(entry['size'] for entry in manifest), 'verified': True}
