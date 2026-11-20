from __future__ import annotations

import threading
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from backend.api.routes.resources import sealed_docs as sealed_docs_api
from backend.core.resources import sealed_docs as service
from backend.core.access.auth import create_user_access_token
from backend.core.access.service_tokens import (
    SERVICE_SCOPE_OCR_PREDICT,
    SERVICE_SCOPE_SEALED_DOCS_WRITE,
    create_service_access_token,
)
from backend.db import get_session
from backend.models import SealedDoc, SealedDocPickupCode, User


BODY = "# 密钥\n\n  API_KEY=xxxx  \n"


@pytest.fixture()
def env():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    admin = User(username="admin", hashed_password="x", is_superuser=True)
    member = User(username="member", hashed_password="x")
    session.add(admin)
    session.add(member)
    session.commit()
    session.refresh(admin)
    session.refresh(member)

    app = FastAPI()
    app.include_router(sealed_docs_api.router, prefix="/api/sealed-docs")

    def override_get_session():
        yield session

    app.dependency_overrides[get_session] = override_get_session
    service.redeem_failure_limiter.reset()
    yield {
        "client": TestClient(app, client=("127.0.0.1", 50000)),
        "session": session,
        "admin": {"Authorization": f"Bearer {create_user_access_token(admin)}"},
        "member": {"Authorization": f"Bearer {create_user_access_token(member)}"},
    }
    service.redeem_failure_limiter.reset()
    session.close()


def _put(env, slug="demo", content=BODY, headers=None):
    return env["client"].put(f"/api/sealed-docs/{slug}", headers=headers or env["admin"], json={"title": "Demo", "content": content})


def _code(env, slug="demo", headers=None, **body):
    response = env["client"].post(f"/api/sealed-docs/{slug}/codes", headers=headers or env["admin"], json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _redeem(env, code, ip=None):
    headers = {"X-Forwarded-For": ip} if ip else {}
    return env["client"].post("/api/sealed-docs/redeem", json={"code": code}, headers=headers)


def test_generate_redeem_once_then_404(env):
    assert _put(env).status_code == 201
    stored = env["session"].exec(select(SealedDoc)).one()
    assert "API_KEY" not in stored.content_encrypted

    created = _code(env, note="给 Mac")
    code = created["code"]
    assert len(code) == 14 and code.count("-") == 2
    assert set(code.replace("-", "")) <= set(service.PICKUP_CODE_ALPHABET)
    row = env["session"].exec(select(SealedDocPickupCode)).one()
    assert code.replace("-", "") not in row.code_hash

    # Normalization: lower-case, spaces and no hyphens are accepted.
    response = _redeem(env, " " + code.replace("-", " ").lower() + " ")
    assert response.status_code == 200
    assert response.text == BODY
    assert response.headers["content-type"] == "text/markdown; charset=utf-8"
    assert response.headers["cache-control"] == "no-store"

    again = _redeem(env, code)
    assert again.status_code == 404
    assert again.json() == {"detail": "取件码无效或已失效"}

    assert env["session"].exec(select(SealedDoc)).all() == []
    assert env["session"].exec(select(SealedDocPickupCode)).all() == []
    assert env["client"].get("/api/sealed-docs/demo", headers=env["admin"]).status_code == 404


def test_multiple_codes_keep_doc_until_last_is_redeemed(env):
    _put(env)
    first = _code(env)
    second = _code(env)

    assert _redeem(env, first["code"]).text == BODY
    remaining = env["client"].get("/api/sealed-docs/demo/codes", headers=env["admin"]).json()["items"]
    assert [item["id"] for item in remaining] == [second["id"]]
    assert remaining[0]["status"] == "unused"
    assert env["client"].get("/api/sealed-docs/demo", headers=env["admin"]).status_code == 200

    assert _redeem(env, second["code"]).text == BODY
    assert env["session"].exec(select(SealedDoc)).all() == []
    assert env["session"].exec(select(SealedDocPickupCode)).all() == []
    assert env["client"].get("/api/sealed-docs/demo", headers=env["admin"]).status_code == 404


def test_expired_and_revoked_codes_are_indistinguishable(env):
    _put(env)
    expired = _code(env)
    revoked = _code(env)
    row = env["session"].get(SealedDocPickupCode, expired["id"])
    row.expires_at = time.time() - 1
    env["session"].add(row)
    env["session"].commit()
    assert env["client"].post(f"/api/sealed-docs/demo/codes/{revoked['id']}/revoke", headers=env["admin"]).json()["status"] == "revoked"

    responses = [_redeem(env, expired["code"]), _redeem(env, revoked["code"]), _redeem(env, "AAAA-BBBB-CCCC")]
    assert {r.status_code for r in responses} == {404}
    assert {r.text for r in responses} == {responses[0].text}
    assert env["session"].exec(select(SealedDoc)).all() == []
    assert env["session"].exec(select(SealedDocPickupCode)).all() == []


def test_cleanup_deletes_expired_codes_and_docs_without_valid_codes(env):
    _put(env, slug="orphan")
    _put(env)
    orphan_code = _code(env, slug="orphan")
    expired_code = _code(env)
    valid_code = _code(env)
    for code_id in (orphan_code["id"], expired_code["id"]):
        row = env["session"].get(SealedDocPickupCode, code_id)
        row.expires_at = time.time() - 1
        env["session"].add(row)
    env["session"].commit()

    result = service.cleanup_inactive_resources(env["session"])

    assert result == {"deleted_codes": 2, "deleted_docs": 1}
    assert env["client"].get("/api/sealed-docs/orphan", headers=env["admin"]).status_code == 404
    assert env["client"].get("/api/sealed-docs/demo", headers=env["admin"]).status_code == 200
    rows = env["session"].exec(select(SealedDocPickupCode)).all()
    assert [row.id for row in rows] == [valid_code["id"]]


def test_revoke_last_valid_code_cleans_document_immediately(env):
    _put(env)
    first = _code(env)
    second = _code(env)

    response = env["client"].post(f"/api/sealed-docs/demo/codes/{first['id']}/revoke", headers=env["admin"])
    assert response.status_code == 200
    assert env["client"].get("/api/sealed-docs/demo", headers=env["admin"]).status_code == 200
    remaining = env["client"].get("/api/sealed-docs/demo/codes", headers=env["admin"]).json()["items"]
    assert [item["id"] for item in remaining] == [second["id"]]

    response = env["client"].post(f"/api/sealed-docs/demo/codes/{second['id']}/revoke", headers=env["admin"])
    assert response.json()["status"] == "revoked"
    assert env["session"].exec(select(SealedDoc)).all() == []
    assert env["session"].exec(select(SealedDocPickupCode)).all() == []
    assert env["client"].get("/api/sealed-docs/demo", headers=env["admin"]).status_code == 404


def test_concurrent_redeem_succeeds_once(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'sealed.db'}", connect_args={"check_same_thread": False, "timeout": 30})
    SQLModel.metadata.create_all(engine)
    actor = service.SealedDocActor(kind="user", user_id=None)
    with Session(engine) as session:
        service.put_doc(session, "demo", title="", content=BODY, actor=actor)
        code = service.create_pickup_code(session, "demo", actor=actor)["code"]
    results: list[str | None] = []
    barrier = threading.Barrier(8)

    def worker():
        barrier.wait()
        with Session(engine) as own:
            results.append(service.redeem_pickup_code(own, code, client_ip="1.2.3.4"))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 8
    assert [r for r in results if r is not None] == [BODY]
    with Session(engine) as session:
        assert session.exec(select(SealedDoc)).all() == []
        assert session.exec(select(SealedDocPickupCode)).all() == []
    engine.dispose()


def test_concurrent_distinct_codes_each_redeem_once_then_cleanup(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'sealed-multi.db'}", connect_args={"check_same_thread": False, "timeout": 30})
    SQLModel.metadata.create_all(engine)
    actor = service.SealedDocActor(kind="user", user_id=None)
    with Session(engine) as session:
        service.put_doc(session, "demo", title="", content=BODY, actor=actor)
        codes = [service.create_pickup_code(session, "demo", actor=actor)["code"] for _ in range(2)]
    results: list[str | None] = []
    barrier = threading.Barrier(2)

    def worker(code: str):
        barrier.wait()
        with Session(engine) as own:
            results.append(service.redeem_pickup_code(own, code, client_ip="1.2.3.4"))

    threads = [threading.Thread(target=worker, args=(code,)) for code in codes]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [BODY, BODY]
    with Session(engine) as session:
        assert session.exec(select(SealedDoc)).all() == []
        assert session.exec(select(SealedDocPickupCode)).all() == []
    engine.dispose()


def test_service_token_can_write_but_not_read(env):
    created = create_service_access_token(env["session"], label="sealed", scopes=[SERVICE_SCOPE_SEALED_DOCS_WRITE])
    bearer = {"Authorization": f"Bearer {created['plaintext_value']}"}
    legacy = {"Token": created["plaintext_value"]}

    assert _put(env, headers=bearer).status_code == 201
    assert _put(env, content="v2", headers=legacy).status_code == 200
    code = _code(env, headers=bearer, ttl_minutes=5)
    assert code["created_by"].startswith("service:")
    assert code["expires_at"] - code["created_at"] == pytest.approx(300, abs=1)

    client = env["client"]
    assert client.get("/api/sealed-docs/demo", headers=bearer).status_code == 401
    assert client.get("/api/sealed-docs/demo", headers=legacy).status_code == 401
    assert client.get("/api/sealed-docs", headers=bearer).status_code == 401
    assert client.get("/api/sealed-docs/demo/codes", headers=bearer).status_code == 401
    assert client.delete("/api/sealed-docs/demo", headers=bearer).status_code == 401
    assert client.get("/api/sealed-docs/demo", headers=env["admin"]).json()["content"] == "v2"

    other = create_service_access_token(env["session"], label="ocr", scopes=[SERVICE_SCOPE_OCR_PREDICT])
    assert _put(env, headers={"Authorization": f"Bearer {other['plaintext_value']}"}).status_code == 403


def test_anonymous_and_member_cannot_use_management_api(env):
    _put(env)
    client = env["client"]
    for headers in ({}, env["member"]):
        assert client.get("/api/sealed-docs", headers=headers).status_code in {400, 401}
        assert client.get("/api/sealed-docs/demo", headers=headers).status_code in {400, 401}
        assert client.get("/api/sealed-docs/demo/codes", headers=headers).status_code in {400, 401}
        assert client.delete("/api/sealed-docs/demo", headers=headers).status_code in {400, 401}
        assert client.post("/api/sealed-docs/demo/codes", headers=headers, json={}).status_code in {401, 403}
        assert client.put("/api/sealed-docs/demo", headers=headers, json={"content": "x"}).status_code in {401, 403}
    assert client.get("/api/sealed-docs/demo", headers=env["admin"]).json()["content"] == BODY


def test_admin_crud_validation_and_size_limit(env):
    client = env["client"]
    assert _put(env, slug="Bad_Slug").status_code == 400
    assert _put(env, slug="redeem").status_code == 400
    assert _put(env, content="x" * (service.MAX_CONTENT_BYTES + 1)).status_code == 413
    assert _put(env, content="x" * service.MAX_CONTENT_BYTES).status_code == 201
    items = client.get("/api/sealed-docs", headers=env["admin"]).json()["items"]
    assert [item["slug"] for item in items] == ["demo"] and "content" not in items[0]
    assert client.post("/api/sealed-docs/demo/codes", headers=env["admin"], json={"ttl_minutes": 1441}).status_code == 422
    assert _code(env)["expires_at"] - time.time() == pytest.approx(3600, abs=5)
    assert client.delete("/api/sealed-docs/demo", headers=env["admin"]).status_code == 204
    assert client.get("/api/sealed-docs/demo", headers=env["admin"]).status_code == 404
    assert env["session"].exec(select(SealedDocPickupCode)).all() == []


def test_redeem_rate_limit_per_ip(env):
    _put(env)
    code = _code(env)["code"]
    for _ in range(service.REDEEM_FAILURE_LIMIT):
        assert _redeem(env, "ZZZZ-ZZZZ-ZZZZ", ip="9.9.9.9").status_code == 404
    assert _redeem(env, code, ip="9.9.9.9").status_code == 429
    # Another IP is unaffected and the valid code was not consumed by the blocked call.
    assert _redeem(env, code, ip="8.8.8.8").status_code == 200


def test_limiter_window_expires():
    limiter = service.RedeemFailureLimiter(limit=2, window_seconds=600)
    limiter.record_failure("ip", now=1000)
    limiter.record_failure("ip", now=1001)
    assert limiter.is_blocked("ip", now=1002)
    assert not limiter.is_blocked("ip", now=1601)


def test_client_ip_trusts_forwarded_for_only_behind_loopback(env):
    app = env["client"].app
    direct = TestClient(app, client=("203.0.113.5", 1))
    for _ in range(service.REDEEM_FAILURE_LIMIT):
        direct.post("/api/sealed-docs/redeem", json={"code": "x"}, headers={"X-Forwarded-For": f"10.0.0.{_}"})
    # Spoofed X-Forwarded-For from a non-proxy peer does not escape the limit.
    assert direct.post("/api/sealed-docs/redeem", json={"code": "x"}, headers={"X-Forwarded-For": "10.9.9.9"}).status_code == 429
    # Behind the local proxy, the right-most hop (added by the proxy) is the client.
    proxied = env["client"].post("/api/sealed-docs/redeem", json={"code": "x"}, headers={"X-Forwarded-For": "1.1.1.1, 203.0.113.5"})
    assert proxied.status_code == 429


PROXY_HEADERS = {"Host": "127.0.0.1:8000", "X-Forwarded-Host": "code4101.com", "X-Forwarded-Proto": "https"}


def _pickup(env, code, headers=None):
    return env["client"].get(f"/api/sealed-docs/pickup/{code}", headers=headers or PROXY_HEADERS)


def test_pickup_link_does_not_consume_code_and_hides_body(env):
    _put(env, slug="mac-setup")
    created = env["client"].post(
        "/api/sealed-docs/mac-setup/codes", headers={**env["admin"], **PROXY_HEADERS}, json={"ttl_minutes": 15}
    ).json()
    code = created["code"]
    assert created["pickup_url"] == f"https://code4101.com/api/sealed-docs/pickup/{code}"

    for _ in range(2):
        response = _pickup(env, code)
        assert response.status_code == 200
        assert response.headers["content-type"] == "text/markdown; charset=utf-8"
        assert response.headers["cache-control"] == "no-store"
    text = response.text
    assert text.startswith("# 取件：Demo\n")
    assert "API_KEY" not in text
    assert "（北京时间） 前有效" in text
    assert (
        "mkdir -p ~/.sealed && curl -fsS -X POST https://code4101.com/api/sealed-docs/redeem "
        "-H 'Content-Type: application/json' -d '{\"code\":\"" + code + "\"}' "
        "-o ~/.sealed/mac-setup.md && chmod 600 ~/.sealed/mac-setup.md"
    ) in text
    assert "sed '/<!-- sealed:secrets -->/q' ~/.sealed/mac-setup.md" in text
    # Lower-case / unhyphenated links still resolve; prefetches leave the code unused.
    assert _pickup(env, code.replace("-", "").lower()).status_code == 200
    assert env["client"].get("/api/sealed-docs/mac-setup/codes", headers=env["admin"]).json()["items"][0]["status"] == "unused"

    assert _redeem(env, code).text == BODY
    gone = _pickup(env, code)
    assert gone.status_code == 404
    assert gone.json() == {"detail": "取件码无效或已失效"}


def test_pickup_base_url_falls_back_to_public_domain(env):
    _put(env)
    created = _code(env)  # No X-Forwarded-*: the Host header the caller used.
    assert created["pickup_url"].startswith("http://testserver/api/sealed-docs/pickup/")
    local = env["client"].post("/api/sealed-docs/demo/codes", headers={**env["admin"], "Host": "localhost:8000"}, json={}).json()
    assert local["pickup_url"].startswith("https://code4101.com/api/sealed-docs/pickup/")
    text = _pickup(env, local["code"], headers={"Host": "localhost:8000"}).text
    assert "curl -fsS -X POST https://code4101.com/api/sealed-docs/redeem" in text


def test_pickup_failures_share_redeem_rate_limit(env):
    _put(env)
    code = _code(env)["code"]
    headers = {**PROXY_HEADERS, "X-Forwarded-For": "7.7.7.7"}
    for _ in range(service.REDEEM_FAILURE_LIMIT - 1):
        assert _pickup(env, "ZZZZ-ZZZZ-ZZZZ", headers=headers).status_code == 404
    assert _redeem(env, "ZZZZ-ZZZZ-ZZZZ", ip="7.7.7.7").status_code == 404
    assert _pickup(env, code, headers=headers).status_code == 429
    assert _redeem(env, code, ip="7.7.7.7").status_code == 429


def test_pickup_slug_is_reserved(env):
    assert _put(env, slug="pickup").status_code == 400
