from __future__ import annotations

from fastapi import APIRouter, Query, Response
from fastapi.responses import FileResponse

from backend.core.mystia.catalog import (
    MystiaKind,
    get_mystia_asset_file,
    list_mystia_catalog_entries,
    load_mystia_catalog,
)
from backend.core.runtime.mystia_catalog_projection import project_mystia_catalog

router = APIRouter()
PROJECTION_HEADER = 'X-CodeYun-Mystia-Catalog'


@router.get("/catalog")
def get_mystia_catalog_summary(response: Response) -> dict:
    projection = project_mystia_catalog('summary')
    if projection is not None:
        response.headers[PROJECTION_HEADER] = 'typescript'
        return projection
    response.headers[PROJECTION_HEADER] = 'python'
    catalog = load_mystia_catalog()
    return {
        "schema_version": catalog.get("schema_version"),
        "source": catalog.get("source", {}),
        "stats": catalog.get("stats", {}),
    }


@router.get("/catalog/{kind}")
def get_mystia_catalog_entries(
    kind: MystiaKind,
    response: Response,
    q: str = Query(default="", description="按名称、描述、标签或原始字段搜索"),
    page: int = Query(default=1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(default=50, ge=1, le=200, description="每页数量"),
    sort_by: str = Query(default="", description="排序字段"),
    sort_order: str = Query(default="", pattern="^(|asc|desc)$", description="排序方向"),
) -> dict:
    sort_field = sort_by.strip()
    projection = project_mystia_catalog(
        kind, q=q, needle=q.strip().lower(), page=page, page_size=page_size,
        sort_by=sort_field, sort_order=sort_order if sort_field else '',
    )
    if projection is not None:
        response.headers[PROJECTION_HEADER] = 'typescript'
        return projection
    response.headers[PROJECTION_HEADER] = 'python'
    return list_mystia_catalog_entries(
        kind,
        q,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.get("/asset/{relative_path:path}")
def get_mystia_asset(relative_path: str) -> FileResponse:
    return FileResponse(get_mystia_asset_file(relative_path))
