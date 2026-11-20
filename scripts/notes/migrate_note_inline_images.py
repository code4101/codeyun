"""Move base64 ``data:image`` images in a user's Plate notes into attachments.

uv run python scripts/notes/migrate_note_inline_images.py --user-of <doc ref> --dry-run
uv run python scripts/notes/migrate_note_inline_images.py --user-of <doc ref> [--only REF ...] [--top N] [--log PATH]

Images go to the shared content-addressed attachment store (inline_images,
``/static/attachments``); the body keeps only the URL, otherwise unchanged.
Each document is saved through the public ``PUT /api/note-docs/{ref}`` of the
running backend (version bump, history, change broadcast to open editors), with
a field CAS on the old body: a document edited meanwhile is skipped and logged,
never overwritten. Idempotent: documents without data images are untouched.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from sqlmodel import Session, select  # noqa: E402

from backend.core.notes import documents as note_docs  # noqa: E402
from backend.core.access.auth import create_user_access_token  # noqa: E402
from backend.core.resources.inline_images import externalize_blocks  # noqa: E402
from backend.db import engine  # noqa: E402
from backend.models import NoteNode, User  # noqa: E402

MARK = 'data:image/'


def count_images(value) -> int:
    if isinstance(value, list):
        return sum(count_images(item) for item in value)
    if isinstance(value, dict):
        own = isinstance(value.get('url'), str) and value['url'][:11].lower() == MARK
        return own + sum(count_images(item) for item in value.values())
    return 0


def candidates(session: Session, user_id: int) -> list[NoteNode]:
    rows = session.exec(select(NoteNode).where(NoteNode.user_id == user_id, NoteNode.format_type == 'plate',
        NoteNode.deleted_at == None, NoteNode.content.contains(MARK))).all()  # noqa: E711
    return sorted(rows, key=lambda note: len(note.content or ''), reverse=True)


def put(base: str, token: str, ref: str, body: dict) -> dict:
    request = urllib.request.Request(f'{base}/api/note-docs/{ref}', method='PUT', data=json.dumps(body).encode('utf-8'),
        headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read().decode('utf-8'))


def migrate(session: Session, user: User, note: NoteNode, base: str, token: str) -> dict:
    ref = note_docs.public_note_doc_id(note)
    value = note_docs.plate_value(note)
    if value is None:
        return {'ref': ref, 'status': 'skipped', 'reason': '不是 Plate 正文'}
    before = len(note.content)
    after_value, replaced = externalize_blocks(session, value)
    session.commit()  # Attachment files and their resource index.
    if not replaced:
        return {'ref': ref, 'status': 'skipped', 'reason': '没有可外置的图片（格式不支持或超过 10MB）', 'images': count_images(value)}
    content = note_docs.plate_envelope(after_value)
    body = {'content': content, 'base_version': int(note.version or 1), 'expected_fields': {'content': note.content},
            'mutation_id': 'inline-images:' + uuid.uuid4().hex}
    try:
        saved = put(base, token, ref, body)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode('utf-8', 'replace')[:300]
        status = 'skipped' if exc.code == 409 else 'failed'
        return {'ref': ref, 'status': status, 'code': exc.code, 'reason': detail}
    return {'ref': ref, 'status': 'migrated', 'images': replaced, 'left': count_images(after_value),
            'bytesBefore': before, 'bytesAfter': len(content), 'version': saved.get('version')}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='笔记内嵌 base64 图片迁移为附件 URL')
    parser.add_argument('--user-of', required=True, help='以这篇文档的所有者为迁移对象')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--only', action='append', help='只迁这些文档 ref（可重复）')
    parser.add_argument('--top', type=int, help='按正文体积取前 N 篇')
    parser.add_argument('--skip', action='append', default=[], help='跳过这些 ref')
    parser.add_argument('--base', default='http://127.0.0.1:8000')
    parser.add_argument('--log', type=Path)
    args = parser.parse_args(argv)
    log = args.log.open('a', encoding='utf-8') if args.log else None

    def emit(row: dict) -> None:
        line = json.dumps({'at': time.strftime('%H:%M:%S'), **row}, ensure_ascii=False)
        print(line, flush=True)
        if log:
            log.write(line + '\n'); log.flush()

    with Session(engine) as session:
        user = session.get(User, note_docs.get_note_doc(session, args.user_of).user_id)
        rows = candidates(session, user.id)
        if args.only:
            wanted = set(args.only)
            rows = [note for note in rows if note_docs.public_note_doc_id(note) in wanted]
        rows = [note for note in rows if note_docs.public_note_doc_id(note) not in set(args.skip)]
        if args.top:
            rows = rows[:args.top]
        if args.dry_run:
            images = [count_images(note_docs.plate_value(note) or []) for note in rows]
            emit({'dryRun': True, 'userId': user.id, 'documents': len(rows), 'images': sum(images),
                  'bytes': sum(len(note.content) for note in rows),
                  'top': [(note_docs.public_note_doc_id(n), len(n.content), c) for n, c in list(zip(rows, images))[:10]]})
            return 0
        token = create_user_access_token(user)
        totals = {'migrated': 0, 'skipped': 0, 'failed': 0, 'images': 0}
        for note in rows:
            try:
                row = migrate(session, user, note, args.base, token)
            except Exception as exc:  # noqa: BLE001 - one document never stops the run.
                session.rollback()
                row = {'ref': note_docs.public_note_doc_id(note), 'status': 'failed', 'reason': f'{type(exc).__name__}: {exc}'}
            totals[row['status']] += 1
            totals['images'] += row.get('images', 0) if row['status'] == 'migrated' else 0
            emit(row)
        emit({'summary': totals})
    return 0


if __name__ == '__main__':
    sys.exit(main())
