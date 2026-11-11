from contextlib import asynccontextmanager
import asyncio
import logging
import os

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.api.admin_feature_access import router as admin_feature_access_router
from backend.api.admin_downloads import router as admin_downloads_router
from backend.api.access import router as access_router
from backend.api.auth import router as auth_router
from backend.api.filesystem import router as filesystem_router
from backend.api.proxy_traffic_audit import router as proxy_traffic_audit_router
from backend.api.pokemon_tcg import router as pokemon_tcg_router
from backend.api.services import control_router as service_control_router
from backend.api.services import router as services_router
from backend.api.resource_leases import router as resource_leases_router
from backend.api.browser_diagnostics import router as browser_diagnostics_router
from backend.api.video_study import router as video_study_router
from backend.api.paper_research import router as paper_research_router
from backend.core.runtime.browser_diagnostics import BrowserDiagnosticsMiddleware
from backend.api.task_manager import (
    start_task_manager_services,
    stop_task_manager_services,
)
from backend.api.upload import router as upload_router
from backend.api.agent_tasks import router as agent_tasks_router
from backend.api.fanxiu_game_sharing import router as fanxiu_game_sharing_router
from backend.core.bootstrap import ensure_bootstrap_admin
from backend.core.access.auth import verify_api_token
from backend.core.jobs.scheduler import init_background_task_runner, shutdown_background_task_runner
from backend.core.services.dev_supervisor_control import request_backend_restart
from backend.core.services.monitor import init_service_monitor, shutdown_service_monitor
from backend.core.access.service_tokens import ensure_legacy_service_tokens
from backend.core.runtime.system_metrics import shutdown_system_metrics_monitor, start_system_metrics_monitor
from backend.core.runtime.management import (
    ensure_fanxiu_kernel_scheduler_service_on_startup,
    ensure_local_builtin_services_on_startup,
    warm_execution_status_caches_on_startup,
)
from backend.plugins import register_plugin_modules
from backend.core.settings import get_settings
from backend.core.library.pdf_outline_sync import start_outline_sync, stop_outline_sync
from backend.core.library.pdf_ocr_jobs import start_book_ocr_worker, stop_book_ocr_worker
from backend.core.resources.storage import (
    ATTACHMENTS_URL_PREFIX,
    LEGACY_UPLOADS_URL_PREFIX,
    get_attachments_dir,
    migrate_legacy_attachments,
    migrate_legacy_source_data_dir,
)
from backend.core.messaging.wechat_agent import start_wechat_agent_service
from backend.db import init_db
from backend.db import engine
from backend.standard import register_standard_modules
from sqlmodel import Session

settings = get_settings()
logger = logging.getLogger(__name__)


def _env_enabled(value: str | None) -> bool | None:
    if value is None:
        return None
    return value.strip().lower() not in {"0", "false", "no", "off", "disabled"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    ensure_bootstrap_admin()
    with Session(engine) as session:
        ensure_legacy_service_tokens(session)
    await start_task_manager_services()
    if not settings.is_test:
        start_system_metrics_monitor()
    init_background_task_runner()
    if not settings.is_test:
        init_service_monitor()
    if not settings.is_test:
        local_service_results = ensure_local_builtin_services_on_startup()
        for service_key, result in local_service_results.items():
            if isinstance(result, dict) and result.get("status") == "error":
                logger.warning("Skipping local builtin service startup %s: %s", service_key, result.get("error"))
    if not settings.is_test:
        try:
            ensure_fanxiu_kernel_scheduler_service_on_startup()
        except Exception as exc:
            # Startup must not fail just because the local game runtime is unavailable.
            logger.warning("Skipping Fanxiu behavior backend startup: %s", exc)
            pass
    if not settings.is_test:
        warm_results = warm_execution_status_caches_on_startup()
        for cache_key, result in warm_results.items():
            if isinstance(result, dict) and result.get("status") == "error":
                logger.warning("Skipping runtime status warmup %s: %s", cache_key, result.get("error"))
    if not settings.is_test:
        try:
            start_wechat_agent_service()
        except Exception as exc:
            logger.warning("Skipping WeChat account listener startup: %s", exc)
    if not settings.is_test:
        start_outline_sync()
        start_book_ocr_worker()
    from backend.api.project_graph_agents import scheduler_loop
    from backend.core.task_pool.store import ensure_schema as ensure_task_pool_schema
    ensure_task_pool_schema(engine)
    # Legacy loop only recovers/finishes already-created GAI work; new work
    # comes from explicit submissions handled by the task-pool supervisor.
    graph_agent_scheduler = asyncio.create_task(scheduler_loop()) if not settings.is_test else None
    task_pool_supervisor = None
    todo_scheduler = None
    if not settings.is_test:
        from backend.core.task_pool.supervisor import supervisor_loop
        task_pool_supervisor = asyncio.create_task(supervisor_loop())
        # Graph todos ("接力"); dry run unless CODEYUN_TODO_SCHEDULER_LIVE=1.
        from backend.core.project_graph.todo_loop import scheduler_loop as todo_scheduler_loop
        todo_scheduler = asyncio.create_task(todo_scheduler_loop())
    try:
        yield
    finally:
        for background in (task_pool_supervisor, graph_agent_scheduler, todo_scheduler):
            if background:
                background.cancel()
                try:
                    await background
                except asyncio.CancelledError:
                    pass
    stop_outline_sync()
    stop_book_ocr_worker()
    if not settings.is_test:
        shutdown_system_metrics_monitor()
    # The durable WeChat worker owns its own lifetime. Backend development
    # reloads must not interrupt model turns or a partially delivered reply.
    shutdown_service_monitor()
    shutdown_background_task_runner()
    await stop_task_manager_services()


cors_kwargs = {
    "allow_credentials": True,
    "allow_methods": ["*"],
    "allow_headers": ["*"],
}

if settings.allow_all_cors:
    cors_kwargs["allow_origin_regex"] = ".*"
else:
    cors_kwargs["allow_origins"] = list(settings.cors_origins)
    if settings.cors_origin_regex:
        cors_kwargs["allow_origin_regex"] = settings.cors_origin_regex

app = FastAPI(
    title="CodeYun Backend",
    description="Local backend for CodeYun tools",
    lifespan=lifespan,
    docs_url="/docs" if settings.docs_enabled else None,
    openapi_url="/openapi.json" if settings.docs_enabled else None,
    redoc_url=None,
)

app.add_middleware(CORSMiddleware, **cors_kwargs)
app.add_middleware(BrowserDiagnosticsMiddleware)

# Include routers with global authentication
app.include_router(auth_router, prefix="/api/auth", tags=["auth"]) # Public auth
app.include_router(video_study_router, prefix="/api/video-study", tags=["video-study"])
app.include_router(paper_research_router, prefix="/api/paper-research", tags=["paper-research"])
app.include_router(admin_downloads_router, prefix="/api/admin-downloads", tags=["admin-downloads"])
app.include_router(access_router, prefix="/api/access", tags=["access"])
app.include_router(services_router, prefix="/api/services", tags=["services"])
app.include_router(resource_leases_router, prefix="/api/resource-leases", tags=["resource-leases"])
app.include_router(browser_diagnostics_router, prefix="/api/browser-diagnostics", tags=["browser-diagnostics"])
app.include_router(service_control_router, prefix="/api/service-control", tags=["service-control"])
app.include_router(filesystem_router, prefix="/api/fs", tags=["filesystem"], dependencies=[Depends(verify_api_token)])
app.include_router(proxy_traffic_audit_router, prefix="/api/proxy-traffic-audit", tags=["proxy-traffic-audit"])
app.include_router(pokemon_tcg_router, prefix="/api/pokemon-tcg", tags=["pokemon-tcg"])
app.include_router(upload_router, prefix="/api/upload", tags=["upload"])
app.include_router(agent_tasks_router, prefix="/api/agent-tasks", tags=["agent-tasks"])
app.include_router(fanxiu_game_sharing_router)
app.include_router(
    admin_feature_access_router,
    prefix="/api/admin/feature-access",
    tags=["admin-feature-access"],
)
register_standard_modules(app)
register_plugin_modules(app)

# Mount static files
if not settings.is_test:
    migrate_legacy_source_data_dir()
migrate_legacy_attachments()
attachments_dir = os.fspath(get_attachments_dir())
app.mount(ATTACHMENTS_URL_PREFIX, StaticFiles(directory=attachments_dir), name="attachments")
app.mount(LEGACY_UPLOADS_URL_PREFIX, StaticFiles(directory=attachments_dir), name="uploads-legacy")
static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
if not os.path.exists(static_dir):
    os.makedirs(static_dir)
app.mount("/static", StaticFiles(directory=static_dir), name="static")

@app.get("/")
def read_root():
    return {"message": "CodeYun Backend is running"}


@app.get("/api/health")
async def read_health():
    # Keep the supervisor probe off AnyIO's worker pool. Runtime pages can
    # legitimately occupy worker threads with device/ADB status reads; health
    # must still answer so the dev runner does not restart a healthy process.
    return {"status": "ok", "service": "codeyun-backend"}


@app.post(
    "/api/dev/backend/restart",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_api_token)],
)
async def restart_development_backend(now: bool = False, force: bool = False):
    """Queue a backend restart. It waits for lingnet to be idle, because a restart also ends
    every running lingnet turn; ``force=true`` restarts at once. ``now`` is a deprecated
    alias of the default (it used to skip the wait and kept killing other sessions' turns)."""
    if not settings.is_development:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Development endpoint is unavailable")
    request = request_backend_restart(source="api", immediate=force)
    return {
        "status": "accepted",
        "request_id": request["request_id"],
        "message": "Backend restart requested",
    }


if __name__ == "__main__":
    print(
        f"Starting backend in {settings.environment} mode on "
        f"{settings.backend_host}:{settings.backend_port}"
    )
    uvicorn.run(
        "backend.app:app",
        host=settings.backend_host,
        port=settings.backend_port,
        reload=settings.is_development,
    )
