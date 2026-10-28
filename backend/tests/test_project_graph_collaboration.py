"""Public HTTP/WebSocket acceptance with real JWTs and an isolated SQLite DB."""
import base64
import copy
import io
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import msgpack
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

from backend.api.project_graph_files import router
from backend.core.access.auth import create_user_access_token
from backend.core.collaboration import objects as collaboration
from backend.core.project_graph.codec import stage_to_objects, objects_to_stage, import_prg, export_prg
from backend.core.collaboration.objects import ObjectHead, ObjectValue, ObjectCommit
from backend.db import get_session
from backend.models import User, GraphResource, ResourceAccessGrant, ResourceIdentity, AppSetting

A = '11111111-1111-4111-8111-111111111111'
B = '22222222-2222-4222-8222-222222222222'


def prg():
    result = io.BytesIO()
    with zipfile.ZipFile(result, 'w') as archive:
        archive.writestr('stage.msgpack', msgpack.packb([
            {'_': 'TextNode', 'uuid': A, 'text': 'A', 'details': []},
            {'_': 'TextNode', 'uuid': B, 'text': 'B', 'details': []}], use_bin_type=True))
        archive.writestr('metadata.msgpack', msgpack.packb({'version': 18}, use_bin_type=True))
        archive.writestr('attachments/test.png', b'original-image')
        archive.writestr('unknown-extra.bin', b'future-compatible')
    return result.getvalue()


@pytest.fixture
def api(tmp_path):
    collaboration.rooms.clear()
    engine = create_engine(f'sqlite:///{tmp_path / "collaboration.db"}', connect_args={'check_same_thread': False})
    for model in (User, GraphResource, ResourceAccessGrant, ResourceIdentity, AppSetting,
                  ObjectHead, ObjectValue, ObjectCommit):
        model.__table__.create(engine)
    users = [User(id=i, username=f'user{i}', nickname=f'协作者{i}', hashed_password='') for i in range(1, 5)]
    with Session(engine) as db:
        db.add_all(users)
        db.commit()
        tokens = {user.id: create_user_access_token(user) for user in users}
    app = FastAPI()
    app.include_router(router, prefix='/files')
    def sessions():
        with Session(engine) as db:
            yield db
    app.dependency_overrides[get_session] = sessions
    with TestClient(app) as client:
        yield client, tokens
    engine.dispose()
    collaboration.rooms.clear()


def headers(tokens, user=1):
    return {'Authorization': f'Bearer {tokens[user]}'}


def prepare(client, tokens):
    file = client.post('/files', headers=headers(tokens), json={'title': '共同编辑', 'content': base64.b64encode(prg()).decode()}).json()
    rid = file['id']
    for user, role in [(2, 'editor'), (3, 'viewer')]:
        assert client.put(f'/files/{rid}/access', headers=headers(tokens), json={'userId': user, 'role': role}).status_code == 200
    response = client.post(f'/files/{rid}/collaboration', headers=headers(tokens), json={'expectedRevision': file['revision']})
    assert response.status_code == 200, response.text
    return rid, response.json()['objects']


def receive(socket, kind, request_id=None):
    for _ in range(100):
        message = socket.receive_json()
        if message['type'] == kind and (request_id is None or message.get('id') == request_id):
            return message
    raise AssertionError(f'Missing {kind}:{request_id}')


def join(socket, token):
    socket.send_json({'type': 'auth', 'token': token})
    return receive(socket, 'joined')


def lock(socket, *objects):
    socket.send_json({'type': 'acquire', 'id': 'lock', 'objects': list(objects)})
    return receive(socket, 'locked', 'lock')['tokens']


def test_real_auth_leases_commit_retry_reconnect_and_baseline_export(api):
    c, tokens = api
    rid, objects = prepare(c, tokens)
    url = f'/files/{rid}/collaboration/socket'
    with c.websocket_connect(url) as one, c.websocket_connect(url) as two:
        first = join(one, tokens[1]); join(two, tokens[2])
        lease = lock(one, A)
        two.send_json({'type': 'acquire', 'id': 'collision', 'objects': [A, B]})
        assert receive(two, 'error', 'collision')['code'] == 423
        # Failed batch must not take its otherwise-free object B.
        other = lock(one, B)
        before = objects[A]
        after = {**before, 'text': 'owner edit'}
        command = dict(type='commit', id='save', mutationId='stable-retry', tokens=lease,
                       changes=[dict(id=A, before=before, after=after)])
        one.send_json(command)
        assert receive(one, 'commit', 'save')['revision'] == 1
        assert receive(two, 'commit')['changes'][0]['after'] == after
        one.send_json(command)
        assert receive(one, 'commit', 'save')['revision'] == 1
        one.send_json({**command, 'mutationId': 'wrong-generation', 'tokens': {A: 'old-token'}})
        assert receive(one, 'error', 'save')['code'] == 423
        assert c.delete(f'/files/{rid}/collaboration', headers=headers(tokens)).status_code == 409
    # Disconnect frees leases; a new connection obtains a fresh generation.
    with c.websocket_connect(url) as two:
        joined = join(two, tokens[2])
        assert joined['objects'][A]['text'] == 'owner edit'
        assert lock(two, A)[A] != lease[A]
    changes = c.get(f'/files/{rid}/collaboration?after=0', headers=headers(tokens, 2)).json()
    assert len(changes['operations']) == 1
    assert c.put(f'/files/{rid}/content', headers=headers(tokens), json={
        'content': base64.b64encode(prg()).decode(), 'expectedRevision': 3}).status_code == 409
    current = c.get(f'/files/{rid}', headers=headers(tokens)).json()
    assert import_prg(base64.b64decode(current['content']))[A]['text'] == 'owner edit'
    assert c.delete(f'/files/{rid}/collaboration', headers=headers(tokens)).status_code == 200
    restored = c.get(f'/files/{rid}', headers=headers(tokens)).json()
    assert restored['collaborative'] is False
    assert import_prg(base64.b64decode(restored['content']))[A]['text'] == 'owner edit'
    assert c.put(f'/files/{rid}/content', headers=headers(tokens), json={
        'content': restored['content'], 'expectedRevision': restored['revision']}).status_code == 200


def test_viewer_and_unauthorized_cannot_mutate(api):
    c, tokens = api
    rid, _ = prepare(c, tokens)
    assert c.get(f'/files/{rid}/collaboration', headers=headers(tokens, 4)).status_code == 404
    with c.websocket_connect(f'/files/{rid}/collaboration/socket') as viewer:
        assert join(viewer, tokens[3])['role'] == 'viewer'
        viewer.send_json({'type': 'acquire', 'id': 'no-write', 'objects': [A]})
        assert receive(viewer, 'error', 'no-write')['code'] == 403
    with c.websocket_connect(f'/files/{rid}/collaboration/socket') as stranger:
        stranger.send_json({'type': 'auth', 'token': tokens[4]})
        assert receive(stranger, 'error')['code'] == 404


def test_lease_expiry_and_disjoint_concurrent_objects(api, monkeypatch):
    c, tokens = api
    rid, objects = prepare(c, tokens)
    monkeypatch.setattr(collaboration, 'LEASE_SECONDS', .1)
    url = f'/files/{rid}/collaboration/socket'
    with c.websocket_connect(url) as one, c.websocket_connect(url) as two:
        join(one, tokens[1]); join(two, tokens[2])
        expired = lock(one, A)
        time.sleep(.15)
        replacement = lock(two, A)
        one.send_json(dict(type='commit', id='expired', mutationId='expired', tokens=expired,
            changes=[dict(id=A, before=objects[A], after={**objects[A], 'text': 'lost lease'})]))
        assert receive(one, 'error', 'expired')['code'] == 423
        # Hold two independent objects and issue changes without a document lock.
        monkeypatch.setattr(collaboration, 'LEASE_SECONDS', 15)
        replacement = lock(two, A)
        other = lock(one, B)
        def submit(ws, key, lease):
            ws.send_json(dict(type='commit', id=key, mutationId=key, tokens=lease,
                changes=[dict(id=key, before=objects[key], after={**objects[key], 'text': key})]))
            return receive(ws, 'commit', key)
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(submit, one, B, other)
            f2 = pool.submit(submit, two, A, replacement)
            assert sorted([f1.result()['revision'], f2.result()['revision']]) == [1, 2]
    state = c.get(f'/files/{rid}/collaboration', headers=headers(tokens)).json()
    assert state['objects'][A]['text'] == A and state['objects'][B]['text'] == B


def test_serializer_nested_first_occurrence_and_unknown_archive_members():
    # The native serializer can define a node inside an edge before placing a
    # path reference in the stage array. Flattening must not silently drop it.
    stage = [{'_': 'LineEdge', 'uuid': B, 'associationList': [{'_': 'TextNode', 'uuid': A, 'text': 'nested'}]}, {'$': '/0/associationList/0'}]
    mapped = stage_to_objects(stage)
    assert mapped['@order']['value'] == [B, A]
    assert mapped[B]['associationList'] == [{'$graphRef': A}]
    assert stage_to_objects(objects_to_stage(mapped)) == mapped
    content = prg()
    objects = import_prg(content)
    objects[A]['text'] = 'new'
    exported = export_prg(content, objects)
    assert import_prg(exported) == objects
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        assert archive.read('unknown-extra.bin') == b'future-compatible'
        assert archive.read('attachments/test.png') == b'original-image'


def test_referenced_node_delete_requires_atomic_reference_cleanup(api):
    c, tokens = api
    rid, objects = prepare(c, tokens)
    with c.websocket_connect(f'/files/{rid}/collaboration/socket') as ws:
        join(ws, tokens[1])
        leases = lock(ws, A, B, '@order')
        linked = {**objects[B], 'parent': {'$graphRef': A}}
        ws.send_json(dict(type='commit', id='link', mutationId='link', tokens=leases,
            changes=[dict(id=B, before=objects[B], after=linked)]))
        receive(ws, 'commit', 'link')
        deletion = [dict(id=A, before=objects[A], after=None),
            dict(id='@order', before=objects['@order'], after={'value': [B]})]
        ws.send_json(dict(type='commit', id='delete', mutationId='delete', tokens=leases, changes=deletion))
        assert receive(ws, 'error', 'delete')['code'] == 409
        state = c.get(f'/files/{rid}/collaboration', headers=headers(tokens)).json()
        assert state['revision'] == 1 and A in state['objects']
        # The rejected batch changed neither persisted state nor the derived cache.
        ws.send_json(dict(type='commit', id='delete', mutationId='delete', tokens=leases,
            changes=deletion + [dict(id=B, before=linked, after=objects[B])]))
        assert receive(ws, 'commit', 'delete')['revision'] == 2
    state = c.get(f'/files/{rid}/collaboration', headers=headers(tokens)).json()
    assert A not in state['objects'] and state['objects'][B] == objects[B]


def test_ops_since_revision_increments_and_reset(api):
    c, tokens = api
    plain = c.post('/files', headers=headers(tokens), json={'title': '普通图', 'content': base64.b64encode(prg()).decode()}).json()
    assert c.get(f'/files/{plain["id"]}/ops?since=0', headers=headers(tokens)).json() == dict(
        reset=True, collaborative=False, revision=None, operations=[])
    rid, objects = prepare(c, tokens)
    empty = c.get(f'/files/{rid}/ops?since=0', headers=headers(tokens, 3)).json()
    assert empty['reset'] is False and empty['operations'] == [] and empty['revision'] == 0
    with c.websocket_connect(f'/files/{rid}/collaboration/socket') as one:
        join(one, tokens[1])
        lease = lock(one, A, B)
        after_a = {**objects[A], 'text': 'A1'}
        after_b = {**objects[B], 'text': 'B1'}
        for request_id, mutation, change in [('a', 'm1', dict(id=A, before=objects[A], after=after_a)),
                                             ('b', 'm2', dict(id=B, before=objects[B], after=after_b))]:
            one.send_json(dict(type='commit', id=request_id, mutationId=mutation, tokens=lease, changes=[change]))
            receive(one, 'commit', request_id)
    full = c.get(f'/files/{rid}/ops?since=0', headers=headers(tokens, 2)).json()
    assert full['reset'] is False and full['revision'] == 2 and full['nextRevision'] == 2 and full['hasMore'] is False
    assert [(op['revision'], op['mutationId'], op['userId']) for op in full['operations']] == [(1, 'm1', 1), (2, 'm2', 1)]
    assert full['operations'][1]['changes'][0]['after']['text'] == 'B1'
    tail = c.get(f'/files/{rid}/ops?since=1', headers=headers(tokens, 2)).json()
    assert [op['revision'] for op in tail['operations']] == [2]
    current = c.get(f'/files/{rid}/ops?since=2', headers=headers(tokens, 2)).json()
    assert current['reset'] is False and current['operations'] == []
    assert c.get(f'/files/{rid}/ops?since=9', headers=headers(tokens)).json()['reset'] is True
    # A hole in the durable log can never be bridged by an increment.
    engine = c.app.dependency_overrides[get_session]
    with next(engine()) as db:
        db.delete(db.get(ObjectCommit, (rid, 'm1'))); db.commit()
    assert c.get(f'/files/{rid}/ops?since=0', headers=headers(tokens)).json()['reset'] is True
    assert [op['revision'] for op in c.get(f'/files/{rid}/ops?since=1', headers=headers(tokens)).json()['operations']] == [2]
    assert c.get(f'/files/{rid}/ops?since=0', headers=headers(tokens, 4)).status_code == 404


def test_atomic_ops_revision_idempotent_op_id_and_stale_base(api):
    c, tokens = api
    N = '33333333-3333-4333-8333-333333333333'
    E = '44444444-4444-4444-8444-444444444444'
    plain = c.post('/files', headers=headers(tokens), json={'title': '普通图', 'content': base64.b64encode(prg()).decode()}).json()
    pid = plain['id']
    first = c.post(f'/files/{pid}/ops', headers=headers(tokens), json={'opId': 'p1', 'baseRevision': plain['revision'], 'ops': [
        {'op': 'create_node', 'id': N, 'title': '新', 'parentId': A, 'edgeId': E, 'x': 5, 'y': 6}]})
    assert first.status_code == 200, first.text
    body = first.json()
    assert body['revision'] == plain['revision'] + 1 and body['ops'][0]['op'] == 'create_node'
    assert set(body['changes']) == {N, E, '@order'}
    stale = c.post(f'/files/{pid}/ops', headers=headers(tokens), json={'opId': 'p2', 'baseRevision': plain['revision'], 'ops': [
        {'op': 'update_node', 'id': N, 'patch': {'title': '旧'}}]})
    assert stale.status_code == 409
    assert c.post(f'/files/{pid}/ops', headers=headers(tokens), json={'opId': 'p3', 'ops': [{'op': 'nope'}]}).status_code == 422
    assert c.post(f'/files/{pid}/ops', headers=headers(tokens), json={'opId': 'p4', 'ops': [{'op': 'move_node', 'id': B.replace('2', '9'), 'x': 1, 'y': 1}]}).status_code == 404
    assert import_prg(base64.b64decode(c.get(f'/files/{pid}', headers=headers(tokens)).json()['content']))[N]['text'] == '新'
    assert c.post(f'/files/{pid}/ops', headers=headers(tokens, 3), json={'opId': 'p5', 'ops': [{'op': 'delete_node', 'id': A}]}).status_code in (403, 404)

    rid, _ = prepare(c, tokens)
    before = c.get(f'/files/{rid}/head', headers=headers(tokens)).json()['revision']
    command = {'opId': 'c1', 'ops': [{'op': 'update_node', 'id': A, 'patch': {'title': 'A1'}}]}
    done = c.post(f'/files/{rid}/ops', headers=headers(tokens, 2), json=command).json()
    assert done['revision'] == before + 1 and done['changes'][A]['text'] == 'A1' and done['collaborative'] is True
    again = c.post(f'/files/{rid}/ops', headers=headers(tokens, 2), json=command).json()
    assert again['replayed'] is True and again['revision'] == done['revision'] and again['changes'][A]['text'] == 'A1'
    log = c.get(f'/files/{rid}/ops?since=0', headers=headers(tokens)).json()
    assert [op['mutationId'] for op in log['operations']] == ['c1']
    assert c.post(f'/files/{rid}/ops', headers=headers(tokens), json=command).status_code == 409
    assert c.post(f'/files/{rid}/ops', headers=headers(tokens), json={**command, 'opId': 'c2', 'baseRevision': before}).status_code == 409
