"""Documentation work must not block service health or publish stale schemas."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import threading
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
import fastapi.applications
from backend.core.services.openapi_delivery import install_openapi_delivery
from backend.core.services.local_api_reload import LocalApiReload
from backend.core.services.reload_policy import LocalApi


def test_cold_build_coalesces_and_health_remains_available(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    original = fastapi.applications.get_openapi
    calls = []
    def build(**kwargs):
        calls.append(1); entered.set(); assert release.wait(5)
        return original(**kwargs)
    app = FastAPI()
    @app.get('/health')
    async def health(): return {'ok': True}
    expected = app.openapi(); app.openapi_schema = None
    install_openapi_delivery(app)
    monkeypatch.setattr(fastapi.applications, 'get_openapi', build)
    with TestClient(app) as client, ThreadPoolExecutor() as pool:
        first = pool.submit(client.get, '/openapi.json')
        try:
            assert entered.wait(2)
            second = pool.submit(client.get, '/openapi.json')
            assert pool.submit(client.get, '/health').result(timeout=1).json() == {'ok': True}
        finally: release.set()
        assert first.result().json() == second.result().json() == expected
    assert len(calls) == 1


def test_route_update_during_build_does_not_restore_old_schema(tmp_path, monkeypatch):
    app = FastAPI(); source = tmp_path / 'api.py'
    def code(value):
        return "from fastapi import APIRouter\nrouter=APIRouter()\n@router.get('/value')\ndef value():\n    \""+value+"\"\n    return '"+value+"'\n"
    source.write_text(code('old'),encoding='utf-8')
    module = LocalApiReload(app,tmp_path,LocalApi('api.py','/demo','demo'))
    install_openapi_delivery(app)
    entered, release = threading.Event(), threading.Event()
    original = fastapi.applications.get_openapi
    def build(**kw):
        entered.set(); assert release.wait(5); return original(**kw)
    monkeypatch.setattr(fastapi.applications,'get_openapi',build)
    with TestClient(app) as client, ThreadPoolExecutor() as pool:
        pending = pool.submit(client.get,'/openapi.json')
        try:
            assert entered.wait(2)
            source.write_text(code('new'),encoding='utf-8'); module.refresh()
            assert client.get('/demo/value').json() == 'new'
        finally: release.set()
        old = pending.result().json()
        assert old['paths']['/demo/value']['get']['description'] == 'old'
        assert app.openapi_schema is None
        new = client.get('/openapi.json').json()
        assert new['paths']['/demo/value']['get']['description'] == 'new'
        source.write_text('invalid !!!',encoding='utf-8');module.refresh()
        assert client.get('/openapi.json').json() == new
        assert client.get('/demo/value').json() == 'new'


def test_generation_failure_can_retry_without_affecting_business(monkeypatch):
    app=FastAPI();app.add_api_route('/value',lambda: 1);install_openapi_delivery(app)
    original=fastapi.applications.get_openapi
    def broken(**kw): raise RuntimeError('failed')
    monkeypatch.setattr(fastapi.applications,'get_openapi',broken)
    with TestClient(app,raise_server_exceptions=False) as client:
        assert client.get('/openapi.json').status_code == 500
        assert app.openapi_schema is None and client.get('/value').json() == 1
        monkeypatch.setattr(fastapi.applications,'get_openapi',original)
        assert client.get('/openapi.json').status_code == 200


def test_root_path_docs_disabled_and_lifecycle():
    events=[]
    @asynccontextmanager
    async def lifespan(app):
        events.append('start');yield;events.append('stop')
    app=FastAPI(lifespan=lifespan,root_path='/proxy');install_openapi_delivery(app)
    with TestClient(app) as client:
        for _ in range(2): assert client.get('/openapi.json').json()['servers'] == [{'url':'/proxy'}]
        assert client.get('/docs').status_code == 200
        assert events == ['start']
    assert events == ['start','stop']
    disabled=FastAPI(openapi_url=None);install_openapi_delivery(disabled)
    with TestClient(disabled) as client: assert client.get('/openapi.json').status_code == 404
