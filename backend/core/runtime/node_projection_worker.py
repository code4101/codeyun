"""Host-owned Node processes for loopback JSON projections."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from queue import Empty, Queue
import subprocess
from threading import Lock, Thread
from typing import Any

import requests

from backend.core.services.launcher import node_script_command, popen_service


def local_node_json(port: int, path: str, payload: dict | None = None) -> Any:
    with requests.Session() as client:
        client.trust_env = False
        response = client.request('GET' if payload is None else 'POST', f'http://127.0.0.1:{port}{path}',
                                  json=payload, timeout=(0.25, 0.75), allow_redirects=False)
        return response.json() if response.status_code == 200 else None


@dataclass(frozen=True)
class _Worker:
    process: subprocess.Popen[str]
    port: int
    revision: str


def _stop(process: subprocess.Popen[str]) -> None:
    # EOF asks the worker to drain the listening socket, also on host death.
    try:
        if process.stdin:
            process.stdin.close()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
    finally:
        if process.stdout:
            process.stdout.close()


class NodeProjectionWorker:
    """Keep serving the current revision until a replacement passes its probes."""

    def __init__(self, source: Path, health: dict, probe: Callable[[int], bool],
                 args: Callable[[], tuple[str, ...]] = tuple):
        self._source = source
        self._health = health
        self._probe = probe
        self._args = args
        self._worker: _Worker | None = None
        self._lock = Lock()
        self._closed = False

    @property
    def port(self) -> int | None:
        worker = self._worker
        return worker.port if worker and worker.process.poll() is None else None

    def healthy(self, port: int) -> bool:
        try:
            return local_node_json(port, '/health') == self._health
        except (requests.RequestException, ValueError):
            return False

    def _revision(self, args: tuple[str, ...]) -> str:
        return hashlib.sha256(self._source.read_bytes() + b'\0' + json.dumps(args).encode()).hexdigest()

    def _launch(self, revision: str, args: tuple[str, ...]) -> _Worker:
        process = popen_service(node_script_command(self._source, '0', '--owned', *args), stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8')
        ready: Queue[str] = Queue(maxsize=1)
        assert process.stdout is not None
        Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
        try:
            port = json.loads(ready.get(timeout=2))['port']
            if type(port) is not int or not 1 <= port <= 65535 or not self.healthy(port) or not self._probe(port):
                raise RuntimeError('候选进程检查失败')
            return _Worker(process, port, revision)
        except (Empty, KeyError, ValueError, TypeError, RuntimeError, requests.RequestException) as error:
            _stop(process)
            raise RuntimeError(f'{self._health["service"]} 候选进程未就绪') from error

    def ensure(self) -> dict:
        with self._lock:
            if self._closed:
                return {'status': 'stopped'}
            current = self._worker
            if current and (current.process.poll() is not None or not self.healthy(current.port)):
                self._worker = None
                _stop(current.process)
                current = None
            try:
                args = self._args()
                revision = self._revision(args)
                if current and current.revision == revision:
                    return {'status': 'running', 'pid': current.process.pid, 'revision': revision}
                candidate = self._launch(revision, args)
                try:
                    if self._revision(self._args()) != revision:
                        raise RuntimeError('候选进程启动期间源码或配置发生变化')
                except (OSError, RuntimeError):
                    _stop(candidate.process)
                    raise
            except (OSError, RuntimeError) as error:
                return {'status': 'error', 'error': str(error), 'retained_revision': current.revision if current else None}

            self._worker = candidate
            if current:
                _stop(current.process)
            return {'status': 'started', 'pid': candidate.process.pid, 'revision': revision}

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            worker = self._worker
            self._worker = None
            if worker:
                _stop(worker.process)
