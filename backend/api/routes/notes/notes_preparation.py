"""Preparation-only API. There is deliberately no business execution endpoint."""
from typing import Literal
import io
import json
import zipfile
import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

from backend.core.access.auth import get_current_active_user
from backend.core.access.feature_access_guard import require_feature_access_dependency
from backend.core.notes.preparation import PreparationStore, collect_sources
from backend.core.services.gateway_snapshots import accepts_local_gateway_snapshot, uses_safe_json_numbers
from backend.db import get_session
from backend.models import User

router = APIRouter(dependencies=[Depends(require_feature_access_dependency("notes.preparation"))])
PREPARATION_OVERVIEW_MEDIA_TYPE = "application/vnd.codeyun.preparation-overview-snapshot+json"
PREPARATION_EVIDENCE_MEDIA_TYPE = "application/vnd.codeyun.preparation-evidence-snapshot+json"
PREPARATION_VIEW_MAX_BYTES = 8 * 1024 * 1024


class ReviewLabel(BaseModel):
    decision: Literal["pending", "interested", "deferred", "dismissed"]
    human_note: str = Field(default="", max_length=10000)


@router.get("")
def overview(user: User = Depends(get_current_active_user), *, request: Request = None):
    store = PreparationStore(user.id)
    # The HTTP adapter can hot-load before the shared store is restarted.
    reader = getattr(store, "overview_inputs", None)
    if reader is None or request is None or not accepts_local_gateway_snapshot(request, PREPARATION_OVERVIEW_MEDIA_TYPE):
        return store.overview()
    inputs = reader()
    if _overview_inputs_are_compatible(inputs):
        candidate = _view_snapshot(inputs, PREPARATION_OVERVIEW_MEDIA_TYPE)
        if candidate is not None:
            return candidate
    return store.render_overview(inputs)


def _overview_inputs_are_compatible(inputs: dict) -> bool:
    return all(
        isinstance(packet["snapshot_id"], str) and isinstance(packet["created_at"], (int, float))
        and all(isinstance(key, str) for key in packet["evidence_ids"])
        for packet in inputs["packets"]
    ) and all(
        value is None or isinstance(value, str)
        for hashes in (inputs["latest_hashes"], *inputs["snapshot_hashes"].values())
        for value in hashes.values()
    )


def _view_snapshot(payload: dict, media_type: str) -> JSONResponse | None:
    if not uses_safe_json_numbers(payload):
        return None
    try:
        candidate = JSONResponse(payload, media_type=media_type)
    except (TypeError, ValueError):
        return None
    return candidate if len(candidate.body) <= PREPARATION_VIEW_MAX_BYTES else None


@router.post("/snapshot")
def snapshot(session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    # FastAPI runs this synchronous handler in its pool, keeping long scans off
    # the live application's event loop.
    sources, coverage = asyncio.run(collect_sources(session, user))
    result = PreparationStore(user.id).cache_snapshot(sources, coverage)
    return {"id": result["id"], "coverage": coverage, "source_count": len(sources)}


@router.get("/snapshots/{snapshot_id}")
def read_snapshot(snapshot_id: str, evidence_ids: list[str] | None = Query(default=None),
                  user: User = Depends(get_current_active_user), *, request: Request = None):
    try:
        result = PreparationStore(user.id).snapshot(snapshot_id)
    except ValueError:
        result = None
    if result is None:
        raise HTTPException(404, "快照不存在")
    if evidence_ids is not None:
        if request is not None and accepts_local_gateway_snapshot(request, PREPARATION_EVIDENCE_MEDIA_TYPE):
            candidate = _view_snapshot({"snapshot": result, "evidence_ids": evidence_ids}, PREPARATION_EVIDENCE_MEDIA_TYPE)
            if candidate is not None:
                return candidate
        selected = set(evidence_ids)
        result["sources"] = [source for source in result["sources"] if source["id"] in selected]
    return result


@router.patch("/packets/{packet_id}")
def review(packet_id: str, body: ReviewLabel, user: User = Depends(get_current_active_user)):
    try:
        return PreparationStore(user.id).decision(packet_id, body.decision, body.human_note)
    except KeyError:
        raise HTTPException(404, "筹备包不存在")


@router.get("/export")
def export(user: User = Depends(get_current_active_user)):
    store = PreparationStore(user.id)
    result = store.overview()
    snapshot_ids = {item["snapshot_id"] for item in result["packets"]}
    snapshot_ids.update(revision["snapshot_id"] for item in result["packets"]
                        for revision in item.get("history", []) if revision.get("snapshot_id"))
    if result["snapshot"]:
        snapshot_ids.add(result["snapshot"]["id"])
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("preparation.json", json.dumps(result, ensure_ascii=False))
        for identity in sorted(snapshot_ids):
            archive.writestr(f"snapshots/{identity}.json", json.dumps(store.snapshot(identity), ensure_ascii=False))
    return Response(output.getvalue(), media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="note-preparation.zip"'})
