"""Lifecycle and probe for the host-owned TypeScript exchange-rate projection."""
from __future__ import annotations

import os
from pathlib import Path

import requests

from backend.core.runtime.node_projection_worker import NodeProjectionWorker, local_node_json


PORT_SETTING = 'CODEYUN_EXCHANGE_RATES_NODE_PORT'
_SOURCE = Path(__file__).resolve().parents[2] / 'services/reference_data/exchange_rates.mts'
_HEALTH = {'service': 'exchange-rates', 'protocol': 1}


def _projection_ready(port: int) -> bool:
    snapshot = {'base': 'USD', 'rates': {'USD': 1, 'CNY': 8192}, 'updated_at': 10}
    try:
        return local_node_json(port, '/project', {
            'base': 'CNY', 'snapshot': snapshot, 'checked_at': 20, 'next_update_at': 20,
        }) == {
            'protocol': 1, 'status': 200,
            'body': {**snapshot, 'base': 'CNY', 'rates': {'USD': 0.000122070312, 'CNY': 1},
                     'stale': True, 'next_update_at': 20},
        }
    except (requests.RequestException, ValueError):
        return False


class ExchangeRateProjectionService(NodeProjectionWorker):
    def __init__(self, source: Path = _SOURCE):
        super().__init__(source, _HEALTH, _projection_ready)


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
        return {'status': 'external'} if port and _managed.healthy(port) else {'status': 'error', 'error': '外部汇率投影进程未就绪'}
    return _managed.ensure()


def stop_exchange_rate_projection() -> None:
    _managed.shutdown()
