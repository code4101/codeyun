"""Calculator routes retain their user, request and error contracts."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.api.routes.stock import eastmoney as api
from backend.core.stock import calculator_service as service


@pytest.fixture
def http_client():
    app = FastAPI()
    app.include_router(api.router)
    user, session = SimpleNamespace(id=7), object()
    guard = api.router.dependencies[0].dependency
    app.dependency_overrides[guard] = lambda: None
    app.dependency_overrides[api.get_session] = lambda: session
    app.dependency_overrides[api.get_current_active_user] = lambda: user
    with TestClient(app) as client:
        yield client, app, user, session, guard


@pytest.mark.parametrize("method,path,name,body", [
    ("GET", "/calculator-workspace", "get_eastmoney_calculator_workspace", None),
    ("PUT", "/calculator-workspace", "save_eastmoney_calculator_workspace", {"items": []}),
    ("POST", "/calculator-market-quotes/sync", "sync_eastmoney_calculator_market_quotes", None),
])
def test_routes_bind_authenticated_context_and_reject_unauthorized_calls(
    monkeypatch, http_client, method, path, name, body,
):
    client, app, user, session, guard = http_client
    calls = []
    monkeypatch.setattr(service, name, lambda **kwargs: calls.append(kwargs) or {"synthetic": name})
    response = client.request(method, path, json=body)
    assert response.status_code == 200
    assert response.json() == {"synthetic": name}
    expected = {"session": session, "current_user": user}
    if body is not None:
        expected["payload"] = service.EastmoneyCalculatorWorkspaceRequest(items=[])
    assert calls == [expected]

    def unauthenticated():
        raise HTTPException(401, "synthetic no user")

    app.dependency_overrides[api.get_current_active_user] = unauthenticated
    assert client.request(method, path, json=body).status_code == 401
    app.dependency_overrides[api.get_current_active_user] = lambda: user

    def forbidden():
        raise HTTPException(403, "synthetic feature denied")

    app.dependency_overrides[guard] = forbidden
    assert client.request(method, path, json=body).status_code == 403
    assert len(calls) == 1


def test_invalid_request_is_rejected_before_service(monkeypatch, http_client):
    monkeypatch.setattr(service, "save_eastmoney_calculator_workspace",
                        lambda **kwargs: pytest.fail("Invalid input reached persistence"))
    client = http_client[0]
    response = client.put("/calculator-workspace", json={"items": [{"id": "missing-fields"}]})
    assert response.status_code == 422


def test_duplicate_stock_retains_400_without_writing(http_client):
    # The session is an object without database methods: duplicate rejection must precede any access.
    client = http_client[0]
    item = {"id": "one", "market": "HK", "symbol": "01810", "name": "synthetic", "base_price": "1"}
    response = client.put("/calculator-workspace", json={"items": [item, {**item, "id": "two"}]})
    assert response.status_code == 400
    assert response.json() == {"detail": "同一股票不能重复添加：HK.01810"}
