from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlmodel import Session, select

from backend.core.settings import get_settings
from backend.core.services.gateway_snapshots import accepts_local_gateway_snapshot, uses_safe_json_numbers
from backend.core.services.gateway_files import gateway_file_response
from backend.core.pokemon_tcg.catalog_snapshot import (
    SNAPSHOT_MAX_BYTES, card_search_text, card_sort_key, card_type_key, read_encoded_card_rows,
)
from backend.db import get_session
from backend.models import PokemonTcgCardRecord


DATASET_ID = "childhood_base_jungle_fossil_rocket"
TCG_META_MEDIA_TYPE = "application/vnd.codeyun.tcg-meta-snapshot+json"
TCG_CARDS_MEDIA_TYPE = "application/vnd.codeyun.tcg-cards-snapshot+json"
TCG_IMAGE_MEDIA_TYPE = "application/vnd.codeyun.tcg-image-file+json"
router = APIRouter()

TYPE_LABELS = {
    "{ G }": "草",
    "{ R }": "火",
    "{ W }": "水",
    "{ L }": "雷",
    "{ P }": "超",
    "{ F }": "斗",
    "{ C }": "无",
}


def _dataset_root() -> Path:
    return get_settings().data_dir / "pokemon_tcg" / DATASET_ID


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=500, detail=f"数据快照损坏：{path.name}") from exc


def _cards() -> list[dict[str, Any]]:
    data = _read_json(_dataset_root() / "raw_cards.json", [])
    if not isinstance(data, list):
        raise HTTPException(status_code=500, detail="raw_cards.json 不是列表")
    return [item for item in data if isinstance(item, dict)]


def _db_cards(session: Session) -> list[dict[str, Any]]:
    records = session.exec(
        select(PokemonTcgCardRecord).where(PokemonTcgCardRecord.dataset_id == DATASET_ID)
    ).all()
    cards: list[dict[str, Any]] = []
    for record in records:
        raw = dict(record.raw_json or {})
        raw["zh"] = dict(record.zh_json or {})
        raw["_storage"] = "database"
        cards.append(raw)
    return cards


def _type_counts(cards: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    counts: dict[str, dict[str, Any]] = {}
    for card in cards:
        key = card_type_key(card) or "none"
        if key not in counts:
            counts[key] = {
                "key": key,
                "label": TYPE_LABELS.get(key, "无属性"),
                "count": 0,
            }
        counts[key]["count"] += 1
    return counts


def _catalog_snapshot(data: dict[str, Any], media_type: str) -> JSONResponse | None:
    if not uses_safe_json_numbers(data):
        return None
    try:
        response = JSONResponse(data, media_type=media_type)
    except (TypeError, ValueError):
        return None
    return response if len(response.body) <= SNAPSHOT_MAX_BYTES else None


@router.get("/meta", response_model=dict[str, Any])
def get_pokemon_tcg_meta(session: Session = Depends(get_session), *,
                         request: Request = None) -> dict[str, Any] | JSONResponse:
    root = _dataset_root()
    manifest = _read_json(root / "manifest.json", {})
    progress = _read_json(root / "progress.json", {})
    db_cards = _db_cards(session)
    cards = db_cards or _cards()
    metadata = {
        "dataset_id": DATASET_ID,
        "root": str(root),
        "manifest": manifest,
        "progress": progress,
        "storage": "database" if db_cards else "snapshot",
        "translation": {
            "available": bool(db_cards),
            "version": str(db_cards[0].get("zh", {}).get("translation_version") or "") if db_cards else "",
        },
    }
    if request is not None and accepts_local_gateway_snapshot(request, TCG_META_MEDIA_TYPE):
        snapshot = _catalog_snapshot({
            "metadata": metadata, "labels": TYPE_LABELS,
            "rows": [(str(card.get("set_slug") or "unknown"), card_type_key(card) or "none") for card in cards],
        }, TCG_META_MEDIA_TYPE)
        if snapshot is not None:
            return snapshot
    set_counts: dict[str, int] = {}
    for card in cards:
        set_slug = str(card.get("set_slug") or "unknown")
        set_counts[set_slug] = set_counts.get(set_slug, 0) + 1
    return {**metadata, "card_count": len(cards), "set_counts": set_counts, "type_counts": _type_counts(cards)}


@router.get("/cards", response_model=dict[str, Any])
def list_pokemon_tcg_cards(
    q: str = "",
    set_slug: str = Query("", alias="set"),
    type_key: str = Query("", alias="type"),
    page: int = Query(1, ge=1),
    page_size: int = Query(60, ge=1, le=240),
    session: Session = Depends(get_session),
    *,
    request: Request = None,
) -> dict[str, Any] | Response:
    query = q.strip().lower()
    if (request is not None and accepts_local_gateway_snapshot(request, TCG_CARDS_MEDIA_TYPE)
            and uses_safe_json_numbers(page)):
        rows = read_encoded_card_rows(session, DATASET_ID, _dataset_root() / "raw_cards.json")
        if rows is not None:
            controls = json.dumps({"query": query, "set_slug": set_slug, "type_key": type_key,
                                   "page": page, "page_size": page_size},
                                  separators=(",", ":")).encode("ascii")
            body = b''.join((controls[:-1], b',"rows":', rows, b'}'))
            if len(body) <= SNAPSHOT_MAX_BYTES:
                return Response(body, media_type=TCG_CARDS_MEDIA_TYPE)
    cards = _db_cards(session) or _cards()
    filtered = [
        card
        for card in cards
        if (not set_slug or card.get("set_slug") == set_slug)
        and (not type_key or (type_key == "none" and not card_type_key(card)) or card_type_key(card) == type_key)
        and (not query or query in card_search_text(card))
    ]
    filtered.sort(key=card_sort_key)
    start = (page - 1) * page_size
    items = filtered[start:start + page_size]
    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": len(filtered),
    }


def pokemon_tcg_image_root() -> Path:
    """Configured image boundary shared by the provider and the Node release."""
    return _dataset_root() / "images"


@router.get("/images/{relative_path:path}", response_model=None)
def get_pokemon_tcg_image(relative_path: str, *, request: Request = None) -> FileResponse | JSONResponse:
    root = pokemon_tcg_image_root().resolve(strict=False)
    target = (root / relative_path).resolve(strict=False)
    if root not in target.parents and target != root:
        raise HTTPException(status_code=400, detail="图片路径非法")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="图片不存在")
    return gateway_file_response(request, target, root, TCG_IMAGE_MEDIA_TYPE)
