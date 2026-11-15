"""可替换的管理员存储 HTTP 层；缓存、修复和清理均由稳定提供方持有。"""
from fastapi import APIRouter, Depends
from sqlmodel import Session
from backend.db import get_session
from backend.core.access.auth import get_current_active_superuser
from backend.core.resources import storage_management, storage_governance
from backend.core.resources.storage_management import (
    WorkspaceUsageResponse, StorageDashboardStats, StorageAnalysisResponse, MaintenanceStatusResponse,
)
from backend.core.resources.storage_governance import ScheduleConfig, StorageCleanupRunRequest
router = APIRouter(tags=['admin'], dependencies=[Depends(get_current_active_superuser)],
                   responses={404: {'description': 'Not found'}})

@router.get("/workspace-usage", response_model=WorkspaceUsageResponse)
def get_storage_workspace_usage(
    scope: str = "data_workspace",
    refresh: bool = False,
    top_limit: int = 20,
    session: Session = Depends(get_session),
):
    'Recursively scan a storage-related directory.\ndata_workspace is the actual file-data workspace; source_dir is the source repository.'
    return storage_management.get_storage_workspace_usage(scope=scope, refresh=refresh, top_limit=top_limit, session=session)


@router.get("/dashboard", response_model=StorageDashboardStats)
def get_storage_dashboard(session: Session = Depends(get_session)):
    'Get quick overview stats for the dashboard.\nOptimized for speed.'
    return storage_management.get_storage_dashboard(session=session)


@router.get("/analysis", response_model=StorageAnalysisResponse)
def get_storage_analysis(session: Session = Depends(get_session)):
    'Deep analysis: Top 50 files, Top 50 nodes.\nThis is the heavy operation.'
    return storage_management.get_storage_analysis(session=session)


@router.get("/maintenance", response_model=MaintenanceStatusResponse)
def get_maintenance_status(session: Session = Depends(get_session)):
    'Get orphan files and dead links.'
    return storage_management.get_maintenance_status(session=session)


@router.post("/fix-links", response_model=dict)
def fix_broken_links(session: Session = Depends(get_session)):
    "Automatically fix broken links.\nHandles dead links where a file with same UUID but different extension exists.\nDoes NOT update 'updated_at' timestamp of notes."
    return storage_management.fix_broken_links(session=session)


@router.get("/schedule", response_model=ScheduleConfig)
def get_schedule_config(session: Session = Depends(get_session)):
    return storage_governance.get_schedule_config(session=session)


@router.post("/schedule", response_model=ScheduleConfig)
def set_schedule_config(config: ScheduleConfig, session: Session = Depends(get_session)):
    return storage_governance.set_schedule_config(config=config, session=session)


@router.post("/cleanup/run", response_model=dict)
def run_storage_cleanup(request: StorageCleanupRunRequest):
    return storage_governance.run_storage_cleanup(request=request)


