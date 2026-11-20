"""Authenticated PG library: global IDs, owner-scoped paths, atomic revision writes.

Import is idempotent by parent/name; it never overwrites an existing file. This API
also serves the local import CLI, so ownership and numbering have one authority.
Node bodies may be references to independent documents (project_graph_documents.py);
ordinary reads/saves/copies carry references only, never document bodies.
"""
from __future__ import annotations
from backend.core.project_graph.files import (
    AccessUpdate,
    ChangeEntry,
    CreateEntry,
    MERGE_ATTEMPTS,
    ResourceOperation,
    WriteContent,
    _file_created_at,
    access_payload,
    copy_source,
    decode_content,
    metadata,
    new_graphs_in_object_storage,
    normalized_name,
    owned,
    parent_folder,
    role_of,
    shareable,
    store_new_graph_as_objects,
    with_node_times,
)
import backend.core.project_graph.files as application

import base64
import io
import time
import unicodedata
import uuid
import zipfile
from contextlib import AsyncExitStack
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response, Query
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import load_only
from sqlmodel import Session, select

from backend.core.access.auth import get_current_active_user
from backend.core.resources.identity import allocate_resource_id, RESOURCE_TYPE_GRAPH
from backend.core.access.resource_access import AUTHENTICATED, grant_capabilities, ordered, role_of as capability_role
from backend.core.resources.catalog import resource_role, ROLE_RANK
from backend.db import get_session
from backend.models import AppSetting, GraphResource, ResourceIdentity, ResourceAccessGrant, User
from backend.core.collaboration.objects import ObjectHead, read_objects, rooms
from backend.core.project_graph.collaboration import GraphRoom
from backend.core.project_graph.codec import export_prg, import_prg
from backend.core.project_graph.merge import MergeConflict, merge_prg
from backend.core.project_graph.node_timestamps import complete_node_timestamps

router = APIRouter()


@router.get('')
def list_entries(session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    # Listing must not load PRG content/original blobs, even for very large files.
    return application.list_entries(session=session, user=user)


@router.post('')
def create_entry(body: CreateEntry, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """Create a folder or graph file from uploaded bytes, or copy a graph (`sourceId`).

    Uploaded bytes are untrusted: document references without a portable
    snapshot become unresolved (see restore_portable_documents). Only the
    server copy keeps references, because it reads this instance's own graph.
    """
    return application.create_entry(body=body, session=session, user=user)


@router.post('/operations')
async def operate_resources(body: ResourceOperation, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """Apply one explorer command atomically, including selected folder subtrees.

    Nested selections are collapsed to their selected ancestor. Copy allocates new
    identities and snapshots collaboration content; grants are
    not copied. Move rejects collisions; copy chooses a free sibling name.
    """
    return await application.operate_resources(body=body, session=session, user=user)


@router.get('/{resource_id}')
async def read_entry(resource_id: int, content: bool = Query(True), *, session: Session = Depends(get_session),
                     user: User = Depends(get_current_active_user)):
    """Graph metadata and its PRG. `content=false` skips building the PRG for an
    object-stored graph (its editor initializes from the collaboration snapshot);
    ordinary PRG files always return their content."""
    return await application.read_entry(resource_id=resource_id, content=content, session=session, user=user)


@router.get('/{resource_id}/head')
def head_entry(resource_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """Cheap change probe for open editors: revision and access, never the PRG blob."""
    return application.head_entry(resource_id=resource_id, session=session, user=user)


@router.get('/{resource_id}/original')
def original_entry(resource_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """Owner-only backup of the originally uploaded bytes.

    It can predate promotions of inline bodies into independent documents, so
    graph grantees (who may lack access to those documents) cannot read it.
    """
    return application.original_entry(resource_id=resource_id, session=session, user=user)


@router.get('/{resource_id}/access')
def get_access(resource_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    return application.get_access(resource_id=resource_id, session=session, user=user)


@router.put('/{resource_id}/access')
def update_access(resource_id: int, body: AccessUpdate, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    return application.update_access(resource_id=resource_id, body=body, session=session, user=user)


@router.put('/{resource_id}/content')
def write_content(resource_id: int, body: WriteContent, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """CAS write. A stale save carrying baseContent merges into the latest revision.

    Only a merged response contains `content` (with `merged: true`): the canonical
    bytes now stored, which the client should adopt as its new base.
    """
    return application.write_content(resource_id=resource_id, body=body, session=session, user=user)


@router.patch('/{resource_id}')
def change_entry(resource_id: int, body: ChangeEntry, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    return application.change_entry(resource_id=resource_id, body=body, session=session, user=user)


@router.delete('/{resource_id}')
def delete_entry(resource_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_active_user),
                 expectedRevision: int | None = Query(default=None, ge=0)):
    return application.delete_entry(resource_id=resource_id, session=session, user=user, expectedRevision=expectedRevision)
