"""AI combination settings for the hosted LingNet workspace.

LingNet2 only consumes the combination policy when it runs in managed mode. The
authoritative policy and the resource/quota adapters still live in the original
LingNet package and in CodeYun's AI resource service. This module exposes that
same implementation to the host's LingNet bridge instead of creating a second
combination store.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from starlette.concurrency import run_in_threadpool


def _load_lingnet() -> None:
    """Load the first-generation package from the checked-out source when needed."""
    try:
        import lingnet  # noqa: F401
        return
    except ImportError:
        pass

    candidates = []
    configured = os.environ.get('CODEYUN_LINGNET_SOURCE')
    if configured:
        candidates.append(Path(configured))
    repository = Path(__file__).resolve().parents[3]
    candidates.extend((repository.parent / 'lingnet', repository.parent / 'lingnet-session-status'))
    for candidate in candidates:
        if (candidate / 'lingnet').is_dir() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))
            break


def _message(error: Exception) -> str:
    text = str(error).strip()
    return (text or error.__class__.__name__)[:500]


def _call(action: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Convert the original package's deterministic errors into a readable 400."""
    try:
        return action(*args, **kwargs)
    except HTTPException:
        raise
    except Exception as error:  # noqa: BLE001 - the original package uses several error classes
        raise HTTPException(400, _message(error)) from error


def _manager():
    """Build the original Combos manager with CodeYun as its resource host."""
    _load_lingnet()
    from lingnet.combos import Combos
    from lingnet.platform import current_platform

    from backend.core.ai import resource_service
    from backend.core.ai.providers.quota import refresh_resource_quota, resource_quota
    from backend.core.settings import get_settings

    def resources() -> list[dict[str, Any]]:
        return resource_service.list_model_resources() or []

    def secret(resource_id: str) -> dict[str, Any]:
        try:
            return resource_service.get_model_resource(resource_id) or {}
        except Exception:  # A disabled credential must stay unavailable to the UI.
            return {}

    def quota(resource_id: str) -> dict[str, Any] | None:
        return resource_quota(resource_id, resources())

    def refresh_quota(resource_id: str, force: bool = False) -> dict[str, Any] | None:
        return refresh_resource_quota(resource_id, resources(), force=force)

    return Combos(
        Path(get_settings().data_dir) / 'lingnet',
        current_platform(),
        resources=resources,
        secret=secret,
        source_label='CodeYun',
        save=resource_service.save_model_resource,
        delete=resource_service.delete_model_resource,
        reorder=resource_service.reorder_model_resources,
        host_apps=resource_service.list_ai_apps,
        save_host_app=resource_service.save_ai_app,
        quota=quota,
        refresh_quota=refresh_quota,
    )


def _new_keywire():
    _load_lingnet()
    from lingnet.keywire import Sessions, seal
    return Sessions(), seal


_keywire_store = None


def _wire():
    global _keywire_store
    if _keywire_store is None:
        _keywire_store = _new_keywire()
    return _keywire_store


def no_store(response: Response) -> None:
    response.headers['Cache-Control'] = 'no-store'


router = APIRouter(
    prefix='/api/lingnet-host/combinations',
    tags=['lingnet-host'],
    dependencies=[Depends(no_store)],
)


@router.get('')
def view() -> dict[str, Any]:
    return combination_view()


def combination_view() -> dict[str, Any]:
    """Public read model shared by the Lingnet UI and host-side consumers."""
    return _call(_manager().view)


def combination_manager():
    """Return the host-backed Combos manager for trusted in-process callers."""
    return _manager()


def canonical_model_name(model: str) -> str:
    """Return the shared logical model identity for display and selection."""
    _load_lingnet()
    from lingnet.model_identity import canonical_model

    return canonical_model(str(model or "").strip())


@router.put('/routes/{model:path}')
def save_route(model: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _call(_manager().save_verified_route, model, body.get('cells') or {})


@router.delete('/routes/{model:path}')
def delete_route(model: str) -> dict[str, bool]:
    _call(_manager().delete_route, model)
    return {'ok': True}


@router.put('/defaults/{harness}')
def save_default(harness: str, body: dict[str, Any] = Body(...)) -> dict[str, bool]:
    _call(_manager().set_default, harness, str(body.get('model') or ''))
    return {'ok': True}


@router.put('/apps/{app_id}')
def save_app(app_id: str, body: dict[str, Any] = Body(...)) -> dict[str, bool]:
    _call(_manager().set_app, app_id, body)
    return {'ok': True}


@router.put('/families')
def save_families(body: dict[str, Any] = Body(...)) -> dict[str, bool]:
    _call(_manager().set_shown_families, list(body.get('families') or []))
    return {'ok': True}


@router.put('/family-models/{family}')
def save_family_models(family: str, body: dict[str, Any] = Body(...)) -> dict[str, bool]:
    _call(_manager().set_family_models, family, body.get('order') or [], body.get('hidden') or [],
          enabled=body.get('enabled'), generation_order=body.get('generation_order') is True)
    return {'ok': True}


@router.put('/harness-families/{harness}')
def save_harness_family(harness: str, body: dict[str, Any] = Body(...)) -> dict[str, bool]:
    _call(_manager().set_harness_family, harness, str(body.get('family') or ''))
    return {'ok': True}


@router.put('/providers/{provider}/enabled')
def save_provider_enabled(provider: str, body: dict[str, Any] = Body(...)) -> dict[str, bool]:
    if not isinstance(body.get('enabled'), bool):
        raise HTTPException(422, 'enabled 必须是布尔值')
    _call(_manager().set_provider_enabled, provider, body['enabled'])
    return {'ok': True}


@router.put('/channel-order')
def save_channel_order(body: dict[str, Any] = Body(...)) -> dict[str, bool]:
    _call(_manager().reorder_channels, [str(value) for value in body.get('ids') or []])
    return {'ok': True}


@router.put('/layout/{name}')
def save_layout(name: str, body: dict[str, Any] = Body(...)) -> dict[str, bool]:
    _call(_manager().set_layout, name, list(body.get('order') or []))
    return {'ok': True}


@router.put('/channels/{rid}')
def save_channel(rid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    store, _ = _wire()
    fields = {key: value for key, value in body.items() if key not in ('api_key', 'key_box')}
    if body.get('key_box'):
        fields['api_key'] = _call(store.open_box, body['key_box'])
    manager = _manager()
    item = _call(manager.save_channel, '' if rid == '_new' else rid, fields)
    if not item.get('models') and not item.get('model_catalog'):
        _call(manager.sync_models, item.get('id') or '')
    return item


@router.post('/channels/{rid}/sync-models')
async def sync_channel_models(rid: str, force: bool = True) -> dict[str, Any]:
    rows = await run_in_threadpool(_call, _manager().sync_models, rid, force=force)
    if not rows:
        raise HTTPException(400, '这个供应在本机连不到或已停用，取不了模型列表')
    if rows[0].get('error'):
        raise HTTPException(502, rows[0]['error'])
    return rows[0]


@router.post('/catalogs/refresh')
async def refresh_catalogs() -> Any:
    return await run_in_threadpool(_call, _manager().sync_models, force=False)


@router.delete('/channels/{rid}')
def delete_channel(rid: str) -> dict[str, bool]:
    _call(_manager().delete_channel, rid)
    return {'ok': True}


@router.post('/channels/{rid}/key')
def reveal_channel_key(rid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    _, seal = _wire()
    try:
        return {'parts': _call(seal, body['public_key'], _call(_manager().channel_key, rid))}
    except KeyError as error:
        raise HTTPException(422, '缺少 Key 公钥') from error


@router.post('/keywire')
def open_keywire(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    store, _ = _wire()
    try:
        return _call(store.open, body['public_key'])
    except KeyError as error:
        raise HTTPException(422, '缺少 Key 公钥') from error


@router.post('/try')
async def try_combination(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await run_in_threadpool(
        _call, _manager().probe_combo,
        str(body.get('model') or ''), str(body.get('harness') or ''),
        str(body.get('resource') or ''), force=body.get('force') is True,
    )
