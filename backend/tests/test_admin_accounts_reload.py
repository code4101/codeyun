"""Account updates keep shared transactions, authorization and broadcasts intact."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine
from backend.models import User, AppSetting
from backend.core.access import account_management as accounts
from backend.core.access import feature_access_events
from backend.core.access.auth import get_current_user_from_token, verify_password
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS
from backend.db import get_session

PREFIX = '/api/admin/accounts'

@pytest.fixture
def host(tmp_path, monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine, tables=[User.__table__, AppSetting.__table__])
    actor = SimpleNamespace(is_active=True, is_superuser=True)
    broadcasts, lifecycle = [], []
    async def broadcast(revision):
        broadcasts.append(revision)
    monkeypatch.setattr(feature_access_events, 'broadcast_feature_access_revision', broadcast)
    @asynccontextmanager
    async def lifespan(app):
        lifecycle.append('start')
        yield
        lifecycle.append('stop')
    with Session(engine) as session:
        root = User(username='root', hashed_password='unused', is_superuser=True)
        session.add(root); session.commit(); session.refresh(root)
        app = FastAPI(lifespan=lifespan)
        app.dependency_overrides[get_current_user_from_token] = lambda: actor
        app.dependency_overrides[get_session] = lambda: session
        spec = next(s for s in LOCAL_APIS if s.prefix == PREFIX)
        source = tmp_path / spec.source
        source.parent.mkdir(parents=True)
        original = (Path(__file__).resolve().parents[2] / spec.source).read_text(encoding='utf-8')
        source.write_text(original, encoding='utf-8')
        module = LocalApiReload(app, tmp_path, spec)
        app.add_middleware(LocalApiReloadMiddleware, modules=[module])
        with TestClient(app) as client:
            yield SimpleNamespace(client=client, app=app, actor=actor, session=session, root=root,
                source=source, original=original, module=module, broadcasts=broadcasts, lifecycle=lifecycle)
    assert lifecycle == ['start', 'stop']
    engine.dispose()


def changed(source):
    return source.replace('rows = accounts.list_accounts(session=session)',
                          'rows = list(reversed(accounts.list_accounts(session=session)))')


def create(host, username='member'):
    r = host.client.post(PREFIX, json={'username':username, 'password':'initial', 'nickname':' Nick '})
    assert r.status_code == 200, r.text
    return r.json()['id']


def test_crud_contract_password_and_revision(host):
    uid = create(host)
    assert [u.username for u in accounts.list_accounts(host.session)] == ['root', 'member']
    assert host.client.post(PREFIX, json={'username':'member','password':'x'}).json()['detail'] == '账号已存在'
    assert host.client.post(PREFIX, json={'username':' ','password':'x'}).status_code == 400
    assert host.client.post(PREFIX, json={'username':'x','password':''}).status_code == 400
    assert host.client.post(f'{PREFIX}/{uid}/password', json={'password':''}).status_code == 400
    assert host.client.post(f'{PREFIX}/{uid}/password', json={'password':'new'}).status_code == 200
    host.session.expire_all()
    assert verify_password('new', host.session.get(User, uid).hashed_password)
    payload = {'nickname':' Updated ', 'admin_note':' note ', 'is_superuser':False}
    assert host.client.post(f'{PREFIX}/{uid}/profile', json=payload).json()['nickname'] == 'Updated'
    assert host.broadcasts == []
    payload['is_active'] = False
    assert host.client.post(f'{PREFIX}/{uid}/profile', json=payload).status_code == 200
    assert len(host.broadcasts) == 1
    r = host.client.delete(f'{PREFIX}/{uid}')
    assert r.status_code == 200 and r.json()['revision'] == host.broadcasts[-1]
    assert len(host.broadcasts) == 2 and host.broadcasts[0] != host.broadcasts[1]
    assert host.client.delete(f'{PREFIX}/{uid}').status_code == 404
    assert host.client.post(f'{PREFIX}/{uid}/password', json={'password':'x'}).status_code == 404
    assert host.client.post(f'{PREFIX}/{uid}/profile', json=payload).status_code == 404


def test_account_summary_and_explicit_password_disclosure(host):
    uid = create(host)
    entries = host.client.get(PREFIX, params={'include_password': False})
    assert entries.status_code == 200 and entries.headers['Cache-Control'] == 'no-store'
    assert entries.json()[1]['id'] == uid and all(row['password_plain'] == '' for row in entries.json())
    assert host.client.get(PREFIX).json()[1]['password_plain'] == 'initial'
    path = f'{PREFIX}/{uid}/password'
    disclosed = host.client.get(path)
    assert disclosed.json() == {'password_plain': 'initial'} and disclosed.headers['Cache-Control'] == 'no-store'
    assert host.client.get(f'{PREFIX}/0/password').status_code == 404
    host.actor.is_superuser = False
    assert host.client.get(path).status_code == 400
    host.app.dependency_overrides.pop(get_current_user_from_token)
    assert host.client.get(path).status_code == 401


def test_last_superuser_and_related_delete_error(host, monkeypatch):
    root = host.root.id
    assert host.client.delete(f'{PREFIX}/{root}').json()['detail'] == '至少保留一个超级管理员账号'
    assert host.client.post(f'{PREFIX}/{root}/profile', json={'nickname':'root','is_superuser':False}).status_code == 400
    uid = create(host)
    def failed_commit():
        raise IntegrityError('delete', {}, Exception('referenced'))
    with monkeypatch.context() as patch:
        patch.setattr(host.session, 'commit', failed_commit)
        r = host.client.delete(f'{PREFIX}/{uid}')
    assert r.status_code == 400 and r.json()['detail'] == '该账号下存在关联数据，无法直接删除'
    assert host.session.get(User, uid) is not None and host.broadcasts == []


def test_hot_update_failure_recovery_and_real_authorization(host):
    create(host)
    before = host.app.openapi()
    host.source.write_text(changed(host.original), encoding='utf-8')
    assert host.client.get(PREFIX).json()[0]['username'] == 'member'
    assert host.app.openapi() == before
    host.source.write_text('broken python !!!', encoding='utf-8')
    assert host.client.get(PREFIX).json()[0]['username'] == 'member'
    assert host.module.describe()['state'] == 'rejected'
    for active, superuser in [(True, False), (False, True)]:
        host.actor.is_active, host.actor.is_superuser = active, superuser
        assert host.client.get(PREFIX).status_code == 400
        assert host.client.post(PREFIX, json={'username':'denied','password':'x'}).status_code == 400
    host.actor.is_active = host.actor.is_superuser = True
    host.source.write_text(host.original+'\n# recovered\n', encoding='utf-8')
    assert host.client.get(PREFIX).json()[0]['username'] == 'root'
    assert host.module.describe()['state'] == 'active' and host.lifecycle == ['start']
    host.app.dependency_overrides.pop(get_current_user_from_token)
    assert host.client.get(PREFIX).status_code == 401


def test_inflight_profile_and_broadcast_execute_once(host, monkeypatch):
    uid = create(host)
    entered, release = threading.Event(), threading.Event()
    calls = []
    original = accounts.update_account_profile
    def blocked(**kwargs):
        calls.append(kwargs['user_id']); entered.set(); assert release.wait(10)
        return original(**kwargs)
    monkeypatch.setattr(accounts, 'update_account_profile', blocked)
    with ThreadPoolExecutor() as pool:
        request = pool.submit(host.client.post, f'{PREFIX}/{uid}/profile',
            json={'nickname':'member','is_superuser':False,'is_active':False})
        try:
            assert entered.wait(5)
            host.source.write_text(changed(host.original), encoding='utf-8')
            assert host.client.get(PREFIX).json()[0]['username'] == 'member'
        finally:
            release.set()
        assert request.result().status_code == 200
    assert calls == [uid] and len(host.broadcasts) == 1
    assert host.lifecycle == ['start']


def test_single_route_owner_and_stable_internal_query():
    from backend.app import app
    from backend.standard.admin.accounts.module import register
    assert len([r for r in app.routes if getattr(r,'path',None) == PREFIX]) == 2
    empty = FastAPI(); count = len(empty.routes); register(empty)
    assert len(empty.routes) == count
    source = (Path(__file__).resolve().parents[1] / 'core/fanxiu/catalog/cultivation_documents.py').read_text(encoding='utf-8')
    assert 'from backend.core.access.account_management import list_accounts' in source
    assert 'from backend.api.routes.admin.admin import' not in source
