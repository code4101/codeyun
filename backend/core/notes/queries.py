"""Stable note reads shared by HTTP and preparation jobs; permissions unchanged."""
from backend.core.notes.management import _get_accessible_note
from backend.core.notes.mutations import _active_note_condition, serialize_note_read as _serialize_note_read
from typing import Any, Iterable, Optional
from fastapi import HTTPException
from sqlmodel import Session, select, func, or_
from backend.core.notes.merge import merge_metadata
from backend.models import NoteNode, NoteEdge, User
from backend.core.notes.access import note_to_list_response_dict
from backend.core.notes.progress import is_note_system_custom_field_key
from backend.core.notes.refs import load_notes_by_refs, note_public_id, note_ref_aliases

def _serialize_note_list(note: NoteNode, current_user: User) -> dict[str, Any]:
    return note_to_list_response_dict(note, current_user)


def _note_edge_ref_set(notes: Iterable[NoteNode]) -> set[str]:
    refs: set[str] = set()
    for note in notes:
        refs.update(note_ref_aliases(note))
    return refs


def get_note(
    note_id: str,
    current_user: User,
    session: Session
):
    """
    Get a specific note.
    """
    note = _get_accessible_note(note_id, current_user, session)
    if not note:
        archived = _get_accessible_note(note_id, current_user, session, include_deleted=True)
        merged = (merge_metadata(archived, '_merged_into', {})
                  if archived and archived.deleted_at else {})
        canonical = _get_accessible_note(str(merged.get('target_id', '')), current_user, session)
        if canonical and archived.user_id == canonical.user_id:
            from fastapi.responses import RedirectResponse
            return RedirectResponse(f'/api/notes/{note_public_id(canonical)}', status_code=307)
        raise HTTPException(status_code=404, detail="Note not found")
    note_refs = note_ref_aliases(note)
    
    # Calculate edge count
    edge_count = session.exec(
        select(func.count()).select_from(NoteEdge).where(
            NoteEdge.user_id == note.user_id,
            or_(NoteEdge.source_id.in_(note_refs), NoteEdge.target_id.in_(note_refs))
        )
    ).one()
    
    # Calculate out_degree (for Satellite mode)
    out_degree = session.exec(
        select(func.count()).select_from(NoteEdge).where(
            NoteEdge.user_id == note.user_id,
            NoteEdge.source_id.in_(note_refs)
        )
    ).one()

    # --- Inherited Custom Fields Logic ---
    # 1. Fetch direct parents (incoming edges)
    direct_parent_edges = session.exec(
        select(NoteEdge).where(
            NoteEdge.user_id == note.user_id,
            NoteEdge.target_id.in_(note_refs)
        )
    ).all()
    
    parent_ids = [e.source_id for e in direct_parent_edges]
    
    # 2. Fetch parent nodes
    parent_nodes = list({note_public_id(parent): parent for parent in load_notes_by_refs(session, note.user_id, parent_ids).values()}.values()) if parent_ids else []

    # 3. Ancestors (Simplified: just one level up for now or BFS for full ancestors?)
    # User asked for "Direct Parent" and "Other Indirect Ancestors".
    # For performance, let's go up 2-3 levels or fetch all reachable ancestors?
    # Fetching all ancestors in a graph can be heavy.
    # Let's implement a limited BFS upstream (e.g., max depth 3) to find ancestors.
    
    ancestor_fields = {} # Key -> [Key, Type, Value]
    direct_parent_fields = {} # Key -> [Key, Type, Value]
    
    # Process Direct Parents first
    for p_node in parent_nodes:
        if p_node.custom_fields:
            if isinstance(p_node.custom_fields, list):
                for field_item in p_node.custom_fields:
                    # field_item is [key, type, value] or {"key":...} (if old format lingers?)
                    # We migrated, so assume list [k, t, v]
                    if isinstance(field_item, list) and len(field_item) >= 3:
                        k, t, v = field_item[0], field_item[1], field_item[2]
                        if is_note_system_custom_field_key(k):
                            continue
                        direct_parent_fields[k] = [k, t, v]
            elif isinstance(p_node.custom_fields, dict):
                # Fallback for unmigrated (shouldn't happen if migration ran)
                for k, v in p_node.custom_fields.items():
                    if is_note_system_custom_field_key(k):
                        continue
                    direct_parent_fields[k] = [k, "string", v]
    
    # Process Ancestors (BFS Upstream)
    # We already have parents. Let's find their parents.
    visited_ancestors = {note_public_id(parent) for parent in parent_nodes}
    queue = sorted(_note_edge_ref_set(parent_nodes))
    max_depth = 3 # Limit depth to prevent performance issues
    current_depth = 0
    
    while queue and current_depth < max_depth:
        # Get next level parents
        next_level_ids = []
        if queue:
            # Find edges where target is in queue (incoming to current level)
            upstream_edges = session.exec(
                select(NoteEdge).where(
                    NoteEdge.user_id == note.user_id,
                    NoteEdge.target_id.in_(queue)
                )
            ).all()
            
            source_ref_map = load_notes_by_refs(session, note.user_id, [edge.source_id for edge in upstream_edges])
            new_ancestor_nodes: list[NoteNode] = []
            for edge in upstream_edges:
                source_note = source_ref_map.get(str(edge.source_id))
                if source_note is None:
                    continue
                source_id = note_public_id(source_note)
                if source_id not in visited_ancestors and source_id != note_public_id(note):
                    visited_ancestors.add(source_id)
                    new_ancestor_nodes.append(source_note)
            
            if new_ancestor_nodes:
                for anc_node in new_ancestor_nodes:
                    if anc_node.custom_fields:
                        if isinstance(anc_node.custom_fields, list):
                            for field_item in anc_node.custom_fields:
                                if isinstance(field_item, list) and len(field_item) >= 3:
                                    k, t, v = field_item[0], field_item[1], field_item[2]
                                    if is_note_system_custom_field_key(k):
                                        continue
                                    ancestor_fields[k] = [k, t, v]
                        elif isinstance(anc_node.custom_fields, dict):
                            for k, v in anc_node.custom_fields.items():
                                if is_note_system_custom_field_key(k):
                                    continue
                                ancestor_fields[k] = [k, "string", v]
                
                queue = sorted(_note_edge_ref_set(new_ancestor_nodes))
            else:
                queue = []
        current_depth += 1

    # Remove keys from ancestor_fields that are already in direct_parent_fields
    # User wants: 1. Own, 2. Direct Parent (but not own), 3. Indirect (but not own or direct)
    
    # We will return these as separate Lists (of Lists) in the response.
    # We need to filter out duplicates.
    
    # Direct fields are prioritized over Ancestor fields
    final_direct_fields = []
    final_ancestor_fields = []
    
    # But wait, frontend also checks against "Own" fields.
    # The API just returns parents/ancestors. Frontend does the "Own" check?
    # No, API should probably filter? Or return raw context?
    # Previous implementation returned raw context for parents/ancestors, frontend filtered against own.
    # Let's keep that.
    
    # Convert dicts back to lists
    final_direct_fields = list(direct_parent_fields.values())
    
    # Filter ancestors: if in direct, remove from ancestor
    for k in list(ancestor_fields.keys()):
        if k in direct_parent_fields:
            del ancestor_fields[k]
            
    final_ancestor_fields = list(ancestor_fields.values())
    
    return _serialize_note_read(
        note,
        current_user,
        edge_count=edge_count,
        out_degree=out_degree,
        inherited_fields={
            "direct": final_direct_fields,
            "ancestors": final_ancestor_fields,
        },
    )


def list_notes(
    *,
    current_user: User,
    session: Session,
    skip: int = 0,
    limit: int = 128, # Default to 128 as requested
    created_start: Optional[float] = None,
    created_end: Optional[float] = None,
    updated_start: Optional[float] = None,
    updated_end: Optional[float] = None,
):
    """
    Retrieve notes for the current user.
    Supports filtering by start_at (mapped from created_*) and update time range.
    Default limit is 128.
    """
    query = select(NoteNode).where(NoteNode.user_id == current_user.id).where(_active_note_condition())
    
    # Apply Time Filters
    # Note: 'created_start/end' params now filter by 'start_at' field
    if created_start is not None:
        query = query.where(NoteNode.start_at >= created_start)
    if created_end is not None:
        query = query.where(NoteNode.start_at <= created_end)
        
    if updated_start is not None:
        query = query.where(NoteNode.updated_at >= updated_start)
    if updated_end is not None:
        query = query.where(NoteNode.updated_at <= updated_end)
        
    # Order by updated_at desc to get the "latest" ones first
    query = query.order_by(NoteNode.updated_at.desc())
    
    statement = query.offset(skip).limit(limit)
    notes = session.exec(statement).all()
    return [_serialize_note_list(note, current_user) for note in notes]
