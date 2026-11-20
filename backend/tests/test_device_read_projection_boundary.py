"""Device views keep local routing details and tokens out of public projections."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine
from sqlalchemy.pool import StaticPool

from backend.api.routes.devices import device as api
from backend.models import UserDevice
from backend.core.devices.projection import read_device_entry


@pytest.mark.parametrize("mode,url,visible", [
    ("local", "http://private-local", None),
    ("remote", "https://synthetic.invalid", "https://synthetic.invalid"),
    ("remote", None, None),
])
def test_public_view_preserves_identity_but_never_token(mode, url, visible):
    entry = UserDevice(entry_id="entry", user_id=7, device_id="device", name="设备",
                       mode=mode, server_url=url, token="synthetic-secret", is_active=False,
                       order_index=3, created_at=10.0, updated_at=20.0)
    before = entry.model_dump()
    result = read_device_entry(entry)
    assert result.id == "entry" and result.device_id == "device" and result.user_id == 7
    assert result.alias == result.name == "设备" and result.is_active is False
    assert result.server_url == result.device.server_url == visible
    assert result.device.type == ("LocalDevice" if mode == "local" else "RemoteDevice")
    assert result.device.order_index == 3
    assert result.created_at == result.device.created_at == 10.0
    assert result.updated_at == result.device.updated_at == 20.0
    assert "synthetic-secret" not in result.model_dump_json()
    assert result.device.api_token is None and "token" not in result.model_dump()
    assert entry.model_dump() == before


def test_device_http_list_keeps_user_filter_and_order():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    UserDevice.__table__.create(engine)
    with Session(engine) as session:
        session.add_all([
            UserDevice(entry_id="second", device_id="d2", user_id=7, name="second", mode="local", token="secret", order_index=2),
            UserDevice(entry_id="first", device_id="d1", user_id=7, name="first", mode="remote", token="secret", order_index=1, server_url="https://synthetic.invalid"),
            UserDevice(entry_id="other", device_id="d3", user_id=8, name="other", mode="local", token="secret", order_index=0),
        ])
        session.commit()
        app = FastAPI(); app.include_router(api.router, prefix="/device")
        app.dependency_overrides[api.get_session] = lambda: session
        app.dependency_overrides[api.get_current_user_from_token] = lambda: SimpleNamespace(id=7)
        with TestClient(app) as client:
            response = client.get("/device/")
            assert response.status_code == 200
            assert [item["id"] for item in response.json()] == ["first", "second"]
            assert "secret" not in response.text
            assert response.json()[1]["server_url"] is None
    engine.dispose()


def test_old_device_and_attendance_views_share_one_provider():
    from backend.api.routes.attendance import attendance
    assert api._entry_read is attendance._entry_read is read_device_entry
