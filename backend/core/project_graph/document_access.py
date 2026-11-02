"""Graphs lend their sharing to the documents their nodes reference.

A document referenced by a graph is readable/editable by the graph's grantees
(查看/编辑, never 管理). Only graphs of the document's own owner count, so
referencing somebody else's document never shares it further. The document's
own grants override the inherited ones per subject (see resource_access).
"""
from __future__ import annotations

from collections import OrderedDict

from sqlalchemy import String, cast
from sqlalchemy.orm import load_only
from sqlmodel import Session, select

from backend.core.access.resource_access import Capabilities, grant_capabilities, merge_inherited
from backend.core.collaboration.objects import ObjectHead, read_objects
from backend.core.project_graph import document_refs as refs
from backend.core.project_graph.codec import import_prg
from backend.models import GraphResource, NoteNode, ResourceAccessGrant

RESOURCE_TYPE_GRAPH = 'project_graph'
_REFS_CACHE: OrderedDict[tuple[int, int, int], frozenset[str]] = OrderedDict()
_REFS_CACHE_SIZE = 512


def graph_document_refs(session: Session, entry: GraphResource) -> frozenset[str]:
    """Document IDs referenced by a graph's stage and gallery nodes, cached per revision."""
    head = session.get(ObjectHead, entry.id)
    key = (entry.id, int(entry.revision or 0), head.revision if head is not None else -1)
    cached = _REFS_CACHE.get(key)
    if cached is not None:
        _REFS_CACHE.move_to_end(key)
        return cached
    try:
        if head is not None:
            objects = read_objects(session, entry.id)
        else:
            objects = import_prg(entry.content) if entry.content else {}
        result = frozenset(refs.graph_refs(objects).values())
    except Exception:  # A malformed graph lends nothing.
        result = frozenset()
    _REFS_CACHE[key] = result
    while len(_REFS_CACHE) > _REFS_CACHE_SIZE:
        _REFS_CACHE.popitem(last=False)
    return result


def lending_graphs(session: Session, note: NoteNode, subjects: list[str] | None = None) -> list[tuple[GraphResource, dict[str, Capabilities]]]:
    """Graphs of the note's owner that reference it, with their grants.

    With ``subjects`` only graphs granting one of them are inspected, which keeps
    per-request access checks to a single indexed query in the common case.
    """
    if not note.numeric_id or note.user_id is None:
        return []
    query = select(ResourceAccessGrant, GraphResource).join(
        GraphResource, ResourceAccessGrant.resource_id == cast(GraphResource.id, String)
    ).where(ResourceAccessGrant.resource_type == RESOURCE_TYPE_GRAPH, GraphResource.owner_id == note.user_id,
            GraphResource.kind == 'document', GraphResource.deleted == False).options(  # noqa: E712
        # The PRG blob is loaded only on a refs cache miss.
        load_only(GraphResource.id, GraphResource.title, GraphResource.owner_id, GraphResource.revision))
    if subjects is not None:
        query = query.where(ResourceAccessGrant.subject_key.in_(subjects))
    graphs: dict[int, tuple[GraphResource, dict[str, Capabilities]]] = {}
    for grant, entry in session.exec(query).all():
        caps = grant_capabilities(grant.role, grant.capabilities)
        if caps is not None:
            graphs.setdefault(entry.id, (entry, {}))[1][grant.subject_key] = caps
    target = str(note.numeric_id)
    return [(entry, grants) for entry, grants in graphs.values() if target in graph_document_refs(session, entry)]


def inherited_grants(session: Session, note: NoteNode, subjects: list[str] | None = None) -> dict[str, Capabilities]:
    return merge_inherited(grants for _, grants in lending_graphs(session, note, subjects))
