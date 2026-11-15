from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import backend.app as app_module


def test_development_backend_restart_api_queues_request(monkeypatch):
    monkeypatch.setattr(app_module, "settings", SimpleNamespace(is_development=True))
    monkeypatch.setattr(
        app_module,
        "request_backend_restart",
        lambda **kwargs: {"request_id": "request-1", **kwargs},
    )

    response = asyncio.run(app_module.restart_development_backend())

    assert response == {
        "status": "accepted",
        "request_id": "request-1",
        "message": "Backend restart requested",
    }


def test_backend_restart_api_now_still_waits_for_lingnet_and_only_force_interrupts(monkeypatch):
    monkeypatch.setattr(app_module, "settings", SimpleNamespace(is_development=True))
    requests = []
    monkeypatch.setattr(app_module, "request_backend_restart", lambda **kwargs: requests.append(kwargs) or {"request_id": "r"})

    asyncio.run(app_module.restart_development_backend(now=True))
    asyncio.run(app_module.restart_development_backend(force=True))

    assert [request["immediate"] for request in requests] == [False, True]


def test_backend_restart_api_is_unavailable_outside_development(monkeypatch):
    monkeypatch.setattr(app_module, "settings", SimpleNamespace(is_development=False))

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(app_module.restart_development_backend())

    assert exc_info.value.status_code == 404


def test_local_reload_status_matches_full_app_assembly_and_is_read_only(monkeypatch):
    monkeypatch.setattr(app_module, 'settings', SimpleNamespace(is_development=True))
    modules = app_module.app.state.local_api_reload
    routes = list(app_module.app.routes)
    def unexpected_refresh(*args, **kwargs):
        pytest.fail('status inspection must not execute candidate source')
    for module in modules:
        monkeypatch.setattr(module, 'refresh', unexpected_refresh)
    response = asyncio.run(app_module.read_local_api_reload_status())
    from backend.core.services.reload_policy import LOCAL_APIS
    assert len(response['modules']) == len(modules) == len(LOCAL_APIS)
    for module, view in zip(modules, response['modules']):
        assert view['state'] == 'active'
        assert view['active_revision'] == view['disk_revision']
        assert all(route in routes for route in module.routes)
        from fastapi.routing import APIRoute
        assert sum(isinstance(r, APIRoute) and (r.path == module.spec.prefix or r.path.startswith(module.spec.prefix + '/')) for r in routes) == len(module.routes)
    assert app_module.app.routes == routes


def test_local_reload_status_requires_device_auth_and_development(monkeypatch):
    from backend.core.access.auth import verify_api_token
    route = next(r for r in app_module.app.routes if getattr(r, 'path', '') == '/api/dev/local-api-reload')
    assert any(d.call is verify_api_token for d in route.dependant.dependencies)
    monkeypatch.setattr(app_module, 'settings', SimpleNamespace(is_development=False))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(app_module.read_local_api_reload_status())
    assert exc.value.status_code == 404
