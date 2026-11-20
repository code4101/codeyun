from types import SimpleNamespace
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from backend.api.routes.messaging import wechat_archive as api
from backend.core.messaging import wechat_agent_doctor as doctor


@pytest.mark.parametrize('role, expected', [('owner', 200), ('member', 403), ('anonymous', 401)])
def test_diagnostics_enforces_owner_and_returns_actionable_health(monkeypatch, role, expected):
    app = FastAPI()
    app.include_router(api.router, prefix='/api/wechat-archive')
    app.dependency_overrides[api.require_wechat_archive_access] = lambda: None
    def user():
        if role == 'anonymous':
            raise HTTPException(status_code=401, detail='authentication required')
        return SimpleNamespace(is_superuser=role == 'owner')
    app.dependency_overrides[api.get_current_active_user] = user
    calls = []
    report = {'ok': False, 'health': 'degraded', 'configured_chats': 16,
              'findings': [{'code': 'delivery_unconfirmed', 'uncertain_send_ids': [34]}]}
    def diagnose():
        calls.append(True)
        return report
    monkeypatch.setattr(doctor, 'diagnose_wechat_agent', diagnose)
    with TestClient(app) as client:
        response = client.get('/api/wechat-archive/agent/diagnostics')
    assert response.status_code == expected
    assert calls == ([True] if role == 'owner' else [])
    if role == 'owner':
        assert response.json() == report
