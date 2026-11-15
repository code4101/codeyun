"""受控 HTTP 更新单元热替换：先构建，再发布，不修改旧模块的 globals。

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
from starlette.routing import Mount, WebSocketRoute

from .reload_policy import LOCAL_APIS, LocalApi

logger = logging.getLogger(__name__)

# Compare against a public constructor rather than importing FastAPI internals.
# include_router also composes lifespan contexts: conservatively require those
# modules to stay with startup assembly until their lifecycle is explicitly split.
_DEFAULT_LIFESPAN_TYPE = type(APIRouter().lifespan_context)


def _within(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + '/')


def validate_route_ownership(routes, prefix: str) -> None:
    """Reserve an HTTP namespace, independent of HTTP method or route order.

    Parameterized ancestor routes are conservatively treated as overlapping;
    dispatch order must not decide which owner receives a request. Other static
    routes outside this namespace remain untouched.
    """
    for route in routes:
        # WebSocket scopes cannot consume HTTP requests. Keep host connections
        # untouched; Mount remains ambiguous because it accepts both protocols.
        if isinstance(route, WebSocketRoute):
            continue
        path = getattr(route, 'path', '')
        fixed = (path.split('{', 1)[0].rsplit('/', 1)[0]
                 if '{' in path else path).rstrip('/')
        ancestor = isinstance(route, Mount) or '{' in path
        if (_within(path, prefix) or (ancestor and
                (not fixed or _within(prefix, fixed) or _within(fixed, prefix)))):
            raise ValueError(f'局部 API 路径归属冲突: {prefix} 与 {path}')


def validate_local_specs(specs) -> None:
    """One audited source group owns one disjoint literal namespace."""
    sources, prefixes = set(), []
    for spec in specs:
        source_names = [source.replace('\\', '/').casefold() for source in spec.sources]
        prefix = spec.prefix
        if (not prefix.startswith('/') or prefix == '/' or prefix.endswith('/')
                or any(c in prefix for c in '{}?#') or '//' in prefix):
            raise ValueError(f'局部 API 必须声明固定路径前缀: {prefix}')
        if len(set(source_names)) != len(source_names) or sources.intersection(source_names) or any(_within(prefix, p) or _within(p, prefix) for p in prefixes):
            raise ValueError(f'局部 API 重复来源或重叠前缀: {spec.source} {prefix}')
        sources.update(source_names)
        prefixes.append(prefix)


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
        validate_local_specs([spec])
        self.app, self.spec = app, spec
        self.path = root / spec.source
        self.paths = tuple(root / source for source in spec.sources)
        self.routes = []
        self.signature = None
        self.attempted = None
        self.active_digest: bytes | None = None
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
                signature = tuple((p.stat().st_mtime_ns, p.stat().st_size) for p in self.paths)
                if not initial and signature == self.signature:
                    return
                sources = tuple(p.read_bytes() for p in self.paths)
                digest = self.digest(sources)
                self.signature = signature
                if digest == self.attempted:
                    if digest == self.active_digest:
                        self.error = None
                    return
                self.attempted = digest
                replacement = APIRouter(dependency_overrides_provider=self.app)
                # Every explicitly declared peer gets fresh globals; no cross-peer API
                # imports are allowed by review. Shared providers stay in sys.modules.
                for path, source_path, source in zip(self.paths, self.spec.sources, sources):
                    package = '.'.join(Path(source_path).parts[:-1])
                    name = f'{package}._live_{path.stem}_{uuid.uuid4().hex}'
                    module = types.ModuleType(name)
                    module.__file__, module.__package__ = str(path), package
                    sys.modules[name] = module
                    try:
                        exec(compile(source, str(path), 'exec', dont_inherit=True), module.__dict__)
                        validate_local_router(module.router)
                        replacement.include_router(module.router, prefix=self.spec.prefix, tags=[self.spec.tag])
                    finally:
                        sys.modules.pop(name, None)
                seen = set()
                for route in replacement.routes:
                    for method in route.methods:
                        key = (method, route.path_format)
                        if key in seen:
                            raise ValueError(f'局部 API 组内路由重复: {method} {route.path_format}')
                        seen.add(key)
                # Reject edits made during candidate construction; don't publish a
                # mixture of file versions or silently label it as current.
                if tuple(p.read_bytes() for p in self.paths) != sources:
                    self.signature = None
                    self.attempted = None
                    raise ValueError('局部 API 构建期间源码变化，保留旧版并等待重试')
                with self.publish_lock:
                    old_ids = {id(route) for route in self.routes}
                    # Read inside the shared lock: another module may have published
                    # while this candidate was compiling. Never restore its old routes.
                    current = self.app.router.routes
                    index = next((i for i, route in enumerate(current) if id(route) in old_ids), len(current))
                    kept = [route for route in current if id(route) not in old_ids]
                    validate_route_ownership(kept, self.spec.prefix)
                    # Single publication; already-dispatched requests retain their old handler.
                    self.app.router.routes = kept[:index] + replacement.routes + kept[index:]
                    self.routes = list(replacement.routes)
                    self.active_digest = digest
                    self.app.openapi_schema = None
                self.error = None
                logger.info('Local API loaded: %s', self.spec.source)
            except Exception as exc:
                self.error = f'{type(exc).__name__}: {exc}'
                if initial:
                    raise
                logger.exception('Local API update rejected; previous version retained: %s', self.spec.source)

    @staticmethod
    def digest(sources) -> bytes:
        if len(sources) == 1:
            return hashlib.sha256(sources[0]).digest()
        digest = hashlib.sha256()
        for source in sources:
            digest.update(len(source).to_bytes(8, 'big'))
            digest.update(source)
        return digest.digest()

    def describe(self) -> dict:
        """Read-only deployment evidence; inspecting status never executes a candidate.

        Disk, attempted and active revisions differ when an update is pending or
        rejected. A healthy Web process alone does not prove new code is active.
        """
        with self.lock:
            try:
                disk = self.digest(tuple(p.read_bytes() for p in self.paths))
                source_error = None
            except OSError as exc:
                disk, source_error = None, type(exc).__name__
            state = ('missing' if disk is None else 'active' if disk == self.active_digest
                     else 'rejected' if disk == self.attempted and self.error else 'pending')
            return {
                'source': self.spec.source, 'sources': list(self.spec.sources), 'prefix': self.spec.prefix, 'state': state,
                'active_revision': self.active_digest.hex() if self.active_digest else None,
                'disk_revision': disk.hex() if disk else None,
                'attempted_revision': self.attempted.hex() if self.attempted else None,
                'error': source_error or self.error, 'route_count': len(self.routes),
            }


def local_api_reload_status(app: FastAPI) -> dict:
    """Report each adapter independently; this is not a shared-dependency health check."""
    from .local_functions import local_function_status
    return {'modules': [module.describe() for module in getattr(app.state, 'local_api_reload', ())],
            'functions': local_function_status()}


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
    """Finalize startup assembly after all static/plugin routes and mounts.

    Reserve disjoint namespaces before loading sources. A failed batch restores
    the original routing/schema; it cannot undo import side effects (review is
    mandatory). Runtime plugins must not register additional routes afterwards.
    """
    if hasattr(app.state, 'local_api_reload'):
        raise ValueError('局部 API 已装配，不能重复注册')
    validate_local_specs(LOCAL_APIS)
    for spec in LOCAL_APIS:
        validate_route_ownership(app.router.routes, spec.prefix)
    original_routes, original_schema = app.router.routes, app.openapi_schema
    try:
        modules = [LocalApiReload(app, root, spec) for spec in LOCAL_APIS]
        app.add_middleware(LocalApiReloadMiddleware, modules=modules)
    except Exception:
        app.router.routes, app.openapi_schema = original_routes, original_schema
        raise
    app.state.local_api_reload = modules
