"""Protect auth, producer selection and input coordinates at the stream boundary."""
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.api import desktop_windows as api
from backend.core.devices import window_stream as streams


def test_padded_cropped_capture_keeps_client_origin():
    rows=streams.capture_layouts((10,70,986,749),(18,101,978,741),(17,70,979,742),
        border_x=4,border_y=4,border_top=1,resizable=True)
    row=next(r for r in rows if r['frame_width']==976 and r['frame_height']==674)
    assert (row['x'],row['y'],row['width'],row['height']) == (4,30,960,640)


def test_chrome_custom_title_border_does_not_shift_client_input():
    rows=streams.capture_layouts((10,70,986,830),(18,70,978,822),(17,70,979,823),
        border_x=4,border_y=4,border_top=1,resizable=True)
    row=next(r for r in rows if r['frame_width']==976 and r['frame_height']==755)
    assert (row['x'],row['y'],row['width'],row['height']) == (4,-1,960,752)


def test_duplicate_titles_are_rejected_before_native_capture(monkeypatch):
    service=streams.WindowStreamService()
    monkeypatch.setattr(streams,'window_metadata',lambda _: {'title':'same'})
    monkeypatch.setattr(streams.projection,'list_projection_windows',lambda: [{'title':'same'},{'title':'same'}])
    with pytest.raises(ValueError,match='同名'):
        service.create('window',1)


def test_session_ownership_and_expiration(monkeypatch):
    service=streams.WindowStreamService()
    service.sessions['peer']={'owner':1,'created':0,'seen':0}
    with pytest.raises(ValueError):
        service.session('peer',2)
    calls=[]
    monkeypatch.setattr(service,'_request',lambda *args,**kwargs:calls.append((args,kwargs)))
    monkeypatch.setattr(streams.time,'monotonic',lambda:3600)
    with pytest.raises(ValueError,match='到期'):
        service.session('peer',1)
    assert 'peer' not in service.sessions
    assert calls[0][0] == ('get','hangup')


def test_stream_routes_require_owner_and_do_not_expose_native_errors(monkeypatch):
    app=FastAPI();app.include_router(api.router,prefix='/api/desktop-windows')
    app.dependency_overrides[api.get_current_user_from_token]=lambda:SimpleNamespace(id=1,is_superuser=False)
    with TestClient(app) as client:
        assert client.get('/api/desktop-windows/stream/status').status_code==403
        assert client.post('/api/desktop-windows/stream',json={'window_id':'test'}).status_code==403
        app.dependency_overrides[api.get_current_user_from_token]=lambda:SimpleNamespace(id=1,is_superuser=True)
        def fail(*args):raise RuntimeError('SDP contains secret credential')
        monkeypatch.setattr(streams.window_stream,'create',fail)
        response=client.post('/api/desktop-windows/stream',json={'window_id':'test'})
        assert response.status_code==503
        assert 'credential' not in response.text
        assert client.post('/api/desktop-windows/stream/id',json={'action':'answer','data':{'type':'offer'}}).status_code==422
