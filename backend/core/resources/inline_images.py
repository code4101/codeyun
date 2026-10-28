"""Move ``data:image/...;base64`` images out of document bodies into attachments.

Images are stored once in the attachment directory (the same store as
``POST /api/upload/image``) and referenced by URL (``/static/attachments/<sha256>.<ext>``);
document and PRG bodies never carry image bytes. Names are content hashes, so
re-externalizing the same image reuses one file.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from typing import Any

from sqlmodel import Session

from backend.core.resources.attachments import index_attachment_file_resource
from backend.core.resources.storage import build_attachment_url, get_attachments_dir

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # Same limit as POST /api/upload/image.
_DATA_URL = re.compile(r'^data:(image/(png|jpeg|jpg|gif|webp|bmp|avif));base64,(.*)$', re.I | re.S)
_EXTENSIONS = {'jpeg': '.jpg', 'jpg': '.jpg'}


def store_data_image(session: Session, url: str) -> str | None:
    """Store one ``data:image`` URL as an attachment; return its URL, or None if not storable."""
    match = _DATA_URL.match(url or '')
    if not match:
        return None
    try:
        data = base64.b64decode(re.sub(r'\s+', '', match.group(3)), validate=True)
    except (binascii.Error, ValueError):
        return None
    if not data or len(data) > MAX_IMAGE_BYTES:
        return None
    subtype = match.group(2).lower()
    filename = hashlib.sha256(data).hexdigest()[:32] + _EXTENSIONS.get(subtype, '.' + subtype)
    path = get_attachments_dir() / filename
    if not path.is_file():
        path.write_bytes(data)
    index_attachment_file_resource(session, path, mime_type=match.group(1).lower())
    return build_attachment_url(filename)


def externalize_blocks(session: Session, blocks: Any) -> tuple[Any, int]:
    """Return ``(blocks, replaced)`` with every ``url: data:image/...`` replaced by an attachment URL."""
    replaced = 0

    def walk(node: Any) -> Any:
        nonlocal replaced
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        result = {key: walk(value) for key, value in node.items()}
        url = result.get('url')
        if isinstance(url, str) and url[:11].lower() == 'data:image/':
            stored = store_data_image(session, url)
            if stored:
                result['url'] = stored
                replaced += 1
        return result

    return walk(blocks), replaced


def externalize_plate_content(session: Session, content: str | None) -> str | None:
    """Plate envelope JSON with data images stored as attachments; unchanged text when none."""
    if not content or 'data:image/' not in content:
        return content
    try:
        body = json.loads(content)
    except (TypeError, ValueError):
        return content
    if not isinstance(body, dict) or not isinstance(body.get('value'), list):
        return content
    value, replaced = externalize_blocks(session, body['value'])
    return json.dumps({**body, 'value': value}, ensure_ascii=False) if replaced else content
