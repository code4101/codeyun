from contextlib import asynccontextmanager
import asyncio
import logging
import os

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.api.routes.access.access import router as access_router
from backend.api.routes.access.auth import router as auth_router
from backend.api.routes.resources.filesystem import router as filesystem_router
from backend.api.routes.video.video_study import router as video_study_router
from backend.api.routes.research.paper_research import router as paper_research_router
from backend.core.runtime.browser_diagnostics import install_browser_diagnostics
from backend.core.services.task_runtime import (
    start_task_manager_services,
    stop_task_manager_services,
)
from backend.api.routes.resources.upload import router as upload_router
from backend.api.routes.agents.agent_tasks import router as agent_tasks_router
from backend.api.routes.fanxiu.fanxiu_game_sharing import router as fanxiu_game_sharing_router
from backend.core.access.bootstrap import ensure_bootstrap_admin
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
from backend.core.plugins.external import register_external_plugin_host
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
    from backend.core.runtime.project_graph import scheduler_loop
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
        if not settings.is_test:
            from backend.core.runtime.exchange_rate_projection import ensure_exchange_rate_projection
            from backend.core.runtime.mystia_catalog_projection import ensure_mystia_catalog_projection
            from backend.core.runtime.volcano_catalog_projection import ensure_volcano_catalog_projection
            projections = {
                'exchange-rates': ensure_exchange_rate_projection,
                'volcano-catalog': ensure_volcano_catalog_projection,
                'mystia-catalog': ensure_mystia_catalog_projection,
            }
            results = await asyncio.gather(*(asyncio.to_thread(ensure) for ensure in projections.values()))
            for service, result in zip(projections, results):
                if result['status'] == 'error':
                    logger.warning('Skipping Node %s projection startup: %s', service, result['error'])
        yield
    finally:
        if not settings.is_test:
            from backend.core.runtime.exchange_rate_projection import stop_exchange_rate_projection
            from backend.core.runtime.mystia_catalog_projection import stop_mystia_catalog_projection
            from backend.core.runtime.volcano_catalog_projection import stop_volcano_catalog_projection
            await asyncio.gather(
                asyncio.to_thread(stop_exchange_rate_projection),
                asyncio.to_thread(stop_volcano_catalog_projection),
                asyncio.to_thread(stop_mystia_catalog_projection),
            )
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
install_browser_diagnostics(app)

# Include routers with global authentication
app.include_router(auth_router, prefix="/api/auth", tags=["auth"]) # Public auth
app.include_router(video_study_router, prefix="/api/video-study", tags=["video-study"])
app.include_router(paper_research_router, prefix="/api/paper-research", tags=["paper-research"])
app.include_router(access_router, prefix="/api/access", tags=["access"])
app.include_router(filesystem_router, prefix="/api/fs", tags=["filesystem"], dependencies=[Depends(verify_api_token)])
from backend.core.services.local_api_reload import register_local_apis, local_api_reload_status
from backend.core.settings import ROOT_DIR
app.include_router(upload_router, prefix="/api/upload", tags=["upload"])
app.include_router(agent_tasks_router, prefix="/api/agent-tasks", tags=["agent-tasks"])
app.include_router(fanxiu_game_sharing_router)
register_standard_modules(app)
register_plugin_modules(app)
register_external_plugin_host(app)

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
    """Queue a backend restart. An independent LingNet core stays alive and never blocks
    host reload; legacy embedded runs use the supervisor's bounded idle wait.
    ``force=true`` skips that legacy wait; ``now`` is a deprecated default alias."""
    if not settings.is_development:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Development endpoint is unavailable")
    request = request_backend_restart(source="api", immediate=force)
    return {
        "status": "accepted",
        "request_id": request["request_id"],
        "message": "Backend restart requested",
    }


@app.get('/api/dev/local-api-reload', dependencies=[Depends(verify_api_token)])
async def read_local_api_reload_status():
    """Inspect disk/active revisions without loading code or restarting services."""
    if not settings.is_development:
        raise HTTPException(status_code=404, detail='Development endpoint is unavailable')
    return await asyncio.to_thread(local_api_reload_status, app)


# Finalize ownership after static/plugin routes and mounts have been assembled.
register_local_apis(app, ROOT_DIR)
from backend.core.services.openapi_delivery import install_openapi_delivery
install_openapi_delivery(app)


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
