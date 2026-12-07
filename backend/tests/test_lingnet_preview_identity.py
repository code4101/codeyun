from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from backend.core.access import auth
from backend.db import get_session
from backend.models import User
from backend.plugins.modules import lingnet


def test_preview_identity_uses_host_login_and_feature_permission(monkeypatch, tmp_path):
    monkeypatch.delenv("LINGNET_PREVIEW_IDENTITY", raising=False)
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
            admin = User(username="admin", hashed_password="fixture", is_superuser=True)
            isolated.add_all([regular, denied, inactive, admin])
            isolated.commit()
            identity = {"id": str(regular.id), "name": regular.nickname, "superuser": False}
            token = auth.create_user_access_token(regular)
            denied_token = auth.create_user_access_token(denied)
            admin_token = auth.create_user_access_token(admin)
            owners = f"{regular.id},{denied.id},{inactive.id}"
            names = {str(regular.id): "选定名称", str(denied.id): "denied"}
            accounts = [
                {"id": str(denied.id), "name": "denied", "superuser": False},
                {"id": str(regular.id), "name": "选定名称", "superuser": False},
                {"id": str(admin.id), "name": "admin", "superuser": True},
            ]
        with TestClient(app) as browser:
            headers = {"Authorization": f"Bearer {token}", "X-User-Id": "spoofed"}
            admin_headers = {"Authorization": f"Bearer {admin_token}"}
            route = lingnet.PREVIEW_IDENTITY_PATH
            assert browser.get(route, headers=headers).status_code == 404
            assert browser.get(route + "/accounts", headers=admin_headers).status_code == 404
            monkeypatch.setenv("LINGNET_PREVIEW_IDENTITY", "1")
            assert browser.get(route, headers={"X-User-Id": "spoofed"}).status_code == 401
            assert browser.get(route, headers={"Authorization": f"Bearer {denied_token}"}).status_code == 403
            response = browser.get(route, headers=headers)
            assert response.json() == {**identity, "issuer": "codeyun"}
            assert response.headers["Cache-Control"] == "no-store"
            listed = browser.get(route + "/accounts", headers=admin_headers)
            assert listed.json() == {"issuer": "codeyun", "accounts": accounts}
            assert listed.headers["Cache-Control"] == "no-store"
            assert browser.get(route + "/accounts", headers=headers).status_code == 403
            assert browser.get(route + "/accounts").status_code == 401
            production = lingnet.PRODUCTION_IDENTITY_PATH
            assert browser.get(production).status_code == 401
            assert browser.get(production, headers=headers).json() == {**identity, "issuer": "codeyun"}
            assert browser.get(production, headers={"Authorization": f"Bearer {denied_token}"}).status_code == 403
            assert browser.get(production + "/accounts", headers=admin_headers).json() == {
                "issuer": "codeyun", "accounts": accounts}
            owner_route = production + "/folder-owners"
            assert browser.get(owner_route, params={"ids": owners}).status_code == 401
            assert browser.get(owner_route, params={"ids": "1,invalid"}, headers=headers).status_code == 422
            assert browser.get(owner_route, params={"ids": owners}, headers={"Authorization": f"Bearer {denied_token}"}).status_code == 403
            found = browser.get(owner_route, params={"ids": owners}, headers=headers)
            assert found.json() == {"issuer": "codeyun", "names": names}
            assert found.headers["Cache-Control"] == "no-store"
            release = browser.get("/api/lingnet-host/release")
            assert release.json() == {"mode": "primary", "nativeNodeTransport": True}
            assert release.headers["Cache-Control"] == "no-store"
    finally:
        engine.dispose()
