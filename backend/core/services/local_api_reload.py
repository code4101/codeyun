"""受控单文件 API 热替换：先构建，再发布，不修改旧模块的 globals。

请求到达该模块时检查文件版本；失败记录日志并继续使用上次成功版本。
没有文件监控线程、后台执行器或通用递归 reload。模块只可引用稳定的共享
依赖，不可在导入时启动任务、修改外部状态或注册进程资源。
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path
import sys
import threading
import types
import uuid

from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute

from .reload_policy import LOCAL_APIS, LocalApi

logger = logging.getLogger(__name__)

# Compare against a public constructor rather than importing FastAPI internals.
# include_router also composes lifespan contexts: conservatively require those
# modules to stay with startup assembly until their lifecycle is explicitly split.
_DEFAULT_LIFESPAN_TYPE = type(APIRouter().lifespan_context)


def validate_local_router(router: APIRouter) -> None:
    """Admit HTTP-only, lifecycle-free routers before publishing any routes.

    This is a structural gate, not a Python sandbox. Source and imports must be
    reviewed before admission: import-time threads, registrations or writes cannot
    be undone by retaining the old route table. Shared dependencies are never reloaded.
    WebSockets, mounted apps and composed/custom lifespans retain startup ownership.
    """
    if not isinstance(router, APIRouter):
        raise TypeError('局部 API 必须导出 APIRouter router')
    if (router.on_startup or router.on_shutdown
            or type(router.lifespan_context) is not _DEFAULT_LIFESPAN_TYPE):
        raise ValueError('局部 API 不允许拥有或合并后台生命周期')
    if any(not isinstance(route, APIRoute) for route in router.routes):
        raise ValueError('局部 API 只支持 HTTP 路由，不支持 WebSocket 或挂载应用')


class LocalApiReload:
    def __init__(self, app: FastAPI, root: Path, spec: LocalApi):
        self.app, self.spec = app, spec
        self.path = root / spec.source
        self.routes = []
        self.signature = None
        self.attempted = None
        self.error: str | None = None
        self.lock = threading.Lock()
        # Modules are registered during app assembly, before serving requests.
        # They build independently but publish into one application route table.
        if not hasattr(app.state, 'local_api_publish_lock'):
            app.state.local_api_publish_lock = threading.Lock()
        self.publish_lock = app.state.local_api_publish_lock
        self.refresh(initial=True)

    def refresh(self, *, initial: bool = False) -> None:
        with self.lock:
            try:
                stat = self.path.stat()
                signature = (stat.st_mtime_ns, stat.st_size)
                if not initial and signature == self.signature:
                    return
                source = self.path.read_bytes()
                digest = hashlib.sha256(source).digest()
                self.signature = signature
                if digest == self.attempted:
                    return
                self.attempted = digest
                # A fresh namespace also isolates old in-flight requests. Compile source
                # directly: timestamp/size based .pyc caches can miss rapid same-size edits.
                package = '.'.join(Path(self.spec.source).parts[:-1])
                name = f'{package}._live_{self.path.stem}_{uuid.uuid4().hex}'
                module = types.ModuleType(name)
                module.__file__, module.__package__ = str(self.path), package
                sys.modules[name] = module
                try:
                    exec(compile(source, str(self.path), 'exec', dont_inherit=True), module.__dict__)
                    router = module.router
                    validate_local_router(router)
                    replacement = APIRouter(dependency_overrides_provider=self.app)
                    replacement.include_router(router, prefix=self.spec.prefix, tags=[self.spec.tag])
                finally:
                    sys.modules.pop(name, None)
                with self.publish_lock:
                    old_ids = {id(route) for route in self.routes}
                    # Read inside the shared lock: another module may have published
                    # while this candidate was compiling. Never restore its old routes.
                    current = self.app.router.routes
                    index = next((i for i, route in enumerate(current) if id(route) in old_ids), len(current))
                    kept = [route for route in current if id(route) not in old_ids]
                    # Single publication; already-dispatched requests retain their old handler.
                    self.app.router.routes = kept[:index] + replacement.routes + kept[index:]
                    self.routes = list(replacement.routes)
                    self.app.openapi_schema = None
                self.error = None
                logger.info('Local API loaded: %s', self.spec.source)
            except Exception as exc:
                self.error = f'{type(exc).__name__}: {exc}'
                if initial:
                    raise
                logger.exception('Local API update rejected; previous version retained: %s', self.spec.source)


class LocalApiReloadMiddleware:
    def __init__(self, app, *, modules):
        self.app, self.modules = app, modules

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http':
            path = scope['path']
            for module in self.modules:
                prefix = module.spec.prefix
                if path == prefix or path.startswith(prefix + '/') or path == '/openapi.json':
                    await asyncio.to_thread(module.refresh)
        await self.app(scope, receive, send)


def register_local_apis(app: FastAPI, root: Path) -> None:
    modules = [LocalApiReload(app, root, spec) for spec in LOCAL_APIS]
    app.state.local_api_reload = modules
    app.add_middleware(LocalApiReloadMiddleware, modules=modules)
