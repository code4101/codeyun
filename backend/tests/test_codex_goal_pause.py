"""Explicit pause preserves the native Goal and never starts a model turn."""
import pytest

from backend.core.codex import app_server


def test_pause_preserves_goal_and_uses_only_status(monkeypatch):
    goal = {'threadId': 'original', 'status': 'active', 'objective': 'maintain',
            'tokenBudget': 1000, 'tokensUsed': 200}
    monkeypatch.setattr(app_server, 'read_codex_thread_goal', lambda *a, **kw: {'goal': goal})
    calls = []

    def invoke(**kwargs):
        calls.append(kwargs)
        return {'goal': {**goal, 'status': 'paused'}}

    monkeypatch.setattr(app_server, '_read_codex_app_server', invoke)
    result = app_server.pause_codex_thread_goal('original', owner_pause_authorization='owner request')
    assert result['goal'] == {**goal, 'status': 'paused'}
    assert calls[0]['method'] == 'thread/goal/set'
    assert calls[0]['params'] == {'threadId': 'original', 'status': 'paused'}


def test_pause_requires_explicit_authorization(monkeypatch):
    monkeypatch.setattr(app_server, 'read_codex_thread_goal', lambda *a, **kw: pytest.fail('unexpected read'))
    with pytest.raises(ValueError):
        app_server.pause_codex_thread_goal('original', owner_pause_authorization='')


def test_paused_goal_is_idempotent(monkeypatch):
    before = {'goal': {'threadId': 'original', 'status': 'paused', 'objective': 'maintain'}}
    monkeypatch.setattr(app_server, 'read_codex_thread_goal', lambda *a, **kw: before)
    monkeypatch.setattr(app_server, '_read_codex_app_server', lambda **kw: pytest.fail('unexpected write'))
    assert app_server.pause_codex_thread_goal('original', owner_pause_authorization='owner request') == before
