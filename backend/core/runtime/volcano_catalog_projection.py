"""Lifecycle and bounded loopback delegation for the Volcano Princess query service."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import requests

from backend.core.runtime.node_projection_worker import NodeProjectionWorker, local_node_json
from backend.core.volcano_princess.catalog import get_audio_catalog_path, get_theater_catalog_path


_SOURCE = Path(__file__).resolve().parents[2] / 'services/volcano_princess/catalog.mts'
_HEALTH = {'service': 'volcano-catalog', 'protocol': 1}
_DISABLE = {'0', 'false', 'off', 'no'}


def _paths() -> tuple[str, str]:
    return str(get_audio_catalog_path().resolve()), str(get_theater_catalog_path().resolve())


def _probe(port: int) -> bool:
    result = local_node_json(port, '/probe')
    if not isinstance(result, dict) or result.get('protocol') != 1:
        return False
    page = result.get('list')
    return (
        isinstance(page, dict) and page.get('total') == 2 and page.get('page') == 2
        and isinstance(page.get('items'), list) and len(page['items']) == 1
        and isinstance(page['items'][0], dict) and page['items'][0].get('path_id') == 3
        and page['items'][0].get('media_url') == '/api/volcano-princess/media/audio/3'
        and result.get('audioSource') == {'build_id': 'probe'} and result.get('theaterSource') == {}
        and result.get('images') == [{'id': 'stage', 'media_url': '/api/volcano-princess/theater/images/stage'}]
    )


class VolcanoCatalogProjectionService(NodeProjectionWorker):
    def __init__(self, source: Path = _SOURCE):
        super().__init__(source, _HEALTH, _probe, _paths)


_managed = VolcanoCatalogProjectionService()


def _enabled() -> bool:
    return os.getenv('CODEYUN_VOLCANO_CATALOG_NODE_ENABLED', '1').strip().lower() not in _DISABLE


def ensure_volcano_catalog_projection() -> dict:
    return _managed.ensure() if _enabled() else {'status': 'disabled'}


def stop_volcano_catalog_projection() -> None:
    _managed.shutdown()


def project_volcano_catalog(kind: str, **query: Any) -> tuple[int, dict] | None:
    port = _managed.port if _enabled() else None
    if port is None:
        return None
    try:
        result = local_node_json(port, '/catalog', {'kind': kind, **query})
    except (requests.RequestException, ValueError):
        return None
    if not isinstance(result, dict) or result.get('protocol') != 1 or not isinstance(result.get('body'), dict):
        return None
    body = result['body']
    status = result.get('status')
    if status == 404 and kind == 'audio_entry' and body == {'detail': '音频不存在'}:
        return 404, body
    if status != 200:
        return None
    if kind == 'audio_entry' and body.get('path_id') != query['path_id']:
        return None
    if kind == 'audio_list' and (not isinstance(body.get('items'), list) or body.get('page') != query['page']
                                 or body.get('page_size') != query['page_size']):
        return None
    if kind == 'audio_meta' and not isinstance(body.get('categories'), list):
        return None
    if kind == 'theater' and not all(isinstance(body.get(key), list) for key in ('questions', 'dramas', 'images')):
        return None
    return 200, body
