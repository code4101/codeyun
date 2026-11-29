from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from backend.core.access import auth
from backend.core.runtime import lingnet2_service, lingnet_service
from backend.db import get_session
from backend.models import User
from backend.plugins.modules import lingnet


def test_preview_identity_uses_host_login_and_feature_permission(monkeypatch, tmp_path):
    monkeypatch.delenv("LINGNET2_PREVIEW_IDENTITY", raising=False)
    monkeypatch.setattr(lingnet_service, "register_runtime_proxy", lambda app: None)
    monkeypatch.setattr(lingnet2_service, "get_settings", lambda: type("Settings", (), {"data_dir": tmp_path})())
    monkeypatch.setattr(auth, "SECRET_KEY", "isolated-preview-identity-secret")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    User.__table__.create(engine)

    def session():
        with Session(engine) as isolated:
            yield isolated

    def check_feature(_session, *, feature_key, current_user):
        assert feature_key == "cluster.lingnet"
        if current_user.username == "denied":
            raise HTTPException(403)

    monkeypatch.setattr(lingnet, "ensure_feature_access", check_feature)
    app = FastAPI()
    app.dependency_overrides[get_session] = session
    lingnet.register(app)
    try:
        with Session(engine) as isolated:
            regular = User(username="member", nickname="选定名称", hashed_password="fixture")
            denied = User(username="denied", hashed_password="fixture")
            inactive = User(username="inactive-owner", hashed_password="fixture", is_active=False)
            isolated.add_all([regular, denied, inactive])
            isolated.commit()
            identity = {"id": str(regular.id), "name": regular.nickname, "superuser": False}
            token = auth.create_user_access_token(regular)
            denied_token = auth.create_user_access_token(denied)
            owners = f"{regular.id},{denied.id},{inactive.id}"
            names = {str(regular.id): "选定名称", str(denied.id): "denied"}
        with TestClient(app) as browser:
            headers = {"Authorization": f"Bearer {token}", "X-User-Id": "spoofed"}
            route = lingnet.PREVIEW_IDENTITY_PATH
            assert browser.get(route, headers=headers).status_code == 404
            monkeypatch.setenv("LINGNET2_PREVIEW_IDENTITY", "1")
            assert browser.get(route, headers={"X-User-Id": "spoofed"}).status_code == 401
            assert browser.get(route, headers={"Authorization": f"Bearer {denied_token}"}).status_code == 403
            response = browser.get(route, headers=headers)
            assert response.json() == {**identity, "issuer": "codeyun"}
            assert response.headers["Cache-Control"] == "no-store"
            production = lingnet.PRODUCTION_IDENTITY_PATH
            assert browser.get(production, headers=headers).status_code == 404
            assert browser.get("/api/lingnet2/api/health").status_code == 404
            switch = tmp_path / "lingnet2-release"
            switch.write_text("staging", encoding="utf-8")
            assert browser.get("/api/lingnet-host/release").json() == {"mode": "off"}
            assert browser.get("/api/lingnet2/api/health").status_code == 404
            assert browser.get(production).status_code == 401
            assert browser.get(production, headers=headers).json() == {**identity, "issuer": "codeyun"}
            assert browser.get(production, headers={"Authorization": f"Bearer {denied_token}"}).status_code == 403
            owner_route = production + "/folder-owners"
            assert browser.get(owner_route, params={"ids": owners}).status_code == 401
            assert browser.get(owner_route, params={"ids": "1,invalid"}, headers=headers).status_code == 422
            assert browser.get(owner_route, params={"ids": owners}, headers={"Authorization": f"Bearer {denied_token}"}).status_code == 403
            found = browser.get(owner_route, params={"ids": owners}, headers=headers)
            assert found.json() == {"issuer": "codeyun", "names": names}
            assert found.headers["Cache-Control"] == "no-store"
            switch.write_text("primary", encoding="utf-8")
            release = browser.get("/api/lingnet-host/release")
            assert release.json() == {"mode": "primary"}
            assert release.headers["X-LingNet-Takeover"] == "1"
    finally:
        engine.dispose()
