"""Publish LingNet2 source changes without restarting CodeYun.

The browser bundle is rebuilt and swapped atomically through the live-web
digest seal, so a React change never needs any process restart. The Node
service keeps the modules it imported at boot; a change under ``server/`` (or
a module the server imports) therefore asks its own launcher for one managed
child replacement. CodeYun's Python host, supplier feeds and the workspace lock
stay in place across that replacement.

Changes are collected for a quiet period and builds are rate limited, so a
burst of edits produces one build. A failed build keeps the previous verified
bundle serving.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Callable

from backend.core.services.launcher import (
    apply_background_node_env,
    node_npm_command,
    resolve_npm_executable,
    run_quiet_tree_safe,
)

WATCH_DIRS = ("src", "public", "server")
WATCH_FILES = ("index.html", "vite.config.ts", "tsconfig.json", "package.json", "package-lock.json", "host-preview.js")
SOURCE_EXTENSIONS = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".css", ".html", ".json"}
IGNORED_DIRS = {"node_modules", "dist", "tests", "test-results", "playwright-report", "coverage", ".git", "scripts"}
# Files whose change changes how the Node process itself starts.
SERVER_ENTRY_FILES = {"package.json", "package-lock.json", "tsconfig.json"}
IMPORT_PATTERN = re.compile(r"(?:from\s+|import\s*\()\s*['\"](\.{1,2}/[^'\"]+)['\"]")
DEFAULT_QUIET_SECONDS = 8.0
DEFAULT_MIN_BUILD_INTERVAL_SECONDS = 20.0
DEFAULT_BUILD_TIMEOUT_SECONDS = 600.0
DEFAULT_IDLE_RESTART_MAX_WAIT_SECONDS = 120.0
SERVICE_MOUNT = "/api/lingnet2"
SERVICE_PATH = "/api/runtime/service"


def source_snapshot(root: Path) -> dict[str, tuple[int, int]]:
    """Return the tracked source files with a cheap change stamp."""
    snapshot: dict[str, tuple[int, int]] = {}
    for name in WATCH_DIRS:
        directory = root / name
        if not directory.is_dir():
            continue
        for current, dirnames, filenames in os.walk(directory):
            dirnames[:] = [item for item in dirnames if item not in IGNORED_DIRS]
            for filename in filenames:
                path = Path(current) / filename
                if path.suffix.lower() not in SOURCE_EXTENSIONS:
                    continue
                try:
                    stat = path.stat()
                except OSError:
                    continue
                snapshot[path.relative_to(root).as_posix()] = (stat.st_mtime_ns, stat.st_size)
    for name in WATCH_FILES:
        path = root / name
        try:
            stat = path.stat()
        except OSError:
            continue
        snapshot[name] = (stat.st_mtime_ns, stat.st_size)
    return snapshot


def changed_paths(before: dict[str, tuple[int, int]], after: dict[str, tuple[int, int]]) -> set[str]:
    return {path for path in before.keys() | after.keys() if before.get(path) != after.get(path)}


def server_import_closure(root: Path) -> set[str]:
    """Resolve the server entry's transitive local imports inside ``src/``."""
    pending = [path for path in (root / "server").rglob("*.ts") if path.is_file()]
    seen: set[Path] = set(pending)
    closure: set[str] = set()
    while pending:
        path = pending.pop()
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        for specifier in IMPORT_PATTERN.findall(text):
            target = (path.parent / specifier).resolve()
            candidates = [target] if target.suffix else [target.with_suffix(".ts"), target.with_suffix(".tsx"),
                                                         target / "index.ts", target / "index.tsx"]
            resolved = next((candidate for candidate in candidates if candidate.is_file()), None)
            if resolved is None or resolved in seen or root.resolve() not in resolved.parents:
                continue
            seen.add(resolved)
            pending.append(resolved)
            relative = resolved.relative_to(root.resolve()).as_posix()
            if relative.startswith("src/"):
                closure.add(relative)
    return closure


def server_affecting(path: str, shared: set[str]) -> bool:
    return path.startswith("server/") or path in SERVER_ENTRY_FILES or path in shared


class Lingnet2SourceWatcher:
    """Watch one LingNet2 checkout and publish changes through the running host."""

    def __init__(
        self,
        root: str | Path,
        *,
        log: Callable[[str], None] = print,
        env: dict[str, str] | None = None,
        npm_executable: str | Path | None = None,
        poll_seconds: float = 2.0,
        quiet_seconds: float = DEFAULT_QUIET_SECONDS,
        min_build_interval_seconds: float = DEFAULT_MIN_BUILD_INTERVAL_SECONDS,
        build_timeout_seconds: float = DEFAULT_BUILD_TIMEOUT_SECONDS,
        idle_restart_max_wait_seconds: float = DEFAULT_IDLE_RESTART_MAX_WAIT_SECONDS,
        build: Callable[[], tuple[bool, str]] | None = None,
        publish: Callable[[], dict] | None = None,
        service_status: Callable[[], tuple[str, dict] | None] | None = None,
        request_restart: Callable[[str, int], tuple[bool, bool]] | None = None,
    ):
        self.root = Path(root)
        self.log = log
        self.env = dict(env) if env is not None else None
        self.npm_executable = npm_executable
        self.poll_seconds = poll_seconds
        self.quiet_seconds = quiet_seconds
        self.min_build_interval_seconds = min_build_interval_seconds
        self.build_timeout_seconds = build_timeout_seconds
        self.idle_restart_max_wait_seconds = idle_restart_max_wait_seconds
        self._build = build
        self._publish = publish
        self._service_status = service_status
        self._request_restart = request_restart
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._snapshot = source_snapshot(self.root)
        self._shared = server_import_closure(self.root)
        self._pending: set[str] = set()
        self._first_change_at: float | None = None
        self._last_change_at = 0.0
        self._last_build_at = 0.0
        self._restart_wanted_at: float | None = None
        self._reported_missing_service = False

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="lingnet2-source-watch", daemon=True)
        self._thread.start()

    def close(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(self.poll_seconds):
            try:
                self.poll_once(time.monotonic())
            except Exception as error:  # A watcher must never take the supervisor down.
                self.log(f"source watch failed: {type(error).__name__}: {error}")

    def poll_once(self, now: float) -> dict:
        """Advance one debounce decision; returns what this poll did."""
        current = source_snapshot(self.root)
        changed = changed_paths(self._snapshot, current)
        self._snapshot = current
        result: dict = {}
        if changed:
            if not self._pending:
                self._first_change_at = now
                self.log(f"source change detected ({len(changed)} file(s)); waiting for a quiet period")
            self._pending.update(changed)
            self._last_change_at = now
            return {'changed': sorted(changed)}

        if self._pending:
            if self._first_change_at is not None and now - self._first_change_at >= self.max_wait_seconds():
                pass
            elif now - self._last_change_at < self.quiet_seconds:
                return {'waiting': True}
            if now - self._last_build_at < self.min_build_interval_seconds:
                return {'waiting': True}
            result = self._build_and_publish(now)
        if self._restart_wanted_at is not None:
            result['restart'] = self._maybe_restart(now)
        return result

    def max_wait_seconds(self) -> float:
        """A long editing burst still publishes once it has been quiet for a while."""
        return max(self.min_build_interval_seconds, 60.0)

    def _build_and_publish(self, now: float) -> dict:
        batch = sorted(self._pending)
        self._pending.clear()
        self._first_change_at = None
        self._last_build_at = now
        needs_restart = any(server_affecting(path, self._shared) for path in batch)
        ok, detail = self._run_build()
        if not ok:
            self.log(f"build failed; previous bundle keeps serving. {detail}".strip())
            return {'built': False}
        self.log("build succeeded")
        if needs_restart:
            # Track the newest module code even if publishing is rate limited.
            self._restart_wanted_at = now
            self._shared = server_import_closure(self.root)
        published = self._run_publish()
        self.log(f"publish: {published}")
        return {'built': True, 'published': published, 'serverChange': needs_restart}

    def _run_build(self) -> tuple[bool, str]:
        if self._build is not None:
            return self._build()
        env = self._environment()
        command = node_npm_command("run", "build", npm_executable=self.npm_executable or resolve_npm_executable())
        try:
            completed = run_quiet_tree_safe(
                command,
                cwd=self.root,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=self.build_timeout_seconds,
            )
        except (OSError, subprocess.SubprocessError) as error:
            return False, f"{type(error).__name__}: {error}"
        output = (completed.stdout or b"").decode("utf-8", "replace").strip()
        if completed.returncode == 0:
            return True, ""
        tail = output[-4000:]
        return False, f"npm run build exited {completed.returncode}\n{tail}"

    def _run_publish(self) -> dict:
        if self._publish is not None:
            return self._publish()
        from backend.core.runtime.lingnet_cutover import read_takeover_selection, stage_live_web
        from backend.core.settings import get_settings

        data = get_settings().data_dir
        selection = read_takeover_selection(data)
        if not selection or selection.get("state") != "live":
            return {'published': False, 'reason': 'not-live'}
        try:
            for _ in range(3):
                result = stage_live_web()
                retry = result.get("retryAfterSeconds")
                if not retry:
                    return result
                # Live publications are spaced out; keep the newest build staged meanwhile.
                if self._stop.wait(min(float(retry) + 1.0, 90.0)):
                    return {'published': False, 'reason': 'stopped'}
        except (OSError, ValueError, RuntimeError) as error:
            # The previous verified bundle keeps serving; the next edit retries.
            return {'published': False, 'reason': f'{type(error).__name__}: {error}'}
        return {'published': False, 'reason': 'rate-limited'}

    def _maybe_restart(self, now: float) -> str:
        if self._service_status is None:
            status = self._default_service_status()
        else:
            status = self._service_status()
        if status is None:
            if not self._reported_missing_service:
                self.log("node service is not reachable; module reload will follow the next start")
                self._reported_missing_service = True
            return 'unavailable'
        self._reported_missing_service = False
        origin, state = status
        pid = state.get('pid')
        if not isinstance(pid, int):
            return 'unavailable'
        active = int(state.get('activeWork') or 0)
        if active and now - self._restart_wanted_at < self.idle_restart_max_wait_seconds:
            return 'waiting-idle'
        if self._request_restart is None:
            accepted, retry = self._default_request_restart(origin, pid)
        else:
            accepted, retry = self._request_restart(origin, pid)
        if accepted:
            self._restart_wanted_at = None
            self.log("node module reload accepted; CodeYun host stays in place")
            return 'accepted'
        if retry:
            return 'rate-limited'
        return 'rejected'

    def _default_service_status(self) -> tuple[str, dict] | None:
        token = self._local_token()
        if not token:
            return None
        import httpx
        from backend.core.runtime.lingnet2_service import CANDIDATE_ORIGIN, ORIGIN

        for origin in (CANDIDATE_ORIGIN, ORIGIN):
            try:
                response = httpx.get(origin + SERVICE_MOUNT + SERVICE_PATH, trust_env=False, timeout=5,
                                     headers={'Authorization': 'Bearer ' + token})
            except httpx.HTTPError:
                continue
            if response.status_code == 200 and isinstance(response.json(), dict):
                return origin, response.json()
        return None

    def _default_request_restart(self, origin: str, pid: int) -> tuple[bool, bool]:
        token = self._local_token()
        if not token:
            return False, False
        import httpx

        try:
            response = httpx.post(origin + SERVICE_MOUNT + SERVICE_PATH + '/restart', trust_env=False, timeout=8,
                                  headers={'Authorization': 'Bearer ' + token}, json={'expectedPid': pid})
        except httpx.HTTPError:
            return False, False
        if response.status_code in (200, 202):
            return True, False
        if response.status_code == 429:
            return False, True
        return False, False

    @staticmethod
    def _local_token() -> str:
        try:
            from backend.core.access.auth import create_local_owner_session

            return create_local_owner_session(username='code4101', expires_minutes=5)['access_token']
        except (ImportError, OSError, ValueError, KeyError):
            return ''

    def _environment(self) -> dict[str, str]:
        if self.env is not None:
            return self.env
        env = dict(os.environ)
        apply_background_node_env(env)
        return env
