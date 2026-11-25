from __future__ import annotations

import math
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse

from backend.core.access.feature_access_guard import require_feature_access_dependency
from backend.core.runtime.volcano_catalog_projection import project_volcano_catalog
from backend.core.volcano_princess.catalog import (
    find_audio_entry,
    get_audio_media_path,
    get_theater_image_path,
    load_audio_catalog,
    load_theater_catalog,
)


router = APIRouter()
PROJECTION_HEADER = 'X-CodeYun-Volcano-Catalog'
_AUDIO_ACCESS = Depends(require_feature_access_dependency('volcano-princess.audio'))
_THEATER_ACCESS = Depends(require_feature_access_dependency('volcano-princess.theater'))
_ACCESS_HEADERS = {'Cache-Control': 'private, no-cache', 'Vary': 'Authorization'}


def _projection(response: Response, kind: str, **query: Any) -> dict[str, Any] | None:
    response.headers.update(_ACCESS_HEADERS)
    result = project_volcano_catalog(kind, **query)
    if result is None:
        response.headers[PROJECTION_HEADER] = 'python'
        return None
    status, body = result
    if status == 404:
        raise HTTPException(status, body['detail'], headers={**_ACCESS_HEADERS, PROJECTION_HEADER: 'typescript'})
    response.headers[PROJECTION_HEADER] = 'typescript'
    return body


@router.get("/theater", dependencies=[_THEATER_ACCESS])
def get_theater_catalog(response: Response) -> dict[str, Any]:
    projected = _projection(response, 'theater')
    if projected is not None:
        return projected
    catalog = load_theater_catalog()
    source = dict(catalog.get("source") or {})
    source.pop("game_root", None)
    return {
        "generated_at": catalog.get("generated_at"),
        "source": source,
        "summary": dict(catalog.get("summary") or {}),
        "mechanics": dict(catalog.get("mechanics") or {}),
        "images": [
            {
                **dict(row),
                "media_url": f"/api/volcano-princess/theater/images/{row.get('id')}",
            }
            for row in catalog.get("images") or []
            if isinstance(row, dict) and row.get("id")
        ],
        "line_types": list(catalog.get("line_types") or []),
        "drama_categories": list(catalog.get("drama_categories") or []),
        "nature_names": list(catalog.get("nature_names") or []),
        "questions": list(catalog.get("questions") or []),
        "dramas": list(catalog.get("dramas") or []),
    }


@router.get('/theater/access', status_code=204, dependencies=[_THEATER_ACCESS], include_in_schema=False)
def check_theater_access() -> Response:
    """Give the Node Web service the current account's theater access decision."""
    return Response(status_code=204, headers={'Cache-Control': 'private, no-store', 'Vary': 'Authorization'})


@router.get('/access/audio', status_code=204, dependencies=[_AUDIO_ACCESS], include_in_schema=False)
def check_audio_access() -> Response:
    """Give Node the same permission decision used by the original audio API."""
    return Response(status_code=204, headers={'Cache-Control': 'private, no-store', 'Vary': 'Authorization'})


@router.get("/theater/images/{image_id}", dependencies=[_THEATER_ACCESS])
def get_theater_image(image_id: str) -> FileResponse:
    return FileResponse(get_theater_image_path(image_id), media_type="image/png", headers=_ACCESS_HEADERS)


def _serialize_entry(entry: dict[str, Any]) -> dict[str, Any]:
    path_id = int(entry.get("path_id") or 0)
    return {
        "id": str(entry.get("id") or f"resources.assets:{path_id}"),
        "path_id": path_id,
        "name": str(entry.get("name") or f"AudioClip #{path_id}"),
        "category": str(entry.get("category") or "voice_or_effect"),
        "duration_seconds": float(entry.get("duration_seconds") or 0),
        "channels": int(entry.get("channels") or 0),
        "frequency_hz": int(entry.get("frequency_hz") or 0),
        "source_asset": str(entry.get("source_asset") or ""),
        "media_bytes": int(entry.get("media_bytes") or 0),
        "media_sha256": str(entry.get("media_sha256") or ""),
        "media_url": f"/api/volcano-princess/media/audio/{path_id}",
    }


@router.get("/audio/meta", dependencies=[_AUDIO_ACCESS])
def get_audio_meta(response: Response) -> dict[str, Any]:
    projected = _projection(response, 'audio_meta')
    if projected is not None:
        return projected
    catalog = load_audio_catalog()
    source = dict(catalog.get("source") or {})
    source.pop("game_root", None)
    source.pop("asset_path", None)
    return {
        "app_id": catalog.get("app_id"),
        "app_name": catalog.get("app_name"),
        "generated_at": catalog.get("generated_at"),
        "source": source,
        "summary": dict(catalog.get("summary") or {}),
        "categories": ["music_or_ambience", "voice_or_effect", "short_clip"],
    }


@router.get("/audio", dependencies=[_AUDIO_ACCESS])
def list_audio_entries(
    response: Response,
    q: str = "",
    category: str = Query("", pattern="^(|music_or_ambience|voice_or_effect|short_clip)$"),
    sort_by: str = Query("path_id", pattern="^(path_id|name|duration)$"),
    sort_order: str = Query("asc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    needle = q.strip().casefold()
    projected = _projection(response, 'audio_list', needle=needle, category=category, sort_by=sort_by,
                            sort_order=sort_order, page=page, page_size=page_size)
    if projected is not None:
        return projected
    catalog = load_audio_catalog()
    rows = [row for row in catalog["entries"] if isinstance(row, dict)]
    if needle:
        rows = [
            row
            for row in rows
            if needle in str(row.get("name") or "").casefold()
            or needle in str(row.get("path_id") or "")
        ]
    if category:
        rows = [row for row in rows if row.get("category") == category]

    def row_sort_key(row: dict[str, Any]) -> tuple[Any, ...]:
        path_id = int(row.get("path_id") or 0)
        if sort_by == "name":
            return (str(row.get("name") or "").casefold(), path_id)
        if sort_by == "duration":
            return (float(row.get("duration_seconds") or 0), path_id)
        return (path_id,)

    rows.sort(key=row_sort_key, reverse=sort_order == "desc")

    total = len(rows)
    start = (page - 1) * page_size
    source = dict(catalog.get("source") or {})
    return {
        "items": [_serialize_entry(row) for row in rows[start : start + page_size]],
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": max(1, math.ceil(total / page_size)),
        "source": {
            "build_id": source.get("build_id"),
            "engine": source.get("engine"),
        },
    }


@router.get("/audio/{path_id}", dependencies=[_AUDIO_ACCESS])
def get_audio_entry(path_id: int, response: Response) -> dict[str, Any]:
    projected = _projection(response, 'audio_entry', path_id=path_id)
    if projected is not None:
        return projected
    return _serialize_entry(find_audio_entry(path_id))


@router.get("/media/audio/{path_id}", dependencies=[_AUDIO_ACCESS])
def get_audio_media(path_id: int) -> FileResponse:
    entry = find_audio_entry(path_id)
    content_hash = str(entry.get("media_sha256") or "")
    headers = dict(_ACCESS_HEADERS)
    if content_hash:
        headers["ETag"] = f'"{content_hash}"'
    return FileResponse(get_audio_media_path(path_id), media_type="audio/mpeg", headers=headers)
