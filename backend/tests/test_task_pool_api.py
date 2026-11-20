"""/api/agent-tasks: submit, owner-scoped queue, planner settings, delegated controls."""
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session

from backend.api.routes.agents import agent_tasks
from backend.core.access.auth import get_current_active_user
from backend.core.task_pool import store
from backend.db import get_session
from backend.models import TaskPoolItem, User
from backend.tests.test_task_pool_submissions import RICH, add_doc, conversation, engine  # noqa: F401


@pytest.fixture
def api(engine):  # noqa: F811
    app = FastAPI()
    app.include_router(agent_tasks.router, prefix='/api/agent-tasks')
    who = {'id': 1}

    def session_override():
        with Session(engine) as session:
            yield session

    def user_override(session: Session = Depends(get_session)):
        # Same request Session as the endpoint, like the real auth dependency.
        who['session'] = session
        return session.get(User, who['id'])

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_current_active_user] = user_override
    add_doc(engine, [conversation(RICH)])
    return TestClient(app), who, engine


def body(**extra):
    return {'documentId': '7', 'conversationId': 'c1', 'draftId': 'd1', 'submissionKey': 'd1', 'executor': 'cc',
            'blocks': RICH, 'graphId': 3, 'nodeId': 'n', **extra}


def test_submit_list_detail_and_replay(api):
    client, who, _ = api
    response = client.post('/api/agent-tasks/submit', json=body())
    assert response.status_code == 200, response.text
    created = response.json()
    task = created['task']
    assert created['status'] == 'created' and task['state'] == 'planning' and task['executor'] == 'cc'
    assert task['input']['text'].startswith('1、先看 @cc 这里') and created['document']['version'] == 2
    replay = client.post('/api/agent-tasks/submit', json=body()).json()
    assert replay['status'] == 'duplicate' and replay['task']['id'] == task['id']
    assert client.post('/api/agent-tasks/submit', json=body(executor='codex')).status_code == 409
    listed = client.get('/api/agent-tasks/', params={'documentId': '7'}).json()
    assert [t['id'] for t in listed['tasks']] == [task['id']] and listed['canExecute'] is True
    assert listed['settings']['backend'] == 'cc' and listed['settings']['maxParallel'] == 2
    assert client.get(f"/api/agent-tasks/{task['id']}").json()['task']['input']['text'] == task['input']['text']
    who['id'] = 2  # Editor, not superuser: no execution, other owners' tasks invisible.
    assert client.get('/api/agent-tasks/', params={'documentId': '7'}).json() | {'settings': None} == {
        'tasks': [], 'settings': None, 'canExecute': False}
    assert client.get(f"/api/agent-tasks/{task['id']}").status_code == 404
    assert client.post('/api/agent-tasks/submit', json=body(submissionKey='k2')).status_code == 403


def test_submit_validation_bounds(api):
    client, _, _ = api
    assert client.post('/api/agent-tasks/submit', json=body(executor='opencode')).status_code == 422
    assert client.post('/api/agent-tasks/submit', json=body(blocks=[])).status_code == 422
    assert client.post('/api/agent-tasks/submit', json=body(submissionKey='x' * 129)).status_code == 422
    assert client.post('/api/agent-tasks/submit', json=body(blocks=RICH[:1])).status_code == 409


def test_planner_settings_persist_and_require_authority(api):
    client, who, _ = api
    assert client.get('/api/agent-tasks/planner-settings').json()['backend'] == 'cc'
    saved = client.put('/api/agent-tasks/planner-settings',
                       json={'backend': 'ollama', 'ollamaModel': ' qwen3.5:4b-instruct ', 'maxParallel': 3}).json()
    assert (saved['backend'], saved['ollamaModel'], saved['maxParallel']) == ('ollama', 'qwen3.5:4b-instruct', 3)
    assert client.get('/api/agent-tasks/planner-settings').json() == saved
    assert client.put('/api/agent-tasks/planner-settings', json={'backend': 'gpt', 'maxParallel': 2}).status_code == 422
    assert client.put('/api/agent-tasks/planner-settings', json={'backend': 'cc', 'maxParallel': 99}).status_code == 422
    who['id'] = 2
    assert client.put('/api/agent-tasks/planner-settings', json={'backend': 'cc'}).status_code == 403
    assert client.get('/api/agent-tasks/planner-models').status_code == 403


def test_planner_models_error_is_not_a_fallback(api, monkeypatch):
    from backend.core.ai import chat
    client, _, _ = api
    monkeypatch.setattr(chat, 'get_ai_provider', lambda _id: SimpleNamespace(default_model='qwen3.5:4b-instruct'))
    monkeypatch.setattr(chat, 'list_ollama_models', lambda provider: ['a', 'b'])
    assert client.get('/api/agent-tasks/planner-models').json() == {'models': ['a', 'b'], 'defaultModel': 'qwen3.5:4b-instruct'}

    def down(provider):
        raise chat.OllamaClientError('offline')
    monkeypatch.setattr(chat, 'list_ollama_models', down)
    assert client.get('/api/agent-tasks/planner-models').status_code == 503


def test_controls_delegate_to_supervisor_after_ownership_check(api, monkeypatch):
    client, who, engine = api
    task_id = client.post('/api/agent-tasks/submit', json=body()).json()['task']['id']
    calls = []
    outcome = {'raise': None}

    def control(name):
        def run(tid, owner_id, expected_version=None, *, db_engine):
            assert not who['session'].in_transaction()  # No stale read held across the control.
            calls.append((name, tid, owner_id, expected_version, db_engine is engine))
            if outcome['raise']:
                raise outcome['raise']
            with Session(db_engine) as session:
                row = session.get(TaskPoolItem, tid)
                session.expunge(row)
                return row
        return run

    fake = SimpleNamespace(cancel_task=control('cancel'), retry_task=control('retry'), replan_task=control('replan'),
                           wake=lambda: None)
    monkeypatch.setattr(agent_tasks, '_supervisor', lambda: fake)
    for action in ('cancel', 'retry', 'replan'):
        response = client.post(f'/api/agent-tasks/{task_id}/{action}', json={'expectedVersion': 1})
        assert response.status_code == 200 and response.json()['task']['id'] == task_id
    assert calls == [(a, task_id, 1, 1, True) for a in ('cancel', 'retry', 'replan')]
    for error, code in ((store.StaleTask(task_id), 409), (ValueError('不可取消'), 409), (KeyError(task_id), 404),
                        (RuntimeError('down'), 503)):
        outcome['raise'] = error
        assert client.post(f'/api/agent-tasks/{task_id}/cancel', json={}).status_code == code
    calls.clear()
    assert client.post('/api/agent-tasks/missing/cancel', json={}).status_code == 404
    who['id'] = 2
    assert client.post(f'/api/agent-tasks/{task_id}/cancel', json={}).status_code == 403
    assert calls == []
    monkeypatch.setattr(agent_tasks, '_supervisor', lambda: None)
    who['id'] = 1
    assert client.post(f'/api/agent-tasks/{task_id}/retry', json={}).status_code == 503


def test_queue_shows_active_work_before_long_history(api):
    import time
    client, _, engine = api
    old = time.time() - 10_000
    with Session(engine) as session:
        for index in range(520):
            session.add(TaskPoolItem(owner_id=1, kind='submission', state='completed', document_id='7',
                                     created_at=old + index, updated_at=old + index))
        session.add(TaskPoolItem(owner_id=1, kind='submission', state='planning', document_id='7', title='new'))
        session.add(TaskPoolItem(owner_id=2, kind='submission', state='planning', document_id='7', title='foreign'))
        session.commit()
    listed = client.get('/api/agent-tasks/').json()['tasks']
    assert listed[0]['title'] == 'new' and len(listed) == 201
    assert listed[1]['updatedAt'] == old + 519  # Most recent history first.
    with Session(engine) as session:  # Scheduling query keeps its ascending semantics.
        assert store.list_tasks(session, 1)[0].created_at == old
