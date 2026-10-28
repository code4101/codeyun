"""PG attachments outside graph objects (object-storage migration, stage 2).

No new store: bytes live in the shared content-addressed attachment directory
(the same files as ``POST /api/upload/image`` and inline_images, served at
``/static/attachments/<sha256[:32]>.<ext>``) and are indexed as attachment
resources. A graph object keeps only a reference::

    {'$attachment': '<sha256[:32]>.<ext>', 'sha256': ..., 'size': ..., 'mime': ...}

Reading through a graph (``get_for_graph``) requires the caller's graph role;
``get`` verifies the bytes against the recorded hash, so a reference never
returns some other content.
"""
from __future__ import annotations

import hashlib
import mimetypes
import re
from pathlib import Path

from sqlmodel import Session

from backend.core.resources.attachments import index_attachment_file_resource
from backend.core.resources.storage import build_attachment_url, get_attachments_dir

_EXTENSION = re.compile(r'^\.[a-z0-9]{1,10}$')
_FILENAME = re.compile(r'^[0-9a-f]{32}\.[a-z0-9]{1,10}$')
_ALIASES = {'.jpeg': '.jpg'}


class AttachmentError(ValueError):
    pass


def _extension(name_hint: str) -> str:
    extension = _ALIASES.get(Path(name_hint or '').suffix.lower(), Path(name_hint or '').suffix.lower())
    return extension if _EXTENSION.match(extension) else '.bin'


def put(session: Session, data: bytes, name_hint: str = '') -> dict:
    """Store bytes once (by content hash); return the reference kept in graph objects."""
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise AttachmentError('附件内容为空')
    digest = hashlib.sha256(data).hexdigest()
    extension = _extension(name_hint)
    filename = digest[:32] + extension
    path = get_attachments_dir() / filename
    if not path.is_file():
        temporary = path.with_name(path.name + '.part')
        temporary.write_bytes(data)
        temporary.replace(path)
    mime = mimetypes.guess_type('x' + extension)[0] or 'application/octet-stream'
    index_attachment_file_resource(session, path, mime_type=mime)
    return {'$attachment': filename, 'sha256': digest, 'size': len(data), 'mime': mime}


def url(reference: dict) -> str:
    return build_attachment_url(_filename(reference))


def _filename(reference: dict | str) -> str:
    filename = reference.get('$attachment') if isinstance(reference, dict) else reference
    if not isinstance(filename, str) or not _FILENAME.match(filename):
        raise AttachmentError('无效附件引用')
    return filename


def get(reference: dict | str) -> bytes:
    """Bytes of a stored attachment; the content must still match its hash."""
    filename = _filename(reference)
    path = get_attachments_dir() / filename
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        raise AttachmentError(f'附件不存在：{filename}') from exc
    digest = hashlib.sha256(data).hexdigest()
    expected = reference.get('sha256') if isinstance(reference, dict) else None
    if not digest.startswith(filename[:32]) or (expected and expected != digest):
        raise AttachmentError(f'附件内容与引用不一致：{filename}')
    return data


def get_for_graph(session: Session, user, resource_id: int, reference: dict | str) -> bytes:
    """Read through a graph: any graph role (viewer and above) may read its attachments."""
    from backend.core.project_graph.collaboration import graph_role
    graph_role(session, resource_id, user)  # 404 for no access, deleted or non-document.
    return get(reference)
