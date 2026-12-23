"""外部 Node 插件宿主：以侧车进程运行独立 NPM 包，并在同源挂载其 UI 与 API。

内部 CodeYun 的 Python 标准模块和既有插件保持原路由不变；外部插件统一挂在
``/external-plugins/<id>/`` 下，因此不会与宿主已有 ``/api/*`` 冲突。插件数据
目录由统一 CodeYun Home 注入，与 CodeYun2 / DSH 共用同一份数据。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from starlette.background import BackgroundTask
from starlette.responses import StreamingResponse

from backend.core.services.launcher import apply_background_node_env, popen_service
from backend.core.settings import ROOT_DIR, Settings, get_settings

DEFAULT_MANIFEST = ROOT_DIR / "backend" / "plugins" / "external_plugins.json"
READY_URL_PATTERN = re.compile(r"http://127\.0\.0\.1:(\d+)")
READY_WAIT_SECONDS = 30.0
_HOP_HEADERS = {
    "host", "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailer", "transfer-encoding", "upgrade", "content-length",
}


@dataclass(frozen=True)
class ExternalPluginSpec:
    id: str
    title: str
    enabled: bool = True
    optional: bool = True
    path: str | None = None
    package: str | None = None
    sibling: str | None = None
    entry: str = "src/node/server.ts"
    args: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    api_prefixes: tuple[str, ...] = ()
    depends_on: tuple[str, ...] = ()
    nav_parent_key: str | None = None
    nav_path: str | None = None
    nav_sort_order: int = 900
    nav_icon: str = "puzzle"

    @property
    def ui_mount(self) -> str:
        return f"/external-plugins/{self.id}"

    @property
    def menu_path(self) -> str:
        return self.nav_path or self.ui_mount


class ExternalPluginProcess:
    def __init__(self, spec: ExternalPluginSpec, settings: Settings) -> None:
        self.spec = spec
        self.settings = settings
        self.data_dir = settings.plugin_data_dir(spec.id)
        self.status = "stopped"
        self.error = ""
        self.url = ""
        self.process: subprocess.Popen[Any] | None = None
        self.ready = threading.Event()
        self._lock = threading.Lock()
        self._stopping = False

    def start(self, dependency_urls: dict[str, str]) -> None:
        if self.process is not None and self.process.poll() is None:
            return
        if not self.spec.enabled:
            self.status = "disabled"
            self.ready.set()
            return
        plugin_dir = resolve_plugin_dir(self.spec)
        if plugin_dir is None:
            self.status = "missing"
            self.error = f"找不到插件包：{self.spec.package or self.spec.sibling or self.spec.id}"
            self.ready.set()
            return
        entry = resolve_entry(plugin_dir, self.spec.entry)
        if entry is None:
            self.status = "missing"
            self.error = f"找不到插件入口：{self.spec.entry}"
            self.ready.set()
            return
        command = plugin_command(plugin_dir, entry, self.spec.args, self.data_dir)
        env = build_environment(self.spec, self.settings, self.data_dir, dependency_urls)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.status = "starting"
        try:
            process = popen_service(
                command,
                cwd=str(plugin_dir),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except OSError as exc:
            self.status = "error"
            self.error = f"插件启动失败：{exc}"
            self.ready.set()
            return
        self.process = process
        threading.Thread(target=self._read_output, args=(process,), daemon=True, name=f"external-plugin-{self.spec.id}").start()

    def _read_output(self, process: subprocess.Popen[Any]) -> None:
        stream = process.stdout
        if stream is None:
            return
        for line in stream:
            if self.url or self._stopping:
                continue
            match = READY_URL_PATTERN.search(line)
            if match:
                with self._lock:
                    if not self.url:
                        self.url = f"http://127.0.0.1:{match.group(1)}"
                        self.status = "ready"
                        self.ready.set()
        if not self._stopping:
            code = process.poll()
            if code is not None:
                with self._lock:
                    self.url = ""
                    self.status = "error"
                    self.error = f"插件进程已退出（exit={code}）"
                self.ready.set()

    def wait_ready(self, timeout: float = READY_WAIT_SECONDS) -> str | None:
        if self.status == "ready" and self.url:
            return self.url
        if self.status in {"disabled", "missing", "error", "stopped"}:
            return None
        if not self.ready.wait(timeout):
            if self._stopping:
                return None
            self.error = self.error or "插件启动超时"
            self.status = "error"
            return None
        if self.status == "ready" and self.url:
            return self.url
        return None

    def stop(self) -> None:
        self._stopping = True
        self.status = "stopped"
        self.ready.set()
        process = self.process
        self.process = None
        if process is None or process.poll() is not None:
            return
        try:
            process.terminate()
            process.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            try:
                process.kill()
            except OSError:
                pass


def _manifest_paths(settings: Settings) -> tuple[Path, ...]:
    settings = settings or get_settings()
    manifest_path = os.getenv("CODEYUN_EXTERNAL_PLUGINS", "").strip()
    if manifest_path:
        return (Path(manifest_path).expanduser(),)
    paths: list[Path] = []
    home_manifest = settings.plugin_config_root / "external.json"
    if home_manifest.is_file():
        paths.append(home_manifest)
    if DEFAULT_MANIFEST.is_file():
        paths.append(DEFAULT_MANIFEST)
    return tuple(paths)


def external_manifest_paths(settings: Settings | None = None) -> tuple[Path, ...]:
    return _manifest_paths(settings or get_settings())


def load_external_specs(settings: Settings | None = None) -> tuple[ExternalPluginSpec, ...]:
    settings = settings or get_settings()
    paths = _manifest_paths(settings)
    specs: list[ExternalPluginSpec] = []
    seen: set[str] = set()
    for path in paths:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        rows = raw.get("plugins", []) if isinstance(raw, dict) else raw
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip():
                continue
            plugin_id = row["id"].strip()
            if plugin_id in seen:
                continue
            seen.add(plugin_id)
            navigation = row.get("navigation") if isinstance(row.get("navigation"), dict) else {}
            try:
                nav_sort_order = int(navigation.get("sort_order", 900))
            except (TypeError, ValueError):
                nav_sort_order = 900
            specs.append(ExternalPluginSpec(
                id=plugin_id,
                title=str(row.get("title") or plugin_id),
                enabled=bool(row.get("enabled", True)),
                optional=bool(row.get("optional", True)),
                path=row.get("path") if isinstance(row.get("path"), str) else None,
                package=row.get("package") if isinstance(row.get("package"), str) else None,
                sibling=row.get("sibling") if isinstance(row.get("sibling"), str) else None,
                entry=str(row.get("entry") or "src/node/server.ts"),
                args=tuple(str(item) for item in (row.get("args") or [])),
                env={str(key): str(value) for key, value in (row.get("env") or {}).items()},
                api_prefixes=tuple(str(item) for item in (row.get("api_prefixes") or [])),
                depends_on=tuple(str(item) for item in (row.get("depends_on") or [])),
                nav_parent_key=str(navigation["parent_key"]) if navigation.get("parent_key") else None,
                nav_path=str(navigation["path"]) if navigation.get("path") else None,
                nav_sort_order=nav_sort_order,
                nav_icon=str(navigation["icon"]) if navigation.get("icon") else "puzzle",
            ))
    return tuple(specs)


def external_navigation_nodes(settings: Settings | None = None) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    for spec in load_external_specs(settings):
        if not spec.enabled:
            continue
        nodes.append({
            "key": f"external-plugin.{spec.id}",
            "title": spec.title,
            "node_type": "feature",
            "parent_key": spec.nav_parent_key,
            "sort_order": spec.nav_sort_order,
            "route_paths": [spec.menu_path],
            "menu_paths": [spec.menu_path],
            "menu_icon": spec.nav_icon,
            "api_scopes": [f"external-plugin.{spec.id}"],
            "default_anonymous_allow": False,
        })
    return nodes


def _candidate_roots() -> tuple[Path, ...]:
    roots = [ROOT_DIR, ROOT_DIR.parent]
    explicit = os.getenv("CODEYUN_PLUGIN_ROOTS", "")
    roots.extend(Path(item).expanduser() for item in explicit.split(os.pathsep) if item.strip())
    return tuple(roots)


def resolve_plugin_dir(spec: ExternalPluginSpec) -> Path | None:
    candidates: list[Path] = []
    if spec.path:
        candidates.append(Path(spec.path).expanduser())
    for root in _candidate_roots():
        if spec.sibling:
            candidates.append(root / spec.sibling)
        if spec.package:
            candidates.append(root / "node_modules" / spec.package)
            if "/" not in spec.package:
                candidates.append(root / spec.package)
    for candidate in candidates:
        manifest = candidate / "package.json"
        if not manifest.is_file():
            continue
        try:
            package_name = json.loads(manifest.read_text(encoding="utf-8")).get("name")
        except (OSError, json.JSONDecodeError):
            package_name = None
        if spec.package and package_name and package_name != spec.package:
            continue
        return candidate.resolve()
    return None


def resolve_entry(plugin_dir: Path, entry: str) -> Path | None:
    entry_path = Path(entry)
    if entry_path.suffix.lower() in {".ts", ".tsx", ".mts"}:
        compiled = plugin_dir / "dist-server" / entry_path.with_suffix(".js")
        if compiled.is_file():
            return compiled.resolve()
    direct = plugin_dir / entry
    if direct.is_file():
        return direct.resolve()
    return None


def _node_executable() -> str:
    return shutil.which("node.exe") or shutil.which("node") or "node"


def plugin_command(plugin_dir: Path, entry: Path, args: tuple[str, ...], data_dir: Path) -> list[str]:
    command = [_node_executable()]
    if entry.suffix.lower() in {".ts", ".tsx", ".mts"}:
        command.extend(["--disable-warning=ExperimentalWarning", "--import", "tsx"])
    command.append(str(entry))
    command.extend(args)
    command.extend(["--data-dir", str(data_dir)])
    return command


def build_environment(
    spec: ExternalPluginSpec,
    settings: Settings,
    data_dir: Path,
    dependency_urls: dict[str, str],
) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("LINGNET_")}
    env["CODEYUN_HOME"] = str(settings.plugin_home_dir())
    env["CODEYUN_DATA_DIR"] = str(settings.data_dir)
    env["CODEYUN_PLUGIN_ID"] = spec.id
    env["CODEYUN_PLUGIN_DATA_DIR"] = str(data_dir)
    for key, value in spec.env.items():
        if value.startswith("$PLUGIN_URL:"):
            env[key] = dependency_urls.get(value.split(":", 1)[1], "")
        elif value == "$DATA_DIR":
            env[key] = str(data_dir)
        else:
            env[key] = value
    apply_background_node_env(env, root_dir=ROOT_DIR)
    return env


def _forward_headers(request: Request) -> dict[str, str]:
    return {key: value for key, value in request.headers.items() if key.lower() not in _HOP_HEADERS and key.lower() != "cookie"}


def _cookie_header(request: Request) -> str:
    return request.headers.get("cookie", "")


def _response_headers(upstream: httpx.Response, mount: str | None = None) -> list[tuple[bytes, bytes]]:
    headers: list[tuple[bytes, bytes]] = []
    for key, value in upstream.headers.multi_items():
        if key.lower() in _HOP_HEADERS or key.lower() == "content-length":
            continue
        if key.lower() == "location" and mount and value.startswith("/"):
            value = f"{mount}{value}"
        headers.append((key.encode("latin-1"), value.encode("latin-1")))
    return headers


class ExternalPluginManager:
    def __init__(self, app: FastAPI, settings: Settings | None = None) -> None:
        self.app = app
        self.settings = settings or get_settings()
        self.specs = load_external_specs(self.settings)
        self.processes: dict[str, ExternalPluginProcess] = {}
        self._started = False
        self._autostart = not self.settings.is_test or os.getenv("CODEYUN_EXTERNAL_PLUGIN_AUTOSTART", "").strip().lower() in {"1", "true", "yes", "on"}
        self._lock = threading.Lock()
        self._dependency_urls: dict[str, str] = {}
        self._processes_ready = False
        self._starting: set[str] = set()

    def _ensure_processes(self) -> None:
        with self._lock:
            if self._processes_ready:
                return
            for spec in self.specs:
                self.processes[spec.id] = ExternalPluginProcess(spec, self.settings)
            self._processes_ready = True

    def ensure_started(self) -> None:
        self._ensure_processes()
        with self._lock:
            if self._started or not self._autostart:
                return
            self._started = True
        threading.Thread(target=self._start_all, daemon=True, name="external-plugin-start").start()

    def start_plugin(self, plugin_id: str, seen: set[str] | None = None) -> ExternalPluginProcess | None:
        self._ensure_processes()
        process = self.processes.get(plugin_id)
        if process is None:
            return None
        with self._lock:
            if process.status in {"starting", "ready"} or plugin_id in self._starting:
                return process
            self._starting.add(plugin_id)
        try:
            return self._start_plugin_locked(plugin_id, process, set() if seen is None else seen)
        finally:
            with self._lock:
                self._starting.discard(plugin_id)

    def _start_plugin_locked(
        self,
        plugin_id: str,
        process: ExternalPluginProcess,
        seen: set[str],
    ) -> ExternalPluginProcess:
        if plugin_id in seen:
            process.status = "error"
            process.error = "插件依赖存在循环。"
            process.ready.set()
            return process
        branch = seen | {plugin_id}
        dependency_urls: dict[str, str] = {}
        for dep in process.spec.depends_on:
            dep_process = self.start_plugin(dep, branch)
            url = dep_process.wait_ready() if dep_process is not None else None
            if url is None:
                dep_name = dep_process.spec.title if dep_process is not None else dep
                process.status = "error"
                process.error = f"依赖插件未就绪：{dep_name}"
                process.ready.set()
                return process
            dependency_urls[dep] = url
        process.start(dependency_urls)
        if process.url:
            self._dependency_urls[plugin_id] = process.url
        return process

    def _start_all(self) -> None:
        for spec in self.specs:
            self.start_plugin(spec.id)

    def ensure_process(self, plugin_id: str) -> ExternalPluginProcess | None:
        self._ensure_processes()
        process = self.processes.get(plugin_id)
        if process is None:
            return None
        if process.status == "stopped":
            self.start_plugin(plugin_id)
        return process

    def url_for(self, plugin_id: str) -> str | None:
        process = self.ensure_process(plugin_id)
        if process is None or not process.spec.enabled:
            return None
        return process.wait_ready()

    def find_api_plugin(self, path: str) -> tuple[ExternalPluginProcess, str] | None:
        matches: list[tuple[int, ExternalPluginProcess]] = []
        for process in self.processes.values():
            for prefix in process.spec.api_prefixes:
                normalized = prefix.rstrip("/")
                if path == normalized or path.startswith(f"{normalized}/"):
                    matches.append((len(normalized), process))
        if not matches:
            return None
        matches.sort(key=lambda item: item[0], reverse=True)
        return matches[0][1], path

    def catalog(self) -> dict[str, Any]:
        self.ensure_started()
        self._ensure_processes()
        external = []
        for spec in self.specs:
            process = self.processes[spec.id]
            external.append({
                "id": spec.id,
                "title": spec.title,
                "enabled": spec.enabled,
                "uiUrl": f"{spec.ui_mount}/",
                "navigation": {
                    "parentKey": spec.nav_parent_key or "",
                    "path": spec.menu_path,
                    "sortOrder": spec.nav_sort_order,
                    "icon": spec.nav_icon,
                },
                "status": process.status,
                "error": process.error,
                "dataDir": str(process.data_dir),
            })
        internal_plugins = sorted(
            path.name for path in (ROOT_DIR / "backend" / "plugins" / "modules").iterdir()
            if path.is_dir() and (path / "__init__.py").is_file() and path.name != "external_node"
        ) if (ROOT_DIR / "backend" / "plugins" / "modules").is_dir() else []
        standard = sorted(
            path.name for path in (ROOT_DIR / "backend" / "standard").iterdir()
            if path.is_dir() and not path.name.startswith("_")
        ) if (ROOT_DIR / "backend" / "standard").is_dir() else []
        return {
            "home": {
                "homeDir": str(self.settings.home_dir) if self.settings.home_dir else "",
                "configDir": str(self.settings.config_dir),
                "dataDir": str(self.settings.data_dir),
            },
            "external": external,
            "internalPlugins": internal_plugins,
            "standardModules": standard,
        }

    def close(self) -> None:
        for process in self.processes.values():
            process.stop()


def _inject_mount_script(html: str, mount: str) -> str:
    script = f"<script>window.__CODEYUN_PLUGIN_MOUNT__={json.dumps(mount)};</script>"
    if "</head>" in html:
        return html.replace("</head>", f"{script}</head>", 1)
    return script + html


def _rewrite_html_assets(html: str, mount: str) -> str:
    html = html.replace('src="/assets/', f'src="{mount}/assets/')
    html = html.replace('href="/assets/', f'href="{mount}/assets/')
    return html


async def _proxy_request(
    request: Request,
    upstream_base: str,
    target_path: str,
    *,
    mount: str | None = None,
    inject_mount: bool = False,
) -> Response:
    url = upstream_base.rstrip("/") + target_path
    headers = _forward_headers(request)
    cookie = _cookie_header(request)
    if cookie:
        headers["cookie"] = cookie
    client = httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(30.0, connect=5.0))
    try:
        upstream = await client.send(
            client.build_request(request.method, url, headers=headers, content=await request.body()),
            stream=True,
        )
    except httpx.HTTPError as exc:
        await client.aclose()
        raise HTTPException(502, detail=f"外部插件不可用：{exc}") from exc

    content_type = upstream.headers.get("content-type", "")
    if inject_mount and "text/html" in content_type.lower():
        body = await upstream.aread()
        html = body.decode("utf-8", errors="replace")
        if mount:
            html = _rewrite_html_assets(_inject_mount_script(html, mount), mount)
        encoded = html.encode("utf-8")
        raw_headers = [
            (key, value)
            for key, value in _response_headers(upstream)
            if key.lower() not in {b"content-encoding", b"etag"}
        ]
        raw_headers.append((b"content-length", str(len(encoded)).encode("latin-1")))
        await upstream.aclose()
        await client.aclose()
        response = Response(content=encoded, status_code=upstream.status_code)
        response.raw_headers = raw_headers
        return response

    async def close() -> None:
        await upstream.aclose()
        await client.aclose()

    response = StreamingResponse(
        upstream.aiter_raw(),
        status_code=upstream.status_code,
        background=BackgroundTask(close),
    )
    response.raw_headers = _response_headers(upstream, mount)
    return response


def register_external_plugin_host(app: FastAPI, settings: Settings | None = None) -> ExternalPluginManager:
    settings = settings or get_settings()
    manager = ExternalPluginManager(app, settings)
    app.state.external_plugins = manager
    manager.ensure_started()

    from backend.core.access.auth import get_current_active_user

    @app.get("/api/plugins/catalog", dependencies=[Depends(get_current_active_user)])
    def plugins_catalog() -> dict[str, Any]:
        return manager.catalog()

    @app.get("/external-plugins/{plugin_id}")
    async def external_plugin_root(plugin_id: str, request: Request) -> Response:
        location = f"/external-plugins/{plugin_id}/"
        if request.url.query:
            location = f"{location}?{request.url.query}"
        raise HTTPException(307, headers={"Location": location})

    @app.api_route("/external-plugins/{plugin_id}/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
    async def external_plugin_proxy(plugin_id: str, path: str, request: Request) -> Response:
        process = await asyncio.to_thread(manager.ensure_process, plugin_id)
        if process is None or not process.spec.enabled:
            raise HTTPException(404, detail="外部插件不存在或未启用。")
        mount = process.spec.ui_mount
        query = f"?{request.url.query}" if request.url.query else ""
        if path.startswith("api/"):
            api_path = f"/{path}"
            found = manager.find_api_plugin(api_path)
            target, target_path = found if found else (process, api_path)
            upstream = await asyncio.to_thread(target.wait_ready)
            if upstream is None:
                raise HTTPException(503, detail=target.error or "外部插件正在启动。")
            return await _proxy_request(request, upstream, f"{target_path}{query}")
        upstream = await asyncio.to_thread(process.wait_ready)
        if upstream is None:
            raise HTTPException(503, detail=process.error or "外部插件正在启动。")
        target_path = f"/{path}{query}" if path else f"/{query}"
        return await _proxy_request(request, upstream, target_path, mount=mount, inject_mount=True)

    app.add_event_handler("shutdown", manager.close)
    return manager
