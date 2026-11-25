from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from backend.core.access import auth
from backend.core.runtime import lingnet_service
from backend.db import get_session
from backend.models import User
from backend.plugins.modules import lingnet


def test_preview_identity_uses_host_login_and_feature_permission(monkeypatch):
    monkeypatch.delenv("LINGNET2_PREVIEW_IDENTITY", raising=False)
    monkeypatch.setattr(lingnet_service, "register_runtime_proxy", lambda app: None)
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
            isolated.add_all([regular, denied])
            isolated.commit()
            identity = {"id": str(regular.id), "name": regular.nickname, "superuser": False}
            token = auth.create_user_access_token(regular)
            denied_token = auth.create_user_access_token(denied)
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
    finally:
        engine.dispose()
