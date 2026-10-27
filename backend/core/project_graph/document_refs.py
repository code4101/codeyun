"""Graph → document references. A graph stores a document's identity, never its body.

Public contract (stable): a node references an independent document iff its
native ``details`` value is exactly one block::

    {"type": "codeyun-document-ref", "resource": "note", "id": "<public numeric id>",
     "children": [{"text": ""}]}

Riding on ``details`` keeps the reference inside PG's own serialization, so
undo/redo, copy/paste, collaboration leases, CAS saves and three-way merges
carry it without any upstream serializer patch. Anything else in ``details`` is
legacy inline body (still readable, promotable on demand).

An unresolved reference (document unknown here, e.g. portable import without
a snapshot) has no ``id`` and never binds a local document::

    {"type": "codeyun-document-ref", "resource": "note", "unresolved": true,
     "originId": "<foreign id, optional>", "children": [{"text": ""}]}

The marker type is reserved: it is valid only as the single canonical block of
a node (``details_kind``). Mixed or malformed markers are rejected on every
write path, and a node that is a reference cannot be turned back into an
inline body by a save or collaboration commit (``reinlined_nodes``): that is a
stale edit or undo past a promotion and is a 409 conflict.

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
# Snapshots keep the document's own body format; nothing is converted.
SNAPSHOT_FORMATS = ('plate', 'html', 'markdown')
# Collaboration mutation IDs of server reference edits (create/promote/link/detach).
REFERENCE_MUTATION_PREFIX = 'doc-ref-'


def normalize_document_id(value: Any) -> str:
    text = str(value if value is not None else '').strip()
    if not text.isdecimal() or int(text) <= 0 or len(text) > 18:
        raise ValueError('无效文档 ID')
    return str(int(text))


def ref_details(document_id: Any) -> list[dict]:
    return [{'type': REF_TYPE, 'resource': RESOURCE, 'id': normalize_document_id(document_id),
             'children': [{'text': ''}]}]


def unresolved_details(origin_id: Any = None) -> list[dict]:
    """Reference whose document is unknown on this instance (e.g. a portable
    import without a snapshot). It has no ``id``, so it never binds a local
    document; ``originId`` is informational only."""
    block = {'type': REF_TYPE, 'resource': RESOURCE, 'unresolved': True, 'children': [{'text': ''}]}
    if origin_id is not None:
        block['originId'] = normalize_document_id(origin_id)
    return [block]


def _canonical_ref_block(block: Any) -> str | None:
    """'linked' / 'unresolved' for an exact reference block; None otherwise."""
    if not isinstance(block, dict) or block.get('type') != REF_TYPE:
        return None
    if block.get('resource') != RESOURCE or block.get('children') != [{'text': ''}]:
        return None
    if block.get('unresolved') is True:
        if set(block) - {'type', 'resource', 'unresolved', 'originId', 'children'}:
            return None
        origin = block.get('originId')
        if origin is not None and (not isinstance(origin, str) or _canonical(origin) != origin):
            return None
        return 'unresolved'
    if set(block) != {'type', 'resource', 'id', 'children'}:
        return None
    ref = block.get('id')
    return 'linked' if isinstance(ref, str) and _canonical(ref) == ref else None


def _canonical(value: str) -> str | None:
    try:
        return normalize_document_id(value)
    except ValueError:
        return None


def _contains_ref_marker(value: Any) -> bool:
    if isinstance(value, list):
        return any(_contains_ref_marker(item) for item in value)
    if isinstance(value, dict):
        return value.get('type') == REF_TYPE or any(_contains_ref_marker(item) for item in value.values())
    return False


def details_kind(details: Any) -> str:
    """Classify a node ``details`` value: 'none' | 'inline' | 'linked' | 'unresolved'.

    The reference marker type is reserved: it is only valid as the single
    canonical block of a node. Any other occurrence (mixed with body blocks,
    nested, non-canonical ID, extra keys) raises ValueError, so it can never be
    persisted and silently lose the reference identity.
    """
    if not details:
        return 'none'
    if not isinstance(details, list):
        return 'inline'  # Not a Plate list; legacy/unknown values are left to their owners.
    if len(details) == 1 and isinstance(details[0], dict) and details[0].get('type') == REF_TYPE:
        kind = _canonical_ref_block(details[0])
        if kind is None:
            raise ValueError('无效文档引用块')
        return kind
    if _contains_ref_marker(details):
        raise ValueError('文档引用块不能与正文混合')
    return 'inline'


def _details_of(node: Any):
    return node.get('details') if isinstance(node, dict) else None


def _kind(node: Any) -> str | None:
    try:
        return details_kind(_details_of(node))
    except ValueError:
        return None


def document_ref(node: Any) -> str | None:
    """Referenced document ID of a node object, or None (also for unresolved/malformed)."""
    return _details_of(node)[0]['id'] if _kind(node) == 'linked' else None


def unresolved_origin(node: Any) -> str | None:
    """``originId`` of an unresolved reference ('' when absent), or None if not unresolved."""
    return _details_of(node)[0].get('originId', '') if _kind(node) == 'unresolved' else None


def inline_details(node: Any) -> list | None:
    """Legacy inline body (non-empty, not any reference form), or None."""
    return _details_of(node) if _kind(node) == 'inline' else None


def node_state(node: Any) -> str:
    """'none' | 'inline' | 'linked' | 'unresolved' | 'invalid'."""
    return _kind(node) or 'invalid'


def is_node(key: str, value: Any) -> bool:
    return not key.startswith('@') and isinstance(value, dict)


GALLERY_ITEM = '@gallery:item:'


def graph_refs(objects: dict[str, dict]) -> dict[str, str]:
    """object path → document ID for referencing stage and gallery-item nodes.

    Stage nodes use their UUID; gallery nodes use ``<item key>/<node UUID>``.
    """
    return {path: ref for path, node in graph_nodes(objects).items() if (ref := document_ref(node))}


def graph_nodes(objects: dict[str, dict]) -> dict[str, dict]:
    """object path → node for stage nodes and gallery-item nodes (same paths as graph_refs)."""
    result = {key: value for key, value in objects.items() if is_node(key, value)}
    for key, value in objects.items():
        if key.startswith(GALLERY_ITEM) and isinstance(value, dict) and isinstance(value.get('objects'), dict):
            result.update({f'{key}/{node_id}': node for node_id, node in value['objects'].items()
                           if is_node(node_id, node)})
    return result


def validate_refs(objects: dict[str, dict]) -> None:
    """Raise ValueError if any node carries a mixed or malformed reserved reference."""
    for path, node in graph_nodes(objects).items():
        try:
            details_kind(_details_of(node))
        except ValueError as exc:
            raise ValueError(f'节点 {path}：{exc}') from exc


def reinlined_nodes(before: dict[str, dict], after: dict[str, dict]) -> list[str]:
    """Paths of nodes that were a reference (linked/unresolved) in `before` and
    hold an inline body in `after`.

    Such a transition is a stale edit or an undo past a promotion: the body now
    lives in the independent document, so writing it back inline would fork it.
    Detaching (→ none), re-linking, and deleting a node remain allowed.
    """
    old = graph_nodes(before)
    return sorted(path for path, node in graph_nodes(after).items()
                  if _kind(old.get(path)) in {'linked', 'unresolved'} and _kind(node) == 'inline')


def rewrite_refs(objects: dict[str, dict], mapping: dict[str, str],
                 keep: Callable[[str], bool] | None = None) -> dict[str, dict]:
    """Copy with references remapped (old document ID → new).

    Without `keep`, unmapped references stay unchanged. With `keep`, an
    unmapped reference survives only if ``keep(id)``; otherwise it becomes an
    unresolved reference (no ID), so a foreign ID can never bind a local document.
    """
    def remap(node):
        ref = document_ref(node)
        if ref in mapping:
            return {**copy.deepcopy(node), 'details': ref_details(mapping[ref])}
        if ref is not None and keep is not None and not keep(ref):
            return {**copy.deepcopy(node), 'details': unresolved_details(ref)}
        return node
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
        if not isinstance(key, str) or _canonical(key) != key:
            raise ValueError('文档快照 ID 必须为规范数字')  # Aliases like "01"/"1" would duplicate documents.
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get('content'), str) \
                or snapshot.get('format_type') not in SNAPSHOT_FORMATS or not isinstance(snapshot.get('title', ''), str):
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
