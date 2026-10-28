"""Read-only audit before moving every PG graph to object storage (stage 1).

    uv run python -m backend.core.project_graph.storage_audit --report [--only ID] [--json PATH]

Per graph: whether it is already object-stored, PRG size, object count, object
size inline (attachments as base64, today's collaboration format) and with
attachments externalized to the content-addressed attachment store, the
attachments, ZIP members kept only by the PRG template, limit checks and a
PRG -> objects -> PRG round trip. Never writes the database or files (except
the optional --json report path).
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import sys
import zipfile
from typing import Any, Iterable

from fastapi import HTTPException

from backend.core.collaboration.objects import MAX_BYTES, MAX_OBJECTS, ObjectHead, object_size, read_objects
from backend.core.project_graph.codec import MEMBERS, attachment_bytes, export_prg, import_prg, member_key

# Size of an externalized attachment reference ({sha256, size, mime, url}).
EXTERNAL_REF_BYTES = 160


def template_only_members(names: Iterable[str]) -> list[str]:
    """ZIP members that never become objects and survive only via the PRG template."""
    managed = set(MEMBERS.values()) | {'stage.msgpack', 'README.md'}
    return sorted(name for name in names if name not in managed and not name.startswith('attachments/')
                  and not member_key(name) and not name.endswith('/'))


def measure(objects: dict[str, dict]) -> dict[str, Any]:
    attachments = {key: value for key, value in objects.items() if key.startswith('@attachment:')}
    attachment_bytes = sum(len(base64.b64decode(value.get('value', ''))) for value in attachments.values())
    inline = sum(object_size(key, value) for key, value in objects.items()) + 2
    attachment_inline = sum(object_size(key, value) for key, value in attachments.items())
    external = inline - attachment_inline + EXTERNAL_REF_BYTES * len(attachments)
    return {'objectCount': len(objects), 'objectBytesInline': inline, 'objectBytesExternal': external,
            'attachmentCount': len(attachments), 'attachmentBytes': attachment_bytes,
            'overLimitInline': inline > MAX_BYTES or len(objects) > MAX_OBJECTS,
            'overLimitExternal': external > MAX_BYTES or len(objects) > MAX_OBJECTS}


def audit_graph(resource_id: int, content: bytes | None, stored_objects: dict[str, dict] | None) -> dict[str, Any]:
    """One graph; `stored_objects` is its object state when already migrated."""
    row: dict[str, Any] = {'id': resource_id, 'migrated': stored_objects is not None, 'prgBytes': len(content or b'')}
    try:
        with zipfile.ZipFile(io.BytesIO(content)) if content else _nullzip() as archive:
            row['templateOnlyMembers'] = template_only_members(archive.namelist() if archive else [])
        if stored_objects is not None:
            objects = stored_objects
        elif not content:
            objects = {'@order': {'value': []}}
        else:
            objects = import_prg(content)
        row.update(measure(objects))
        if content:
            again = import_prg(export_prg(content, objects))
            # Externalized attachments come back inline: compare their bytes, not their encoding.
            diff = sorted(k for k in set(again) | set(objects) if k not in again or k not in objects or (
                attachment_bytes(again[k]) != attachment_bytes(objects[k]) if k.startswith('@attachment:') else again[k] != objects[k]))
            row['roundTrip'] = 'mismatch' if diff else 'ok'
            if diff:
                row['roundTripDiff'] = diff[:20]
        else:
            row['roundTrip'] = 'empty'
    except HTTPException as exc:
        row.update({'roundTrip': 'error', 'error': str(exc.detail)})
    except (zipfile.BadZipFile, ValueError, KeyError, TypeError) as exc:
        row.update({'roundTrip': 'error', 'error': f'{type(exc).__name__}: {exc}'})
    row['migratable'] = row.get('roundTrip') in ('ok', 'empty') and not row.get('overLimitExternal', True)
    return row


class _nullzip:
    def __enter__(self):
        return None

    def __exit__(self, *_):
        return False


def audit(session, only: int | None = None) -> dict[str, Any]:
    from sqlmodel import select
    from backend.models import GraphResource
    query = select(GraphResource.id).where(GraphResource.kind == 'document', GraphResource.deleted == False)
    if only is not None:
        query = query.where(GraphResource.id == only)
    rows = []
    for resource_id in session.exec(query.order_by(GraphResource.id)).all():
        entry = session.get(GraphResource, resource_id)
        stored = read_objects(session, resource_id) if session.get(ObjectHead, resource_id) is not None else None
        rows.append(audit_graph(resource_id, entry.content, stored))
        session.expunge_all()  # Bounded memory: PRG blobs are not kept across graphs.
    summary = {'graphs': len(rows), 'migrated': sum(r['migrated'] for r in rows),
               'overLimitInline': sum(bool(r.get('overLimitInline')) for r in rows),
               'overLimitExternal': sum(bool(r.get('overLimitExternal')) for r in rows),
               'roundTripProblems': sum(r.get('roundTrip') in ('mismatch', 'error') for r in rows),
               'withTemplateOnlyMembers': sum(bool(r.get('templateOnlyMembers')) for r in rows),
               'migratable': sum(r['migratable'] for r in rows)}
    return {'summary': summary, 'graphs': rows}


def format_row(row: dict[str, Any]) -> str:
    parts = [str(row['id']), f"migrated={row['migrated']}", f"prg={row['prgBytes']}", f"objects={row.get('objectCount')}",
             f"inline={row.get('objectBytesInline')}", f"external={row.get('objectBytesExternal')}",
             f"attachments={row.get('attachmentCount')}/{row.get('attachmentBytes')}",
             f"over={row.get('overLimitInline')}/{row.get('overLimitExternal')}", f"roundTrip={row.get('roundTrip')}",
             f"templateOnly={len(row.get('templateOnlyMembers') or [])}"]
    if row.get('error'):
        parts.append('error=' + row['error'])
    return '\t'.join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Read-only PG object-storage migration audit.')
    parser.add_argument('--report', action='store_true', help='audit every graph and print the report')
    parser.add_argument('--only', type=int, help='audit one graph id')
    parser.add_argument('--json', help='also write the full report to this path')
    args = parser.parse_args(argv)
    if not args.report and args.only is None:
        parser.print_help()
        return 2
    from sqlmodel import Session
    from backend.db import engine
    with Session(engine) as session:
        result = audit(session, args.only)
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as file:
            json.dump(result, file, ensure_ascii=False, indent=1)
    print(json.dumps(result['summary'], ensure_ascii=False))
    for row in result['graphs']:
        print(format_row(row))
    return 0


if __name__ == '__main__':
    sys.exit(main())
