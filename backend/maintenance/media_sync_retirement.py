"""Backup and retire the optional media acquisition plugin.

Archives contain source, private runtime files, database schema/rows and media.
Deletion is a separate operation and must follow full archive verification.
The shared image viewer and shared database are never removed.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from sqlalchemy import MetaData, create_engine, select, inspect, cast, String, or_


IMAGE_PATH = re.compile(r'(?:^|[\\/])(?:[123]、|_+)?(?:pixi[v]?|pinterest)(?:[\\/]|$)', re.I)


def image_retirement_plan(database_url: str, data_dir: Path) -> dict:
    """Select only retired-platform rows and unshared cover files for removal.

    Shared notes and mixed-platform jobs are preserved. The returned exact-row
    journal must be archived before applying; apply rejects concurrent changes.
    """
    inventory = database_inventory(database_url)
    drops = [name for name in inventory['tables'] if name != 'private_media_sync_source_item']
    rows = {name: value['rows'] for name, value in inventory['tables'].items() if name in drops}
    rows['private_media_sync_source_item'] = [r for r in inventory['tables']['private_media_sync_source_item']['rows']
                                              if r['platform'] in {'pixiv', 'pinterest'}]
    for name, candidates in inventory['shared_reference_candidates'].items():
        selected = []
        for row in candidates:
            if name.startswith('devicefile'):
                match = any(IMAGE_PATH.search(str(row.get(key) or '')) for key in ('absolute_path', 'last_known_path'))
            elif name == 'appsetting':
                match = 'media_sync' in row['key']
            elif name == 'localjobrun':
                text = json.dumps(row, default=str).lower()
                exclusive = row['job_type'] in {'media.daily-downloads', 'media.scheduled-discovery',
                    'media.membership-reconcile', 'media.pixiv-url-migration', 'media.pixiv-candidate-recovery'}
                match = exclusive or (any(p in text for p in ('pixi', 'pinterest'))
                    and not any(p in text for p in ('candidate_video', 'candidate_wechat', '、video', '、wechat')))
            elif name == 'notenode':
                match = any(p in str(row.get('title') or '').lower() for p in ('pixi', 'pinterest'))
            else:
                match = False
            if match:
                selected.append(row)
        if selected:
            rows[name] = selected
    engine = create_engine(database_url)
    metadata = MetaData()
    metadata.reflect(engine, only=['devicefile'], resolve_fks=False)
    table = metadata.tables['devicefile']
    removed_ids = {r['id'] for r in rows.get('devicefile', [])}
    with engine.connect() as connection:
        live_covers = {r.cover_path for r in connection.execute(select(table.c.id, table.c.cover_path))
                       if r.id not in removed_ids and r.cover_path}
    inspector = inspect(engine)
    views = {name: inspector.get_view_definition(name) for name in inspector.get_view_names()}
    views = {name: definition for name, definition in views.items()
             if any(table_name in (definition or '') for table_name in drops)}
    engine.dispose()
    covers = sorted({str((data_dir / r['cover_path']).resolve()) for r in rows.get('devicefile', [])
                     if r.get('cover_path') and r['cover_path'] not in live_covers
                     and (data_dir / r['cover_path']).resolve().is_relative_to(data_dir.resolve())
                     and (data_dir / r['cover_path']).is_file()})
    preserved = [r for r in inventory['tables']['private_media_sync_source_item']['rows']
                 if r['platform'] not in {'pixiv', 'pinterest'}]
    return {'drop_tables': drops, 'drop_views': views, 'rows': rows, 'covers': covers,
            'preserved_source_rows': preserved}


def apply_image_retirement(database_url: str, plan: dict) -> dict:
    """Apply an archived exact-row journal in one transaction, preserving other platforms."""
    engine = create_engine(database_url)
    metadata = MetaData()
    metadata.reflect(engine, only=list(plan['rows']), resolve_fks=False)
    counts = {}
    with engine.begin() as connection:
        if engine.dialect.name == 'sqlite':
            connection.exec_driver_sql('PRAGMA secure_delete=ON')
        for name in plan.get('drop_views', {}):
            # Identifiers come from the inspected schema; dialect quoting is required.
            quoted = engine.dialect.identifier_preparer.quote(name)
            connection.exec_driver_sql(f'DROP VIEW {quoted}')
        for name, rows in plan['rows'].items():
            table = metadata.tables[name]
            keys = list(table.primary_key.columns)
            if len(keys) != 1:
                raise ValueError(f'Unsupported primary key: {name}')
            key = keys[0]
            # Chunk the journal to stay below SQLite parameter limits.
            for start in range(0, len(rows), 400):
                batch = rows[start:start + 400]
                ids = [r[key.name] for r in batch]
                current = list(connection.execute(select(table).where(key.in_(ids))).mappings())
                if {r[key.name]: dict(r) for r in current} != {r[key.name]: r for r in batch}:
                    raise RuntimeError(f'Data changed after backup: {name}')
                connection.execute(table.delete().where(key.in_(ids)))
            counts[name] = len(rows)
        for name in plan['drop_tables']:
            metadata.tables[name].drop(connection)
        source = metadata.tables['private_media_sync_source_item']
        retained = [dict(r) for r in connection.execute(select(source)).mappings()]
        if retained != plan['preserved_source_rows']:
            raise RuntimeError('Retained video/WeChat catalog changed')
    engine.dispose()
    return counts


def verify_image_retirement(database_url: str, plan: dict) -> dict:
    """Verify database removal, retained catalogs/files, and flush obsolete WAL frames."""
    engine = create_engine(database_url)
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    if existing.intersection(plan['drop_tables']):
        raise RuntimeError('Retired tables were recreated')
    if set(inspector.get_view_names()).intersection(plan.get('drop_views', {})):
        raise RuntimeError('Retired readable views remain')
    metadata = MetaData()
    metadata.reflect(engine, only=[n for n in plan['rows'] if n in existing], resolve_fks=False)
    with engine.connect() as connection:
        for name, rows in plan['rows'].items():
            if name not in existing:
                continue
            table = metadata.tables[name]
            key = list(table.primary_key.columns)[0]
            for start in range(0, len(rows), 400):
                ids = [r[key.name] for r in rows[start:start + 400]]
                if connection.execute(select(key).where(key.in_(ids))).first():
                    raise RuntimeError(f'Retired records remain: {name}')
        source = metadata.tables['private_media_sync_source_item']
        rows = [dict(r) for r in connection.execute(select(source)).mappings()]
        if rows != plan['preserved_source_rows']:
            raise RuntimeError('Retained source catalog differs')
    for entry in plan.get('preserved_files', []):
        stat = Path(entry['path']).stat()
        if stat.st_size != entry['size'] or stat.st_mtime_ns != entry['mtime_ns']:
            raise RuntimeError(f'Retained media changed: {entry["path"]}')
    with engine.connect().execution_options(isolation_level='AUTOCOMMIT') as connection:
        checkpoint = list(connection.exec_driver_sql('PRAGMA wal_checkpoint(TRUNCATE)').first())
    engine.dispose()
    return {'retained_source_rows': len(rows), 'retained_files': len(plan.get('preserved_files', [])),
            'wal_checkpoint': checkpoint}


def retire_image_access_metadata(database_url: str, data_dir: Path, archive: Path) -> dict:
    """Archive and remove the retired permission key without normalizing unrelated policies."""
    engine = create_engine(database_url)
    metadata = MetaData()
    metadata.reflect(engine, only=['featureaccesspolicy'], resolve_fks=False)
    table = metadata.tables['featureaccesspolicy']
    key = 'private.media-sync'
    with engine.connect() as connection:
        policies = [dict(r) for r in connection.execute(select(table)).mappings()
                    if key in (r.overrides or {})]
    layout_path = data_dir / 'feature-directory-layout.json'
    original = layout_path.read_bytes() if layout_path.exists() else None
    layout = json.loads(original) if original else {}
    create_archive(archive, [layout_path] if original else [], {'permission_policies': policies})
    with engine.begin() as connection:
        connection.exec_driver_sql('PRAGMA secure_delete=ON')
        for row in policies:
            current = connection.execute(select(table).where(table.c.subject_key == row['subject_key'])).mappings().one()
            if dict(current) != row:
                raise RuntimeError('Access policy changed after backup')
            overrides = {k: v for k, v in row['overrides'].items() if k != key}
            connection.execute(table.update().where(table.c.subject_key == row['subject_key']).values(overrides=overrides))
        if key in layout:
            if layout_path.read_bytes() != original:
                raise RuntimeError('Directory layout changed after backup')
            del layout[key]
            temporary = layout_path.with_suffix('.retirement.tmp')
            try:
                temporary.write_text(json.dumps(layout, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                temporary.replace(layout_path)
            finally:
                temporary.unlink(missing_ok=True)
    engine.dispose()
    return {'access_policies_cleaned': len(policies), 'directory_key_absent': key not in layout}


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
               'media.daily-downloads', 'media.membership', 'media.pixiv', 'media-sync:',
               'pixi', 'pinterest')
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
        if root.is_symlink() or root.is_junction():
            raise ValueError(f'Link requires explicit treatment: {root}')
        candidates = list(root.rglob('*')) if root.is_dir() else [root]
        for path in candidates:
            if path.is_symlink() or path.is_junction():
                raise ValueError(f'Link requires explicit treatment: {path}')
            if path.is_file():
                files.append(path)
    if len(set(files)) != len(files):
        raise ValueError('Overlapping backup roots')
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
