"""账号密码插件：SQLite 持久化、密文落库、按用户隔离。"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from backend.core.access.auth import get_current_active_user, get_optional_current_user_from_token
from backend.db import get_session
from backend.models import User
from backend.plugins.modules.vault import api as vault_api
from backend.plugins.modules.vault.models import VaultAccount


@pytest.fixture
def vault_env():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    users = {
        "a": User(id=1, username="vault-a", hashed_password="x"),
        "b": User(id=2, username="vault-b", hashed_password="x"),
    }
    session.add_all(users.values())
    session.commit()

    current = {"user": users["a"]}
    app = FastAPI()
    app.include_router(vault_api.router, prefix="/api/vault")
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_active_user] = lambda: current["user"]
    app.dependency_overrides[get_optional_current_user_from_token] = lambda: current["user"]

    with TestClient(app) as client:
        yield client, session, current, users
    session.close()


def _create(client: TestClient, password: str = "s3cret!") -> dict:
    response = client.post(
        "/api/vault/accounts",
        json={"url": "example.com", "username": "alice", "password": password, "note": "工作"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_accounts_are_encrypted_and_never_listed_with_plaintext(vault_env):
    client, session, _, _ = vault_env
    created = _create(client)
    assert created["has_password"] is True
    assert "password" not in created
    assert created["site_key"] == "https://example.com"

    row = session.exec(select(VaultAccount)).one()
    assert row.password_ciphertext
    assert "s3cret!" not in row.password_ciphertext

    listing = client.get("/api/vault/accounts").json()
    assert listing["total"] == 1
    assert "password" not in listing["items"][0]

    revealed = client.post(f"/api/vault/accounts/{created['id']}/reveal")
    assert revealed.status_code == 200
    assert revealed.json() == {"password": "s3cret!"}


def test_update_without_password_keeps_existing_secret(vault_env):
    client, _, _, _ = vault_env
    created = _create(client)
    response = client.put(
        f"/api/vault/accounts/{created['id']}",
        json={"url": "example.com", "username": "alice2", "password": None, "note": "改了用户名"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["username"] == "alice2"
    assert client.post(f"/api/vault/accounts/{created['id']}/reveal").json()["password"] == "s3cret!"

    response = client.put(
        f"/api/vault/accounts/{created['id']}",
        json={"url": "example.com", "username": "alice2", "password": "new-pass", "note": ""},
    )
    assert response.status_code == 200
    assert client.post(f"/api/vault/accounts/{created['id']}/reveal").json()["password"] == "new-pass"


def test_accounts_are_isolated_between_users(vault_env):
    client, _, current, users = vault_env
    created = _create(client)

    current["user"] = users["b"]
    assert client.get("/api/vault/accounts").json() == {"items": [], "total": 0}
    assert client.post(f"/api/vault/accounts/{created['id']}/reveal").status_code == 404
    assert client.put(
        f"/api/vault/accounts/{created['id']}",
        json={"url": "example.com", "username": "mallory", "password": None, "note": ""},
    ).status_code == 404
    assert client.delete(f"/api/vault/accounts/{created['id']}").status_code == 404

    current["user"] = users["a"]
    assert client.delete(f"/api/vault/accounts/{created['id']}").status_code == 204
    assert client.get("/api/vault/accounts").json()["total"] == 0


def test_sample_accounts_fill_empty_vault_once(vault_env):
    client, session, current, users = vault_env
    response = client.post("/api/vault/sample-accounts")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == len(vault_api.SAMPLE_ACCOUNTS)
    assert body["total"] == len(vault_api.SAMPLE_ACCOUNTS)
    assert all("password" not in item for item in body["items"])

    rows = session.exec(select(VaultAccount)).all()
    for row in rows:
        assert row.password_ciphertext
        plaintext = next(
            password
            for url, username, password, _ in vault_api.SAMPLE_ACCOUNTS
            if url == row.url and username == row.username
        )
        assert plaintext not in row.password_ciphertext

    serialized = str(body).lower()
    assert all(marker not in serialized for marker in ("qq.com", "gmail.com", "10.158.", "877362867"))
    assert all(item["url"].startswith(("http://", "https://")) for item in body["items"])

    again = client.post("/api/vault/sample-accounts").json()
    assert again["created"] == 0
    assert again["total"] == len(vault_api.SAMPLE_ACCOUNTS)

    current["user"] = users["b"]
    assert client.get("/api/vault/accounts").json()["total"] == 0


def test_lock_password_is_optional_and_isolated(vault_env):
    client, _, current, users = vault_env
    assert client.get("/api/vault/lock").json() == {"has_password": False}
    # 没设置解锁密码时，空密码直接解锁。
    assert client.post("/api/vault/unlock", json={"password": ""}).status_code == 204

    assert client.put("/api/vault/lock", json={"password": "open-sesame"}).status_code == 204
    assert client.get("/api/vault/lock").json() == {"has_password": True}
    assert client.post("/api/vault/unlock", json={"password": "wrong"}).status_code == 403
    assert client.post("/api/vault/unlock", json={"password": "open-sesame"}).status_code == 204

    # 解锁密码按用户隔离。
    current["user"] = users["b"]
    assert client.get("/api/vault/lock").json() == {"has_password": False}
    assert client.post("/api/vault/unlock", json={"password": ""}).status_code == 204

    # 空字符串清除密码。
    current["user"] = users["a"]
    assert client.put("/api/vault/lock", json={"password": ""}).status_code == 204
    assert client.get("/api/vault/lock").json() == {"has_password": False}
    assert client.post("/api/vault/unlock", json={"password": ""}).status_code == 204


def test_create_validation_and_site_key_normalization(vault_env):
    client, _, _, _ = vault_env
    assert client.post("/api/vault/accounts", json={"url": "", "username": "a", "password": "p"}).status_code == 422
    assert client.post("/api/vault/accounts", json={"url": "a.com", "username": "", "password": "p"}).status_code == 422
    assert client.post("/api/vault/accounts", json={"url": "a.com", "username": "a", "password": ""}).status_code == 422
    assert vault_api.normalize_site_key("HTTPS://Example.COM/path/") == "https://example.com/path"
    assert vault_api.normalize_site_key("example.com/") == "https://example.com"
