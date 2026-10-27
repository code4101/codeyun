"""Relocate persisted storage references without recreating resource identities.

Files must be copied and verified before applying. This service changes references
only; it never moves/deletes files or rewrites historical job output. Callers use
the same plan for dry-run and apply, and receive an undo journal before commit.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path, PureWindowsPath
from typing import Any
from urllib.parse import quote

from sqlalchemy import JSON, String, Text, cast, inspect, or_, select, update
from sqlmodel import SQLModel
from sqlmodel.sql.sqltypes import AutoString


@lru_cache(maxsize=16)
def _replacement_rules(mappings: tuple[tuple[str, str], ...]):
    rules = []
    for source, target in sorted(mappings, key=lambda pair: len(pair[0]), reverse=True):
        for separator in ('\\\\', '\\', '/'):
            old = str(PureWindowsPath(source)).replace('\\', separator).rstrip(separator)
            new = str(PureWindowsPath(target)).replace('\\', separator).rstrip(separator)
            pattern = re.compile(re.escape(old) + r'(?=$|[\\/\s\x22\x27<>?#])', re.IGNORECASE)
            rules.append((pattern, new))
        old, new = quote(str(PureWindowsPath(source)), safe=''), quote(str(PureWindowsPath(target)), safe='')
        rules.append((re.compile(re.escape(old) + r'(?=$|%5[cC]|%2[fF]|[&\x22\x27])', re.IGNORECASE), new))
    return rules


def rewrite_storage_paths(value: Any, mappings: dict[str, str]) -> Any:
    """Replace complete Windows root prefixes, including JSON and URL spelling.

    Repeated application is harmless. A similarly named sibling directory is
    never matched. Dictionary keys are included because UI state uses path keys.
    """
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            key, item = rewrite_storage_paths(key, mappings), rewrite_storage_paths(item, mappings)
            if key in result and result[key] != item:
                raise ValueError('Path-keyed settings conflict after relocation')
            result[key] = item
        return result
    if isinstance(value, list):
        return [rewrite_storage_paths(v, mappings) for v in value]
    if not isinstance(value, str):
        return value
    for pattern, new in _replacement_rules(tuple(mappings.items())):
        value = pattern.sub(lambda _: new, value)
    return value


def relocate_storage_references(engine, mappings: dict[str, str], *,
                                apply: bool = False, journal_path: Path | None = None) -> dict:
    """Audit/apply current media, profile, task, note and UI references atomically.

    All IDs and resource links stay intact. Conflicting destination paths cause
    the transaction to roll back instead of merging unrelated resource IDs.
    Other devices' records are included only when their exact root matches.
    The caller must quiesce writers during the short apply transaction.
    """
    import backend.models  # registers the core schema
    try:
        import backend.plugins.modules.media_sync.models  # optional plugin schema
    except ModuleNotFoundError as exc:
        if 'media_sync' not in exc.name:
            raise

    allowed = {'devicefile', 'appsetting', 'task', 'pdfdocument', 'notenode',
               'private_media_sync_profile', 'private_media_sync_source_item',
               'private_media_sync_pixiv_gallery_state',
               'private_media_sync_pixiv_gallery_page',
               'private_media_sync_collection_membership'}
    if not mappings or any(PureWindowsPath(a) == PureWindowsPath(b) for a, b in mappings.items()):
        raise ValueError('Distinct source and destination roots are required')
    if apply:
        if journal_path is None:
            raise ValueError('Apply requires an undo journal')
        for target in mappings.values():
            if not Path(target).exists():
                raise ValueError(f'Destination is missing: {target}')
    changes = []
    counts = {}
    destinations = {}
    conflicts = []
    existing = set(inspect(engine).get_table_names())
    with engine.begin() as connection:
        if apply and engine.dialect.name == 'sqlite':
            connection.exec_driver_sql('BEGIN IMMEDIATE')
        for table in SQLModel.metadata.sorted_tables:
            if table.name not in allowed or table.name not in existing:
                continue
            fields = [c for c in table.columns if isinstance(c.type, (String, Text, JSON, AutoString))
                      and not c.primary_key]
            query_roots = [root for root in mappings if not any(
                PureWindowsPath(root) != PureWindowsPath(parent)
                and PureWindowsPath(root).is_relative_to(PureWindowsPath(parent)) for parent in mappings)]
            names = {name for root in query_roots for name in
                     (PureWindowsPath(root).name, quote(PureWindowsPath(root).name, safe=''))}
            predicates = [cast(c, Text).contains(name, autoescape=True)
                          for c in fields for name in names]
            if not predicates:
                continue
            for row in connection.execute(select(table).where(or_(*predicates))).mappings():
                values = {c.name: rewrite_storage_paths(row[c.name], mappings) for c in fields}
                values = {k: v for k, v in values.items() if v != row[k]}
                if table.name == 'devicefile' and row['absolute_path']:
                    destination = values.get('absolute_path', row['absolute_path'])
                    key = (row['device_id'], str(PureWindowsPath(destination)).casefold())
                    if key in destinations:
                        conflicts.append([destinations[key], row['id'], destination])
                    destinations[key] = row['id']
                if not values:
                    continue
                identity = {c.name: row[c.name] for c in table.primary_key}
                changes.append({'table': table.name, 'identity': identity,
                                'before': {k: row[k] for k in values}, 'after': values})
                counts[table.name] = counts.get(table.name, 0) + 1
        if apply:
            if conflicts:
                raise ValueError(f'{len(conflicts)} conflicting media identities; resolve before applying')
            journal_path.parent.mkdir(parents=True, exist_ok=True)
            with journal_path.open('x', encoding='utf-8') as stream:
                json.dump(changes, stream, ensure_ascii=False, indent=2)
            for change in changes:
                table = SQLModel.metadata.tables[change['table']]
                connection.execute(update(table).where(*[
                    table.c[k] == v for k, v in change['identity'].items()
                ]).values(**change['after']))
    return {'apply': apply, 'rows': sum(counts.values()), 'tables': counts,
            'identity_conflicts': len(conflicts), 'conflict_samples': conflicts[:5]}
