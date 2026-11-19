"""Request and sort contracts for filesystem HTTP and Local Job consumers.

No filesystem access, caches, executor or HTTP router is created here.
"""
from __future__ import annotations
from typing import Any, List, Literal, Optional
from pydantic import BaseModel, Field as PydanticField
from backend.core.ocr.preview import OcrShapeType


DEFAULT_MEDIA_SCAN_LIMIT = 2000


DEFAULT_DUPLICATE_SCAN_LIMIT = 200000


DUPLICATE_LISTING_PAGE_SIZE = 10


class LegacyPathRequest(BaseModel):
    path: str


class RootScopedRequest(BaseModel):
    root: Optional[str] = None
    path: str = ""
    absolute_path: str = ""


class TextFileWriteRequest(RootScopedRequest):
    text: str = ""
    encoding: str = "utf-8"


class LabelmeRenameRequest(RootScopedRequest):
    base_root: Optional[str] = None
    base_path: str = ""
    base_absolute_path: str = ""
    target_relative_path: str = ""
    overwrite: bool = False
    encoding: str = "utf-8"


class OcrPreviewRequest(RootScopedRequest):
    shape_type: OcrShapeType = "polygon"
    options: dict[str, Any] = PydanticField(default_factory=dict)


MediaSortMode = Literal["path", "modified-desc", "size-desc", "weight-desc"]


DuplicateRuleField = Literal["size", "name", "extension", "modified_at", "sha256"]


DuplicateSortMode = Literal["file_size", "group_total", "reclaimable"]


DuplicateSourceMode = Literal["auto", "everything", "filesystem"]


DuplicatePathFilterAction = Literal["include", "exclude"]


DuplicatePathFilterMatch = Literal["contains", "prefix", "suffix", "equals", "glob"]


GallerySortField = Literal[
    "random",
    "duplicate_cluster",
    "weight",
    "modified_at",
    "size",
    "duration",
    "relative_path",
    "name",
    "folder_path",
    "kind",
    "width",
    "height",
    "resolution_area",
]


GallerySortDirection = Literal["asc", "desc"]


GallerySortNulls = Literal["first", "last"]


class GallerySortRule(BaseModel):
    field: GallerySortField = "weight"
    direction: GallerySortDirection = "desc"
    nulls: GallerySortNulls = "last"


class GallerySortProgram(BaseModel):
    rules: List[GallerySortRule] = PydanticField(default_factory=list)


DirectorySortField = Literal[
    "name",
    "modified_at",
    "recursive_total_bytes",
    "recursive_file_count",
    "latest_descendant_modified_at",
    "max_weight",
    "weighted_file_count",
]


DirectoryRecursiveStatsSource = Literal["indexed", "filesystem", "auto"]


class DirectorySortRule(BaseModel):
    field: DirectorySortField = "name"
    direction: GallerySortDirection = "asc"
    nulls: GallerySortNulls = "last"


class DirectorySortProgram(BaseModel):
    rules: List[DirectorySortRule] = PydanticField(default_factory=list)


class DirectoryListRequest(RootScopedRequest):
    sort_program: Optional[DirectorySortProgram] = None
    recursive_stats_source: DirectoryRecursiveStatsSource = "indexed"


class MediaListRequest(RootScopedRequest):
    recursive: bool = False
    sort_mode: MediaSortMode = "path"
    sort_program: Optional[GallerySortProgram] = None
    scan_limit: int = DEFAULT_MEDIA_SCAN_LIMIT
    snapshot_id: str = ""
    offset: int = 0
    limit: int = 0
    layout_mode: Literal["none", "masonry"] = "none"
    layout_columns: int = 0
    layout_column_width: int = 0
    layout_gap: int = 0
    layout_column_heights: List[float] = PydanticField(default_factory=list)
    excluded_directory_names: List[str] = PydanticField(default_factory=list)


class DuplicatePathFilterRule(BaseModel):
    enabled: bool = True
    action: DuplicatePathFilterAction = "exclude"
    match: DuplicatePathFilterMatch = "contains"
    value: str = ""


class DuplicateListRequest(RootScopedRequest):
    recursive: bool = True
    rules: List[DuplicateRuleField] = PydanticField(default_factory=lambda: ["size"])
    filter_rules: List[DuplicatePathFilterRule] = PydanticField(default_factory=list)
    sort_mode: DuplicateSortMode = "reclaimable"
    source: DuplicateSourceMode = "auto"
    min_size: int = 1024 * 1024
    scan_limit: int = DEFAULT_DUPLICATE_SCAN_LIMIT
    snapshot_id: str = ""
    page: int = 1
    page_size: int = DUPLICATE_LISTING_PAGE_SIZE


class DeleteEntryRequest(BaseModel):
    root: Optional[str] = None
    path: str = ""
    absolute_path: str = ""
    recursive: bool = False


class RevealEntryResponse(BaseModel):
    ok: bool = False
    supported: bool = False
    launched: bool = False
    method: str = ""
    detail: str = ""
    root: Optional[str] = None
    path: str = ""
    absolute_path: str = ""
    target_path: str = ""
    directory_path: str = ""


class DeviceFileWeightUpdateRequest(BaseModel):
    root: Optional[str] = None
    path: str = ""
    absolute_path: str = ""
    weight: int = 0


class DeviceFileSyncItemRequest(BaseModel):
    absolute_path: str
    last_known_path: Optional[str] = None
    content_hash: Optional[str] = None
    hash_algorithm: str = "sha256"
    visual_hash: Optional[str] = None
    visual_hash_algorithm: str = "dhash-8"
    file_size: Optional[int] = None
    modified_at_ms: Optional[int] = None
    duration_ms: Optional[int] = None
    width_px: Optional[int] = None
    height_px: Optional[int] = None
    media_kind: Optional[str] = None
    mime_type: Optional[str] = None
    weight: Optional[int] = None


class DeviceFileSyncRequest(BaseModel):
    items: List[DeviceFileSyncItemRequest]
    mark_missing_as_dangling: bool = False
    scope_prefixes: List[str] = []


class DeviceFileScanRequest(BaseModel):
    root: Optional[str] = None
    path: str = ""
    absolute_path: str = ""
    recursive: bool = True
    hash_mode: Literal["auto", "always", "never"] = "auto"
    mark_missing_as_dangling: bool = True




def filesystem_payload(
    req: DirectoryListRequest | RootScopedRequest | MediaListRequest | DuplicateListRequest | DeleteEntryRequest | DeviceFileSyncRequest | DeviceFileScanRequest | TextFileWriteRequest | LabelmeRenameRequest | OcrPreviewRequest
) -> dict[str, Any]:
    payload = req.model_dump(exclude_none=True)
    if not payload.get("absolute_path"):
        payload.pop("absolute_path", None)
    if payload.get("recursive") is False:
        payload.pop("recursive", None)
    if not payload.get("sort_program", {}).get("rules"):
        payload.pop("sort_program", None)
    if not payload.get("excluded_directory_names"):
        payload.pop("excluded_directory_names", None)
    if payload.get("recursive_stats_source") == "indexed":
        payload.pop("recursive_stats_source", None)
    if payload.get("sort_mode") == "path":
        payload.pop("sort_mode", None)
    if not payload.get("snapshot_id"):
        payload.pop("snapshot_id", None)
    if int(payload.get("scan_limit") or DEFAULT_MEDIA_SCAN_LIMIT) == DEFAULT_MEDIA_SCAN_LIMIT:
        payload.pop("scan_limit", None)
    if int(payload.get("offset") or 0) <= 0:
        payload.pop("offset", None)
    if int(payload.get("limit") or 0) <= 0:
        payload.pop("limit", None)
    if payload.get("layout_mode") in {None, "", "none"}:
        payload.pop("layout_mode", None)
    if int(payload.get("layout_columns") or 0) <= 0:
        payload.pop("layout_columns", None)
    if int(payload.get("layout_column_width") or 0) <= 0:
        payload.pop("layout_column_width", None)
    if int(payload.get("layout_gap") or 0) <= 0:
        payload.pop("layout_gap", None)
    if not payload.get("layout_column_heights"):
        payload.pop("layout_column_heights", None)
    return payload
