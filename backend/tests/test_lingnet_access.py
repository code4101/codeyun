"""灵网授权与网站超管身份分离，覆盖真实登录依赖和授权撤销。"""
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from backend.core.access.auth import create_user_access_token, get_current_active_superuser
from backend.core.access.feature_access import load_feature_access_registry, save_feature_access_policy_overrides
from backend.db import get_session
from backend.models import AppSetting, FeatureAccessPolicy, User
from backend.plugins.modules.lingnet import CodeYunHost


@pytest.fixture
def access():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    User.__table__.create(engine)
    FeatureAccessPolicy.__table__.create(engine)
    AppSetting.__table__.create(engine)  # permission changes persist the shared revision
    with Session(engine) as session:
        user = User(username="delegated", hashed_password="x", is_active=True)
        admin = User(username="admin", hashed_password="x", is_active=True, is_superuser=True)
        session.add_all([user, admin])
        session.commit()
        app = FastAPI()
        app.dependency_overrides[get_session] = lambda: session

        @app.get("/lingnet", dependencies=[Depends(CodeYunHost().admin_dependency())])
        def lingnet():
            return {"ok": True}

        @app.get("/website-admin", dependencies=[Depends(get_current_active_superuser)])
        def website_admin():
            return {"ok": True}

        with TestClient(app) as client:
            yield client, session, user, admin
    engine.dispose()


def headers(user):
    return {"Authorization": f"Bearer {create_user_access_token(user)}"}


def grant(session, user, decision):
    # Provision the feature's ancestors too: a denied parent must still block
    # a granted leaf under the shared menu/API permission contract.
    registry = load_feature_access_registry()
    overrides = {"cluster.lingnet": decision}
    parent = registry.node_map["cluster.lingnet"].parent_key
    while parent:
        overrides[parent] = "allow"
        parent = registry.node_map[parent].parent_key
    save_feature_access_policy_overrides(
        session, subject_type="user", subject_user_id=user.id,
        overrides=overrides,
    )


def test_delegation_and_revocation_do_not_grant_website_admin(access):
    client, session, user, admin = access
    assert client.get("/lingnet", headers=headers(user)).status_code == 403
    grant(session, user, "allow")
    assert client.get("/lingnet", headers=headers(user)).status_code == 200
    assert client.get("/website-admin", headers=headers(user)).status_code == 400
    session.refresh(user)
    assert not user.is_superuser
    assert client.get("/lingnet", headers=headers(admin)).status_code == 200
    grant(session, user, "deny")
    assert client.get("/lingnet", headers=headers(user)).status_code == 403


def test_login_and_active_account_are_required_even_when_feature_is_allowed(access):
    client, session, user, _ = access
    grant(session, user, "allow")
    save_feature_access_policy_overrides(
        session, subject_type="anonymous", overrides={"cluster.lingnet": "allow"},
    )
    assert client.get("/lingnet").status_code == 401
    user.is_active = False
    session.add(user)
    session.commit()
    assert client.get("/lingnet", headers=headers(user)).status_code == 400
