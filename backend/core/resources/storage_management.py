"""稳定存储查询/修复应用层，持有扫描缓存与附件索引引用。

HTTP 适配替换不清空缓存或重做扫描；TTL、scope 和 top_limit 语义保持原实现。
修复仅由显式请求调用，缓存与数据库写入不在导入阶段执行。
"""
import copy
import os
import time
from pathlib import Path
from typing import Any, List, Set, Optional, Dict
from pydantic import BaseModel
from sqlmodel import Session, select, func, text
from backend.core.devices.device import get_device_id
from backend.core.resources.attachments import index_attachment_file_resource
from backend.models import DeviceFile, NoteNode
from backend.core.settings import ROOT_DIR, get_settings
from backend.core.resources.storage import ATTACHMENT_URL_PATTERN, build_attachment_url, get_attachments_dir
from backend.core.resources.storage_usage import collect_directory_usage
from backend.core.resources.storage_health import build_storage_health_report
settings = get_settings()
ATTACHMENTS_ABS_PATH = os.fspath(get_attachments_dir())
WORKSPACE_USAGE_CACHE_TTL_SECONDS = 60
_workspace_usage_cache_by_scope: Dict[str, Dict[str, Any]] = {}
_workspace_usage_cache_at_by_scope: Dict[str, float] = {}
_workspace_usage_cache_top_limit_by_scope: Dict[str, int] = {}


class StorageDashboardStats(BaseModel):
    total_size_bytes: int
    total_file_count: int
    total_note_count: int
    orphan_size_bytes: int # Estimated or last known
    orphan_count: int      # Estimated or last known
    dead_link_count: int   # Estimated or last known
    health_score: int      # 0-100
    attachments_path: str = ""
    data_workspace_path: str = ""


class WorkspaceUsageEntry(BaseModel):
    name: str
    path: str
    is_dir: bool
    logical_size_bytes: int
    allocated_size_bytes: int
    file_count: int
    directory_count: int
    symlink_count: int
    inaccessible_count: int
    modified_at: Optional[float] = None


class StorageHealthIssueRead(BaseModel):
    id: str
    severity: str
    title: str
    detail: str
    path: str = ""
    size_bytes: int = 0
    action_label: str = ""
    action_kind: str = "inspect"


class StorageSlimmingCandidateRead(BaseModel):
    id: str
    category: str
    title: str
    path: str
    logical_size_bytes: int
    allocated_size_bytes: int
    file_count: int = 0
    directory_count: int = 0
    risk: str = "review"
    cleanup_kind: str = "inspect"
    action_label: str = "查看"
    detail: str = ""


class WorkspaceUsageResponse(BaseModel):
    scope: str
    label: str
    expected_role: str
    health_score: int
    health_status: str
    health_issues: List[StorageHealthIssueRead]
    slimming_candidates: List[StorageSlimmingCandidateRead]
    root_path: str
    logical_size_bytes: int
    allocated_size_bytes: int
    file_count: int
    directory_count: int
    symlink_count: int
    inaccessible_count: int
    top_entries: List[WorkspaceUsageEntry]
    scan_started_at: float
    elapsed_ms: int
    source: str


class TopFile(BaseModel):
    filename: str
    device_file_id: Optional[int] = None
    size: int
    mtime: float
    url: str


class TopNode(BaseModel):
    id: Optional[int] = None
    title: str
    size: int
    updated_at: float


class DeadLink(BaseModel):
    note_id: Optional[int] = None
    note_title: str
    link: str


class FixableLink(BaseModel):
    note_id: Optional[int] = None
    note_title: str
    original_url: str
    suggested_url: str


class StorageAnalysisResponse(BaseModel):
    top_files: List[TopFile]
    top_nodes: List[TopNode]
    file_type_distribution: Dict[str, int] # ext -> count


class MaintenanceStatusResponse(BaseModel):
    orphan_count: int
    orphan_size: int
    dead_links: List[DeadLink]
    fixable_links: List[FixableLink]


def _clamp_workspace_usage_top_limit(value: int) -> int:
    try:
        limit = int(value)
    except (TypeError, ValueError):
        return 20
    return max(0, min(100, limit))


def _get_data_workspace_dir():
    return settings.data_workspace_dir


def _note_numeric_public_id(note: NoteNode) -> int | None:
    if note.numeric_id is None:
        return None
    return int(note.numeric_id)


def _attachment_path_for_filename(filename: str) -> Path:
    return (Path(ATTACHMENTS_ABS_PATH) / filename).resolve(strict=False)


def attachment_device_file_ids(
    session: Session,
    filenames: Set[str],
    *,
    ensure_missing: bool = False,
) -> Dict[str, int | None]:
    normalized_filenames = {str(filename or "").strip() for filename in filenames}
    normalized_filenames.discard("")
    if not normalized_filenames:
        return {}

    device_id = get_device_id()
    paths_by_filename = {
        filename: os.fspath(_attachment_path_for_filename(filename))
        for filename in normalized_filenames
    }
    records = session.exec(
        select(DeviceFile).where(
            DeviceFile.device_id == device_id,
            DeviceFile.absolute_path.in_(list(paths_by_filename.values())),
        )
    ).all()
    records_by_path = {
        str(record.absolute_path): record
        for record in records
        if record.absolute_path
    }

    result: Dict[str, int | None] = {}
    changed = False
    for filename, absolute_path in paths_by_filename.items():
        record = records_by_path.get(absolute_path)
        if ensure_missing and (record is None or record.numeric_id is None):
            try:
                record = index_attachment_file_resource(
                    session,
                    absolute_path,
                    device_id=device_id,
                )
            except FileNotFoundError:
                record = None
            else:
                changed = True
        result[filename] = int(record.numeric_id) if record and record.numeric_id is not None else None

    if changed:
        session.commit()
    return result


def _resolve_storage_usage_scope(scope: str) -> tuple[str, str, Any]:
    normalized_scope = (scope or "").strip().lower().replace("-", "_") or "data_workspace"
    if normalized_scope in {"data", "workspace", "data_workspace"}:
        return "data_workspace", "数据工作区", _get_data_workspace_dir()
    if normalized_scope in {"data_dir", "instance_data", "instance_data_dir"}:
        return "data_dir", "实例数据目录", settings.data_dir
    if normalized_scope in {"source", "source_dir", "repo", "repo_dir"}:
        return "source_dir", "源码目录", ROOT_DIR
    return "data_workspace", "数据工作区", _get_data_workspace_dir()


def _load_workspace_usage_payload(
    *,
    scope: str,
    refresh: bool,
    top_limit: int,
    session: Session | None = None,
) -> Dict[str, Any]:
    normalized_scope, label, root_path = _resolve_storage_usage_scope(scope)

    normalized_top_limit = _clamp_workspace_usage_top_limit(top_limit)
    now = time.time()
    cache_valid = (
        normalized_scope in _workspace_usage_cache_by_scope
        and not refresh
        and _workspace_usage_cache_top_limit_by_scope.get(normalized_scope, 0) >= normalized_top_limit
        and now - _workspace_usage_cache_at_by_scope.get(normalized_scope, 0) <= WORKSPACE_USAGE_CACHE_TTL_SECONDS
    )
    if cache_valid:
        payload = copy.deepcopy(_workspace_usage_cache_by_scope[normalized_scope])
        payload["top_entries"] = payload.get("top_entries", [])[:normalized_top_limit]
        return payload

    scan_top_limit = max(20, normalized_top_limit)
    payload = collect_directory_usage(root_path, top_limit=scan_top_limit, session=session).to_dict()
    payload["scope"] = normalized_scope
    payload["label"] = label
    health_report = build_storage_health_report(
        scope=normalized_scope,
        label=label,
        root_path=root_path,
        usage=payload,
        data_workspace_path=_get_data_workspace_dir(),
        attachments_dir=ATTACHMENTS_ABS_PATH,
    ).to_dict()
    payload["expected_role"] = health_report["expected_role"]
    payload["health_score"] = health_report["health_score"]
    payload["health_status"] = health_report["health_status"]
    payload["health_issues"] = health_report["issues"]
    payload["slimming_candidates"] = health_report["slimming_candidates"]
    _workspace_usage_cache_by_scope[normalized_scope] = copy.deepcopy(payload)
    _workspace_usage_cache_at_by_scope[normalized_scope] = time.time()
    _workspace_usage_cache_top_limit_by_scope[normalized_scope] = scan_top_limit
    payload["top_entries"] = payload.get("top_entries", [])[:normalized_top_limit]
    return payload


def get_storage_workspace_usage(
    *,
    scope: str = "data_workspace",
    refresh: bool = False,
    top_limit: int = 20,
    session: Session,
):
    """
    Recursively scan a storage-related directory.
    data_workspace is the actual file-data workspace; source_dir is the source repository.
    """
    return _load_workspace_usage_payload(scope=scope, refresh=refresh, top_limit=top_limit, session=session)


def get_storage_dashboard(session: Session):
    """
    Get quick overview stats for the dashboard.
    Optimized for speed.
    """
    # 1. Disk Stats (Fast scan)
    total_size = 0
    file_count = 0
    
    if os.path.exists(ATTACHMENTS_ABS_PATH):
        try:
            with os.scandir(ATTACHMENTS_ABS_PATH) as it:
                for entry in it:
                    if entry.is_file():
                        total_size += entry.stat().st_size
                        file_count += 1
        except Exception:
            pass

    # 2. DB Stats
    note_count = session.exec(select(func.count(NoteNode.id))).one()
    
    return StorageDashboardStats(
        total_size_bytes=total_size,
        total_file_count=file_count,
        total_note_count=note_count,
        orphan_size_bytes=0, # Placeholder
        orphan_count=0,      # Placeholder
        dead_link_count=0,   # Placeholder
        health_score=98,     # Mock
        attachments_path=ATTACHMENTS_ABS_PATH,
        data_workspace_path=os.fspath(_get_data_workspace_dir()),
    )


def get_storage_analysis(session: Session):
    """
    Deep analysis: Top 50 files, Top 50 nodes.
    This is the heavy operation.
    """
    # 1. Top 50 Files
    top_files = []
    file_types = {}
    
    if os.path.exists(ATTACHMENTS_ABS_PATH):
        try:
            file_list = []
            with os.scandir(ATTACHMENTS_ABS_PATH) as it:
                for entry in it:
                    if entry.is_file():
                        stat = entry.stat()
                        file_list.append({
                            "filename": entry.name,
                            "size": stat.st_size,
                            "mtime": stat.st_mtime
                        })
                        
                        ext = os.path.splitext(entry.name)[1].lower()
                        file_types[ext] = file_types.get(ext, 0) + 1
            
            file_list.sort(key=lambda x: x["size"], reverse=True)
            top_file_rows = file_list[:50]
            device_file_ids = attachment_device_file_ids(
                session,
                {str(f["filename"]) for f in top_file_rows},
                ensure_missing=True,
            )
            for f in top_file_rows:
                top_files.append(TopFile(
                    filename=f["filename"],
                    device_file_id=device_file_ids.get(str(f["filename"])),
                    size=f["size"],
                    mtime=f["mtime"],
                    url=build_attachment_url(f["filename"])
                ))
        except Exception as e:
            print(f"Error scanning files: {e}")

    # 2. Top 50 Nodes (Optimized SQL)
    top_nodes = []
    try:
        # Use SQL length function
        stmt = select(NoteNode.numeric_id, NoteNode.title, func.length(NoteNode.content).label("size"), NoteNode.updated_at)\
               .order_by(text("size DESC"))\
               .limit(50)
        
        results = session.exec(stmt).all()
        for row in results:
            top_nodes.append(TopNode(
                id=int(row.numeric_id) if row.numeric_id is not None else None,
                title=row.title or "Untitled",
                size=row.size or 0,
                updated_at=row.updated_at
            ))
    except Exception as e:
        print(f"Error querying nodes: {e}")

    return StorageAnalysisResponse(
        top_files=top_files,
        top_nodes=top_nodes,
        file_type_distribution=file_types
    )


def get_maintenance_status(session: Session):
    """
    Get orphan files and dead links.
    """
    # 1. Scan Disk
    disk_files = set()
    disk_files_by_stem = {}
    file_stats = {}
    
    if os.path.exists(ATTACHMENTS_ABS_PATH):
        for filename in os.listdir(ATTACHMENTS_ABS_PATH):
            filepath = os.path.join(ATTACHMENTS_ABS_PATH, filename)
            if os.path.isfile(filepath):
                disk_files.add(filename)
                stat = os.stat(filepath)
                file_stats[filename] = {"size": stat.st_size}
                
                stem = os.path.splitext(filename)[0]
                if stem not in disk_files_by_stem:
                    disk_files_by_stem[stem] = []
                disk_files_by_stem[stem].append(filename)

    # 2. Scan DB for references
    referenced_files = set()
    dead_links = []
    fixable_links = []
    
    notes = session.exec(select(NoteNode)).all()
    
    for note in notes:
        if note.content:
            matches = ATTACHMENT_URL_PATTERN.findall(note.content)
            for filename in matches:
                referenced_files.add(filename)
                
                if filename not in disk_files:
                    stem = os.path.splitext(filename)[0]
                    candidates = disk_files_by_stem.get(stem)
                    if candidates:
                        fixable_links.append(FixableLink(
                            note_id=_note_numeric_public_id(note),
                            note_title=note.title or "Untitled",
                            original_url=build_attachment_url(filename),
                            suggested_url=build_attachment_url(candidates[0])
                        ))
                    else:
                        dead_links.append(DeadLink(
                            note_id=_note_numeric_public_id(note),
                            note_title=note.title or "Untitled",
                            link=build_attachment_url(filename),
                        ))

    # 3. Calculate Orphans
    orphan_filenames = disk_files - referenced_files
    orphan_count = len(orphan_filenames)
    orphan_size = sum(file_stats[f]["size"] for f in orphan_filenames)
    
    return MaintenanceStatusResponse(
        orphan_count=orphan_count,
        orphan_size=orphan_size,
        dead_links=dead_links,
        fixable_links=fixable_links
    )


def fix_broken_links(session: Session):
    """
    Automatically fix broken links.
    Handles dead links where a file with same UUID but different extension exists.
    Does NOT update 'updated_at' timestamp of notes.
    """
    if not os.path.exists(ATTACHMENTS_ABS_PATH):
         return {"fixed_count": 0, "message": "Attachment directory not found"}

    disk_files_by_stem = {}
    for filename in os.listdir(ATTACHMENTS_ABS_PATH):
        filepath = os.path.join(ATTACHMENTS_ABS_PATH, filename)
        if os.path.isfile(filepath):
            stem = os.path.splitext(filename)[0]
            if stem not in disk_files_by_stem:
                disk_files_by_stem[stem] = []
            disk_files_by_stem[stem].append(filename)

    notes = session.exec(select(NoteNode)).all()
    
    fixed_count = 0
    fixed_notes_count = 0
    
    for note in notes:
        if not note.content:
            continue
            
        original_content = note.content
        new_content = original_content
        note_modified = False
        
        matches = list(set(ATTACHMENT_URL_PATTERN.findall(original_content)))
        
        for filename in matches:
            filepath = os.path.join(ATTACHMENTS_ABS_PATH, filename)
            if not os.path.exists(filepath):
                stem = os.path.splitext(filename)[0]
                candidates = disk_files_by_stem.get(stem)
                
                if candidates:
                    suggested_filename = candidates[0]
                    new_link = build_attachment_url(suggested_filename)
                    old_links = (
                        f"/static/uploads/{filename}",
                        build_attachment_url(filename),
                    )

                    for old_link in old_links:
                        if old_link in new_content:
                            new_content = new_content.replace(old_link, new_link)
                            fixed_count += 1
                            note_modified = True
                            break
        
        if note_modified:
            # Manually update content without triggering updated_at change if possible
            # SQLModel/SQLAlchemy defaults usually update updated_at if configured in model events
            # But our model definition uses default_factory=time.time, which only sets on create/init if not provided?
            # Actually, looking at model: updated_at: float = Field(default_factory=time.time)
            # This is NOT an onupdate server-side trigger usually, unless there's event listener.
            # Let's check model definition again.
            # It's just a default factory. It won't auto-update on update unless we set it or there is a database trigger.
            # So simply setting note.content = new_content and session.add(note) should NOT change updated_at
            # unless we explicitly set note.updated_at = time.time().
            # So we are safe.
            note.content = new_content
            session.add(note)
            fixed_notes_count += 1
            
    if fixed_notes_count > 0:
        session.commit()
        
    return {
        "fixed_links_count": fixed_count,
        "fixed_notes_count": fixed_notes_count,
        "message": f"Fixed {fixed_count} links in {fixed_notes_count} notes."
    }

