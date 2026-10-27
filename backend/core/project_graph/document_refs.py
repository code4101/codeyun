"""Graph → document references. A graph stores a document's identity, never its body.

Public contract (stable): a node references an independent document iff its
native ``details`` value is exactly one block::

    {"type": "codeyun-document-ref", "resource": "note", "id": "<public numeric id>",
     "children": [{"text": ""}]}

Riding on ``details`` keeps the reference inside PG's own serialization, so
undo/redo, copy/paste, collaboration leases, CAS saves and three-way merges
carry it without any upstream serializer patch. Anything else in ``details`` is
legacy inline body (still readable, promotable on demand).

Documents live and are authorized in the notes provider: deleting a node or a
graph never deletes the document, many nodes/graphs may reference one
document, and a reference never grants access to it.

Portable PRG: ordinary reads/saves carry references only. An explicit portable
export adds ``PORTABLE_MEMBER`` with versioned snapshots of documents readable
by the exporter. Importing such a file restores each snapshot as a NEW document
owned by the importer and rewrites the references; exported IDs are never used
to read or write existing documents. The member is stripped on import and
rejected from ordinary saves, so it never persists inside graph content.
"""
from __future__ import annotations

import copy
import io
import json
import zipfile
from typing import Any, Callable

REF_TYPE = 'codeyun-document-ref'
RESOURCE = 'note'
PORTABLE_MEMBER = 'codeyun/documents.json'
PORTABLE_SCHEMA = 'codeyun.pgraph.documents'
MAX_PORTABLE_BYTES = 200_000_000


def normalize_document_id(value: Any) -> str:
    text = str(value if value is not None else '').strip()
    if not text.isdecimal() or int(text) <= 0 or len(text) > 18:
        raise ValueError('无效文档 ID')
    return str(int(text))


def ref_details(document_id: Any) -> list[dict]:
    return [{'type': REF_TYPE, 'resource': RESOURCE, 'id': normalize_document_id(document_id),
             'children': [{'text': ''}]}]


def document_ref(node: Any) -> str | None:
    """Referenced document ID of a node object, or None."""
    details = node.get('details') if isinstance(node, dict) else None
    if not isinstance(details, list) or len(details) != 1:
        return None
    block = details[0]
    if not isinstance(block, dict) or block.get('type') != REF_TYPE or block.get('resource') != RESOURCE:
        return None
    try:
        return normalize_document_id(block.get('id'))
    except ValueError:
        return None


def inline_details(node: Any) -> list | None:
    """Legacy inline body (non-empty, not a reference), or None."""
    details = node.get('details') if isinstance(node, dict) else None
    if not isinstance(details, list) or not details or document_ref(node) is not None:
        return None
    return details


def node_state(node: Any) -> str:
    if document_ref(node) is not None:
        return 'linked'
    return 'inline' if inline_details(node) is not None else 'none'


def is_node(key: str, value: Any) -> bool:
    return not key.startswith('@') and isinstance(value, dict)


GALLERY_ITEM = '@gallery:item:'


def graph_refs(objects: dict[str, dict]) -> dict[str, str]:
    """object path → document ID for referencing stage and gallery-item nodes.

    Stage nodes use their UUID; gallery nodes use ``<item key>/<node UUID>``.
    """
    result = {key: ref for key, value in objects.items() if is_node(key, value) and (ref := document_ref(value))}
    for key, value in objects.items():
        if key.startswith(GALLERY_ITEM) and isinstance(value, dict) and isinstance(value.get('objects'), dict):
            result.update({f'{key}/{node_id}': ref for node_id, node in value['objects'].items()
                           if is_node(node_id, node) and (ref := document_ref(node))})
    return result


def rewrite_refs(objects: dict[str, dict], mapping: dict[str, str]) -> dict[str, dict]:
    """Copy with references remapped (old document ID → new); others unchanged."""
    def remap(node):
        ref = document_ref(node)
        return {**copy.deepcopy(node), 'details': ref_details(mapping[ref])} if ref in mapping else node
    result = {}
    for key, value in objects.items():
        if is_node(key, value):
            result[key] = remap(value)
        elif key.startswith(GALLERY_ITEM) and isinstance(value, dict) and isinstance(value.get('objects'), dict):
            result[key] = {**value, 'objects': {k: remap(v) if is_node(k, v) else v for k, v in value['objects'].items()}}
        else:
            result[key] = value
    return result


def has_portable_member(content: bytes) -> bool:
    if not content:
        return False
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return PORTABLE_MEMBER in archive.namelist()


def portable_manifest(snapshots: dict[str, dict], unavailable: list[str]) -> bytes:
    return json.dumps({'schema': PORTABLE_SCHEMA, 'version': 1, 'documents': snapshots,
                       'unavailable': sorted(set(unavailable))}, ensure_ascii=False).encode('utf-8')


def read_portable_manifest(content: bytes) -> dict | None:
    """Validated snapshot manifest of a portable PRG, or None if absent."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        if PORTABLE_MEMBER not in archive.namelist():
            return None
        if archive.getinfo(PORTABLE_MEMBER).file_size > MAX_PORTABLE_BYTES:
            raise ValueError('文档快照过大')
        manifest = json.loads(archive.read(PORTABLE_MEMBER).decode('utf-8'))
    if not isinstance(manifest, dict) or manifest.get('schema') != PORTABLE_SCHEMA or manifest.get('version') != 1:
        raise ValueError('不支持的文档快照版本')
    documents = manifest.get('documents')
    if not isinstance(documents, dict):
        raise ValueError('无效文档快照')
    for key, snapshot in documents.items():
        normalize_document_id(key)
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get('content'), str) \
                or snapshot.get('format_type') != 'plate' or not isinstance(snapshot.get('title', ''), str):
            raise ValueError('无效文档快照')
    return manifest


def replace_members(content: bytes, replacements: dict[str, bytes | None]) -> bytes:
    """Rewrite ZIP members verbatim; None removes a member."""
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as original, zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for info in original.infolist():
            if info.filename not in replacements:
                archive.writestr(info, original.read(info.filename))
        for name, value in replacements.items():
            if value is not None:
                archive.writestr(name, value)
    return output.getvalue()


def collect_snapshots(objects: dict[str, dict], read: Callable[[str], dict | None]) -> tuple[dict[str, dict], list[str]]:
    """Snapshot each referenced document through `read` (which enforces ACL).

    `read` returns None for documents the exporter cannot read; only their IDs,
    already present in the graph, are reported as unavailable.
    """
    snapshots, unavailable = {}, []
    for ref in sorted(set(graph_refs(objects).values()), key=int):
        snapshot = read(ref)
        if snapshot is None:
            unavailable.append(ref)
        else:
            snapshots[ref] = snapshot
    return snapshots, unavailable
