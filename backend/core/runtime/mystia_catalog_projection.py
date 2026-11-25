"""Run the read-only Mystia query projection under the host's Node lifecycle."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import requests

from backend.core.mystia.catalog import CATALOG_VERSION, get_mystia_catalog_path
from backend.core.runtime.node_projection_worker import NodeProjectionWorker, local_node_json


_SOURCE = Path(__file__).resolve().parents[2] / 'services/mystia/catalog.mts'
_HEALTH = {'service': 'mystia-catalog', 'protocol': 1}


def _paths() -> tuple[str, str]:
    return str(get_mystia_catalog_path().resolve()), str(CATALOG_VERSION)


def _probe(port: int) -> bool:
    result = local_node_json(port, '/probe')
    if not isinstance(result, dict) or result.get('protocol') != 1:
        return False
    body = result.get('body')
    return (
        isinstance(body, dict) and body.get('kind') == 'foods'
        and body.get('total') == body.get('page') == body.get('total_pages') == 2
        and body.get('items') == [{'id': 1, 'name': '赤', 'rate': 1.0}]
    )


class MystiaCatalogProjectionService(NodeProjectionWorker):
    def __init__(self, source: Path = _SOURCE):
        super().__init__(source, _HEALTH, _probe, _paths)


_managed = MystiaCatalogProjectionService()


def _enabled() -> bool:
    return os.getenv('CODEYUN_MYSTIA_CATALOG_NODE_ENABLED', '1').strip().lower() not in {'0', 'false', 'off', 'no'}


def ensure_mystia_catalog_projection() -> dict:
    return _managed.ensure() if _enabled() else {'status': 'disabled'}


def stop_mystia_catalog_projection() -> None:
    _managed.shutdown()


def project_mystia_catalog(kind: str, **query: Any) -> dict[str, Any] | None:
    port = _managed.port if _enabled() else None
    if port is None:
        return None
    try:
        result = local_node_json(port, '/catalog', {'kind': kind, **query})
    except (requests.RequestException, ValueError):
        return None
    if not isinstance(result, dict) or result.get('protocol') != 1:
        return None
    body = result.get('body')
    if not isinstance(body, dict) or not {'stats', 'source'} <= body.keys():
        return None
    if kind == 'summary':
        return body if body.get('schema_version') == CATALOG_VERSION else None

    total, items = body.get('total'), body.get('items')
    if type(total) is not int or total < 0 or not isinstance(items, list):
        return None
    size = query['page_size']
    pages = max(1, (total + size - 1) // size)
    page = min(query['page'], pages)
    if (body.get('kind') != kind or body.get('query') != query['q'] or body.get('sort_by') != query['sort_by']
            or body.get('sort_order') != query['sort_order'] or body.get('page_size') != size
            or body.get('total_pages') != pages or body.get('page') != page
            or len(items) != min(size, total - (page - 1) * size)):
        return None
    return body
