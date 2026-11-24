"""Lifecycle for the host-owned TypeScript exchange-rate projection worker."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
from threading import Lock, Thread

import requests

from backend.core.services.launcher import node_script_command, popen_service


PORT_SETTING = 'CODEYUN_EXCHANGE_RATES_NODE_PORT'
_SOURCE = Path(__file__).resolve().parents[2] / 'services/reference_data/exchange_rates.mts'
_HEALTH = {'service': 'exchange-rates', 'protocol': 1}


@dataclass(frozen=True)
class _Worker:
    process: subprocess.Popen[str]
    port: int
    revision: str


def _healthy(port: int) -> bool:
    try:
        with requests.Session() as client:
            client.trust_env = False
            response = client.get(f'http://127.0.0.1:{port}/health', timeout=(0.25, 0.75), allow_redirects=False)
            return response.status_code == 200 and response.json() == _HEALTH
    except (requests.RequestException, ValueError):
        return False


def _projection_ready(port: int) -> bool:
    snapshot = {'base': 'USD', 'rates': {'USD': 1, 'CNY': 8192}, 'updated_at': 10}
    try:
        with requests.Session() as client:
            client.trust_env = False
            response = client.post(f'http://127.0.0.1:{port}/project', timeout=(0.25, 0.75), allow_redirects=False,
                                   json={'base': 'CNY', 'snapshot': snapshot, 'checked_at': 20, 'next_update_at': 20})
            return response.status_code == 200 and response.json() == {
                'protocol': 1, 'status': 200,
                'body': {**snapshot, 'base': 'CNY', 'rates': {'USD': 0.000122070312, 'CNY': 1},
                         'stale': True, 'next_update_at': 20},
            }
    except (requests.RequestException, ValueError):
        return False


def _stop(process: subprocess.Popen[str]) -> None:
    # EOF also lets the worker exit when the parent dies or the host reloads.
    if process.stdin:
        process.stdin.close()
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=2)
    if process.stdout:
        process.stdout.close()


def _launch(source: Path, revision: str) -> _Worker:
    process = popen_service(node_script_command(source, '0', '--owned'), stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8')
    ready: Queue[str] = Queue(maxsize=1)
    Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
    try:
        port = json.loads(ready.get(timeout=2))['port']
        if type(port) is not int or not 1 <= port <= 65535 or not _healthy(port) or not _projection_ready(port):
            raise RuntimeError('汇率投影进程健康检查失败')
        return _Worker(process, port, revision)
    except (Empty, KeyError, ValueError, TypeError, RuntimeError) as error:
        _stop(process)
        raise RuntimeError('汇率投影进程未就绪') from error


class ExchangeRateProjectionService:
    """Keep the current worker available until a new source revision is ready."""

    def __init__(self, source: Path = _SOURCE):
        self._source = source
        self._worker: _Worker | None = None
        self._lock = Lock()
        self._closed = False

    @property
    def port(self) -> int | None:
        # HTTP readers snapshot the worker without waiting for a candidate start.
        worker = self._worker
        return worker.port if worker and worker.process.poll() is None else None

    def ensure(self) -> dict:
        with self._lock:
            if self._closed:
                return {'status': 'stopped'}
            current = self._worker
            if current and (current.process.poll() is not None or not _healthy(current.port)):
                self._worker = None
                _stop(current.process)
                current = None
            try:
                revision = hashlib.sha256(self._source.read_bytes()).hexdigest()
                if current and current.revision == revision:
                    return {'status': 'running', 'pid': current.process.pid, 'revision': revision}
                candidate = _launch(self._source, revision)
                try:
                    if hashlib.sha256(self._source.read_bytes()).hexdigest() != revision:
                        raise RuntimeError('汇率投影源码在启动期间变化')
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


_managed = ExchangeRateProjectionService()


def _enabled() -> bool:
    return os.getenv('CODEYUN_EXCHANGE_RATES_NODE_ENABLED', '1').strip().lower() not in {'0', 'false', 'off', 'no'}


def node_projection_port() -> int | None:
    if not _enabled():
        return None
    configured = os.getenv(PORT_SETTING)
    if not configured:
        return _managed.port
    try:
        port = int(configured)
        return port if 1 <= port <= 65535 else None
    except ValueError:
        return None


def ensure_exchange_rate_projection() -> dict:
    if not _enabled():
        return {'status': 'disabled'}
    if os.getenv(PORT_SETTING):
        port = node_projection_port()
        return {'status': 'external'} if port and _healthy(port) else {'status': 'error', 'error': '外部汇率投影进程未就绪'}
    return _managed.ensure()


def stop_exchange_rate_projection() -> None:
    _managed.shutdown()
