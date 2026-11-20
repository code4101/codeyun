from backend.core.project_graph import storage as storage_app
"""Public HTTP/WebSocket acceptance with real JWTs and an isolated SQLite DB."""
import base64
import copy
import io
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import msgpack
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

from backend.api.routes.project_graph.project_graph import router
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
def api(tmp_path, monkeypatch, request):
    collaboration.rooms.clear()
    # Externalized attachments never reach the real attachment directory or index.
    from backend.core.project_graph import attachments
    (tmp_path / 'attachments-store').mkdir()
    monkeypatch.setattr(attachments, 'get_attachments_dir', lambda: tmp_path / 'attachments-store')
    monkeypatch.setattr(attachments, 'index_attachment_file_resource', lambda session, path, mime_type=None: None)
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
    if getattr(request, 'param', False):
        from pathlib import Path
        from dataclasses import replace
        from backend.core.services.reload_policy import LOCAL_APIS
        from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
        from backend.core.runtime.project_graph import router as connections
        spec = replace(next(x for x in LOCAL_APIS if x.prefix == '/api/project-graph/files'), prefix='/files')
        root = Path(__file__).resolve().parents[2]
        for source in spec.sources:
            path = tmp_path / source
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((root / source).read_bytes())
        app.include_router(connections, prefix='/files')
        module = LocalApiReload(app, tmp_path, spec)
        app.add_middleware(LocalApiReloadMiddleware, modules=[module])
        app.state.graph_reload = module
    else:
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
        'content': base64.b64encode(prg()).decode(), 'expectedRevision': 1}).status_code == 409, 'a stale PRG upload is refused'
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


def test_upload_first_attachment_returns_a_content_addressed_reference(api, tmp_path, monkeypatch):
    from backend.core.project_graph import attachments
    folder = tmp_path / 'attachments'; folder.mkdir()
    monkeypatch.setattr(attachments, 'get_attachments_dir', lambda: folder)
    monkeypatch.setattr(attachments, 'index_attachment_file_resource', lambda session, path, mime_type=None: None)
    c, tokens = api
    rid, _ = prepare(c, tokens)
    data = b'\x89PNG-new-attachment'
    reply = c.post(f'/files/{rid}/attachments?name=n.png', headers=headers(tokens, 2), content=data)
    assert reply.status_code == 200, reply.text
    ref = reply.json()
    assert ref['size'] == len(data) and ref['mime'] == 'image/png' and (folder / ref['$attachment']).read_bytes() == data
    assert c.post(f'/files/{rid}/attachments?name=n.png', headers=headers(tokens, 2), content=data).json() == ref
    assert c.post(f'/files/{rid}/attachments?name=n.png', headers=headers(tokens, 3), content=data).status_code == 403
    assert c.post(f'/files/{rid}/attachments?name=n.png', headers=headers(tokens, 4), content=data).status_code == 404


def test_storage_migrate_is_idempotent_verified_and_keeps_the_original_prg(api, tmp_path, monkeypatch):
    from backend.api.routes.project_graph import project_graph_collaboration as module
    from backend.core.project_graph import attachments
    folder = tmp_path / 'attachments'; folder.mkdir()
    monkeypatch.setattr(attachments, 'get_attachments_dir', lambda: folder)
    monkeypatch.setattr(attachments, 'index_attachment_file_resource', lambda session, path, mime_type=None: None)
    c, tokens = api
    created = c.post('/files', headers=headers(tokens), json={'title': '迁移', 'content': base64.b64encode(prg()).decode()}).json()
    rid, revision = created['id'], created['revision']
    assert c.put(f'/files/{rid}/access', headers=headers(tokens), json={'userId': 2, 'role': 'editor'}).status_code == 200
    original = base64.b64decode(c.get(f'/files/{rid}', headers=headers(tokens)).json()['content'])
    assert c.post(f'/files/{rid}/storage/migrate', headers=headers(tokens, 2), json={}).status_code == 403
    assert c.post(f'/files/{rid}/storage/migrate', headers=headers(tokens), json={'expectedRevision': revision + 5}).status_code == 409

    # A failed round trip lands nothing and keeps the revision.
    real = module.attachment_bytes
    monkeypatch.setattr(storage_app, 'attachment_bytes', lambda value: b'corrupt' if '$attachment' in value else real(value))
    failed = c.post(f'/files/{rid}/storage/migrate', headers=headers(tokens), json={})
    assert failed.status_code == 422 and '往返校验失败' in failed.json()['detail']
    head = c.get(f'/files/{rid}/head', headers=headers(tokens)).json()
    assert head['collaborative'] is False and head['revision'] == revision
    monkeypatch.setattr(storage_app, 'attachment_bytes', real)

    done = c.post(f'/files/{rid}/storage/migrate', headers=headers(tokens), json={'expectedRevision': revision}).json()
    assert done['migrated'] is True and done['revision'] == revision + 1 and done['attachments'] == 1
    snapshot_objects = c.get(f'/files/{rid}/collaboration', headers=headers(tokens)).json()['objects']
    attachment = snapshot_objects['@attachment:test.png']
    assert set(attachment) == {'$attachment', 'sha256', 'size', 'mime'}
    assert (folder / attachment['$attachment']).read_bytes() == b'original-image'
    again = c.post(f'/files/{rid}/storage/migrate', headers=headers(tokens), json={}).json()
    assert again == {'migrated': False, 'alreadyMigrated': True, 'revision': revision + 1}
    exported = zipfile.ZipFile(io.BytesIO(base64.b64decode(c.get(f'/files/{rid}', headers=headers(tokens)).json()['content'])))
    assert exported.read('attachments/test.png') == b'original-image'
    assert exported.read('unknown-extra.bin') == b'future-compatible', 'the original PRG stays the export template'
    current = base64.b64decode(c.get(f'/files/{rid}', headers=headers(tokens)).json()['content'])
    assert import_prg(current) == import_prg(original), 'the exported graph equals the pre-migration graph'


def test_storage_rollback_restores_the_graph_from_objects_or_the_original_prg(api, tmp_path, monkeypatch):
    from backend.core.project_graph import attachments
    folder = tmp_path / 'attachments'; folder.mkdir()
    monkeypatch.setattr(attachments, 'get_attachments_dir', lambda: folder)
    monkeypatch.setattr(attachments, 'index_attachment_file_resource', lambda session, path, mime_type=None: None)
    c, tokens = api

    def migrated(title):
        file = c.post('/files', headers=headers(tokens), json={'title': title, 'content': base64.b64encode(prg()).decode()}).json()
        original = base64.b64decode(c.get(f'/files/{file["id"]}', headers=headers(tokens)).json()['content'])
        assert c.post(f'/files/{file["id"]}/storage/migrate', headers=headers(tokens), json={}).json()['migrated'] is True
        edit = c.post(f'/files/{file["id"]}/ops', headers=headers(tokens), json={'opId': title, 'ops': [
            {'op': 'update_node', 'id': A, 'patch': {'title': '迁移后编辑'}}]})
        assert edit.status_code == 200, edit.text
        return file['id'], original

    rid, original = migrated('按对象回滚')
    assert c.post(f'/files/{rid}/storage/rollback', headers=headers(tokens, 2), json={}).status_code in (403, 404)
    stored = c.get(f'/files/{rid}/collaboration', headers=headers(tokens)).json()['objects']
    (folder / stored['@attachment:test.png']['$attachment']).write_bytes(b'tampered')
    refused = c.post(f'/files/{rid}/storage/rollback', headers=headers(tokens), json={})
    assert refused.status_code == 422 and c.get(f'/files/{rid}/head', headers=headers(tokens)).json()['collaborative'] is True
    (folder / stored['@attachment:test.png']['$attachment']).write_bytes(b'original-image')
    before = c.get(f'/files/{rid}/head', headers=headers(tokens)).json()['revision']
    done = c.post(f'/files/{rid}/storage/rollback', headers=headers(tokens), json={'expectedRevision': before}).json()
    assert done == {'rolledBack': True, 'source': 'objects', 'revision': before + 1}
    head = c.get(f'/files/{rid}/head', headers=headers(tokens)).json()
    assert head['collaborative'] is False and head['revision'] == before + 1
    restored = base64.b64decode(c.get(f'/files/{rid}', headers=headers(tokens)).json()['content'])
    graph, expected = import_prg(restored), import_prg(original)
    assert graph[A]['text'] == '迁移后编辑', 'edits made in object storage are kept'
    assert {k: v for k, v in graph.items() if k != A} == {k: v for k, v in expected.items() if k != A}
    assert zipfile.ZipFile(io.BytesIO(restored)).read('attachments/test.png') == b'original-image'
    assert c.post(f'/files/{rid}/storage/rollback', headers=headers(tokens), json={}).json() == {
        'rolledBack': False, 'alreadyPrg': True, 'revision': before + 1}
    # The restored file is an ordinary PRG again: ordinary saves work.
    assert c.put(f'/files/{rid}/content', headers=headers(tokens), json={
        'content': base64.b64encode(restored).decode(), 'expectedRevision': before + 1}).status_code == 200

    rid, original = migrated('按原始 PRG 回滚')
    done = c.post(f'/files/{rid}/storage/rollback', headers=headers(tokens), json={'source': 'original'}).json()
    assert done['rolledBack'] is True and done['source'] == 'original'
    assert import_prg(base64.b64decode(c.get(f'/files/{rid}', headers=headers(tokens)).json()['content'])) == import_prg(original)


def test_prg_upload_to_an_object_stored_graph_is_one_broadcast_commit(api, tmp_path, monkeypatch):
    from backend.core.project_graph import attachments
    folder = tmp_path / 'attachments'; folder.mkdir()
    monkeypatch.setattr(attachments, 'get_attachments_dir', lambda: folder)
    monkeypatch.setattr(attachments, 'index_attachment_file_resource', lambda session, path, mime_type=None: None)
    c, tokens = api
    file = c.post('/files', headers=headers(tokens), json={'title': '上传', 'content': base64.b64encode(prg()).decode()}).json()
    rid = file['id']

    assert c.post(f'/files/{rid}/storage/migrate', headers=headers(tokens), json={}).json()['migrated'] is True
    current = base64.b64decode(c.get(f'/files/{rid}', headers=headers(tokens)).json()['content'])
    revision = c.get(f'/files/{rid}/head', headers=headers(tokens)).json()['revision']
    objects = import_prg(current)
    objects[A] = {**objects[A], 'text': '桌面端修改'}
    uploaded = export_prg(current, objects)
    with c.websocket_connect(f'/files/{rid}/collaboration/socket') as live:
        join(live, tokens[1])
        reply = c.put(f'/files/{rid}/content', headers=headers(tokens), json={
            'content': base64.b64encode(uploaded).decode(), 'expectedRevision': revision})
        assert reply.status_code == 200, reply.text
        assert reply.json()['objectStorage'] is True and reply.json()['replaced'] == 1
        pushed = receive(live, 'commit')
        assert [change['id'] for change in pushed['changes']] == [A], 'only the changed node is broadcast'
        assert pushed['changes'][0]['patch']['text'] == '桌面端修改', 'pushed as a field patch'
    ops = c.get(f'/files/{rid}/ops?since=0', headers=headers(tokens)).json()['operations']
    assert len(ops) == 1 and ops[0]['mutationId'].startswith('prg:')
    stale = c.put(f'/files/{rid}/content', headers=headers(tokens), json={
        'content': base64.b64encode(uploaded).decode(), 'expectedRevision': revision})
    assert stale.status_code == 409


def test_prg_changes_keep_missing_gallery_and_merge_three_way():
    from backend.api.routes.project_graph.project_graph_collaboration import prg_changes
    base = {'a': {'v': 1}, 'b': {'v': 1}, '@gallery:index': {'value': 1}}
    theirs = {'a': {'v': 1}, 'b': {'v': 2}, '@gallery:index': {'value': 1}}
    mine = {'a': {'v': 9}, 'b': {'v': 1}}
    assert prg_changes(base, mine, theirs) == {'a': {'v': 9}}, 'their b and the gallery survive'
    assert prg_changes(None, mine, theirs) == {'a': {'v': 9}, 'b': {'v': 1}}
    with pytest.raises(HTTPException):
        prg_changes(base, {'a': {'v': 1}, 'b': {'v': 3}}, theirs)


def test_new_graphs_are_written_to_object_storage_in_the_creating_transaction(api, monkeypatch):
    from backend.api.routes.project_graph import project_graph_collaboration as module
    c, tokens = api
    upload = base64.b64encode(prg()).decode()
    plain = c.post('/files', headers=headers(tokens), json={'title': '默认', 'content': upload}).json()
    assert plain['storage'] == 'prg', 'off until the editor is unified (stage 9)'
    monkeypatch.setenv('CODEYUN_PG_NEW_GRAPHS_OBJECT_STORAGE', '1')
    created = c.post('/files', headers=headers(tokens), json={'title': '对象', 'content': upload}).json()
    assert created['storage'] == 'objects' and created['revision'] == 1
    rid = created['id']
    assert c.get(f'/files/{rid}/head', headers=headers(tokens)).json()['collaborative'] is True
    stored = c.get(f'/files/{rid}/collaboration', headers=headers(tokens)).json()['objects']
    assert '$attachment' in stored['@attachment:test.png'] and stored[A]['text'] == 'A'
    exported = base64.b64decode(c.get(f'/files/{rid}', headers=headers(tokens)).json()['content'])
    assert zipfile.ZipFile(io.BytesIO(exported)).read('attachments/test.png') == b'original-image'
    assert c.get(f'/files/{rid}/ops?since=0', headers=headers(tokens)).json()['reset'] is False
    assert c.post('/files', headers=headers(tokens), json={'title': '空', 'kind': 'document'}).json()['storage'] == 'prg'

    def refuse(*_args, **_kwargs):
        raise HTTPException(422, '往返校验失败：测试')
    monkeypatch.setattr(storage_app, 'migration_objects', refuse)
    fallback = c.post('/files', headers=headers(tokens), json={'title': '回落', 'content': upload}).json()
    assert fallback['storage'] == 'prg'
    assert c.get(f'/files/{fallback["id"]}/head', headers=headers(tokens)).json()['collaborative'] is False


def test_exports_copies_and_deletion_of_an_object_stored_graph_follow_its_objects(api, monkeypatch):
    from backend.core.project_graph.codec import attachment_bytes
    c, tokens = api
    file = c.post('/files', headers=headers(tokens), json={'title': '导出', 'content': base64.b64encode(prg()).decode()}).json()
    rid = file['id']
    assert c.post(f'/files/{rid}/storage/migrate', headers=headers(tokens), json={}).json()['migrated'] is True
    assert c.post(f'/files/{rid}/ops', headers=headers(tokens), json={'opId': 'edit', 'ops': [
        {'op': 'update_node', 'id': A, 'patch': {'title': '对象为准'}}]}).status_code == 200
    objects = c.get(f'/files/{rid}/collaboration', headers=headers(tokens)).json()['objects']

    def equivalent(content: bytes):
        exported = import_prg(content)
        assert exported.keys() == objects.keys()
        for key, value in objects.items():
            if key.startswith('@attachment:'):
                assert attachment_bytes(exported[key]) == attachment_bytes(value)
            else:
                assert exported[key] == value, key

    equivalent(base64.b64decode(c.get(f'/files/{rid}', headers=headers(tokens)).json()['content']))
    portable = c.get(f'/files/{rid}/portable', headers=headers(tokens))
    assert portable.status_code == 200
    portable_objects = import_prg(portable.content)
    assert portable_objects[A]['text'] == '对象为准'
    assert attachment_bytes(portable_objects['@attachment:test.png']) == b'original-image'

    # Server copy ("另存为") and explorer copy start from the objects, not the stale template.
    saved_as = c.post('/files', headers=headers(tokens), json={'title': '另存为', 'sourceId': rid}).json()
    equivalent(base64.b64decode(c.get(f'/files/{saved_as["id"]}', headers=headers(tokens)).json()['content']))
    copied = c.post('/files/operations', headers=headers(tokens), json={'action': 'copy', 'ids': [rid]}).json()
    copy_id = copied['entries'][0]['id']
    equivalent(base64.b64decode(c.get(f'/files/{copy_id}', headers=headers(tokens)).json()['content']))
    monkeypatch.setenv('CODEYUN_PG_NEW_GRAPHS_OBJECT_STORAGE', '1')
    as_objects = c.post('/files/operations', headers=headers(tokens), json={'action': 'copy', 'ids': [rid]}).json()
    object_copy = as_objects['entries'][0]['id']
    assert c.get(f'/files/{object_copy}/head', headers=headers(tokens)).json()['collaborative'] is True
    equivalent(base64.b64decode(c.get(f'/files/{object_copy}', headers=headers(tokens)).json()['content']))

    # Deletion is soft: the objects stay with the file, nothing is exported or dropped.
    assert c.post('/files/operations', headers=headers(tokens), json={'action': 'delete', 'ids': [rid]}).status_code == 200
    assert c.get(f'/files/{rid}', headers=headers(tokens)).status_code == 404


def test_reconnect_with_since_receives_only_missed_operations(api):
    c, tokens = api
    rid, objects = prepare(c, tokens)
    url = f'/files/{rid}/collaboration/socket'
    with c.websocket_connect(url) as one:
        join(one, tokens[1])
        lease = lock(one, A, B)
        for request_id, key, text in [('a', A, 'A1'), ('b', B, 'B1')]:
            before = c.get(f'/files/{rid}/collaboration', headers=headers(tokens)).json()['objects'][key]
            one.send_json(dict(type='commit', id=request_id, mutationId='m-' + request_id, tokens=lease,
                               changes=[dict(id=key, before=before, after={**before, 'text': text})]))
            receive(one, 'commit', request_id)
    with c.websocket_connect(url) as two:
        two.send_json({'type': 'auth', 'token': tokens[2], 'since': 1})
        joined = receive(two, 'joined')
        assert joined['resumed'] is True and 'objects' not in joined
        assert [op['revision'] for op in joined['operations']] == [2] and joined['revision'] == 2
    with c.websocket_connect(url) as current:
        current.send_json({'type': 'auth', 'token': tokens[2], 'since': 2})
        assert receive(current, 'joined')['operations'] == []
    for stale in (9, -1, 'x'):
        with c.websocket_connect(url) as old:
            old.send_json({'type': 'auth', 'token': tokens[2], 'since': stale})
            assert 'objects' in receive(old, 'joined'), stale
    engine = c.app.dependency_overrides[get_session]
    with next(engine()) as db:
        db.delete(db.get(ObjectCommit, (rid, 'm-a'))); db.commit()
    with c.websocket_connect(url) as gap:
        gap.send_json({'type': 'auth', 'token': tokens[2], 'since': 0})
        joined = receive(gap, 'joined')
        assert 'objects' in joined and joined['objects'][A]['text'] == 'A1', 'a gap in the log falls back to the snapshot'


def test_object_stored_graph_opens_without_building_its_prg(api):
    c, tokens = api
    plain = c.post('/files', headers=headers(tokens), json={'title': '普通', 'content': base64.b64encode(prg()).decode()}).json()
    ordinary = c.get(f'/files/{plain["id"]}?content=false', headers=headers(tokens)).json()
    assert ordinary['content'] and 'contentOmitted' not in ordinary, 'ordinary PRG files keep their open path'
    rid, _ = prepare(c, tokens)
    light = c.get(f'/files/{rid}?content=false', headers=headers(tokens, 3)).json()
    assert light['content'] == '' and light['contentOmitted'] is True and light['collaborative'] is True
    assert light['revision'] >= 1 and light['role'] == 'viewer'
    full = c.get(f'/files/{rid}', headers=headers(tokens, 3)).json()
    assert import_prg(base64.b64decode(full['content']))[A]['text'] == 'A', 'export and download still build the PRG'


def test_document_graphs_lists_readable_graphs_that_reference_a_document(api, monkeypatch):
    from backend.api.routes.project_graph import project_graph_documents as documents
    c, tokens = api
    from types import SimpleNamespace
    from backend.api.routes.project_graph import project_graph_agent_view
    monkeypatch.setattr(documents, 'readable_document', lambda session, user, target: SimpleNamespace(format_type='plate'))
    from backend.core.project_graph import documents as document_app
    monkeypatch.setattr(document_app, 'readable_document', documents.readable_document)
    linked = c.post('/files', headers=headers(tokens), json={'title': '引用图', 'content': base64.b64encode(prg()).decode()}).json()
    c.post('/files', headers=headers(tokens), json={'title': '无关图', 'content': base64.b64encode(prg()).decode()})
    attach = c.post(f'/files/{linked["id"]}/ops', headers=headers(tokens), json={'opId': 'ref', 'ops': [
        {'op': 'attach_doc', 'nodeId': A, 'docId': '42'}]})
    assert attach.status_code == 200, attach.text
    result = c.get('/files/documents/42/graphs', headers=headers(tokens)).json()
    assert result['graphs'] == [{'id': str(linked['id']), 'title': '引用图', 'nodes': 1}]
    assert result['documentId'] == '42'
    assert c.get('/files/documents/abc/graphs', headers=headers(tokens)).status_code == 422
    assert c.get('/files/documents/42/graphs', headers=headers(tokens, 4)).json()['graphs'] == [], 'unreadable graphs are omitted'


def test_node_todo_field_round_trips_in_prg_and_object_storage(api):
    c, tokens = api
    todo = {'status': 'todo', 'device': 'mf', 'nextTime': None, 'window': {'start': '22:00', 'end': '02:00'}, 'priority': 1}
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        archive.writestr('stage.msgpack', msgpack.packb([{'_': 'TextNode', 'uuid': A, 'text': 'A', 'details': [], 'todo': todo}], use_bin_type=True))
        archive.writestr('metadata.msgpack', msgpack.packb({'version': 18}, use_bin_type=True))
    file = c.post('/files', headers=headers(tokens), json={'title': '待办', 'content': base64.b64encode(out.getvalue()).decode()}).json()
    ordinary = import_prg(base64.b64decode(c.get(f'/files/{file["id"]}', headers=headers(tokens)).json()['content']))
    assert ordinary[A]['todo'] == todo, 'ordinary PRG keeps the node field'
    assert c.post(f'/files/{file["id"]}/storage/migrate', headers=headers(tokens), json={}).json()['migrated'] is True
    objects = c.get(f'/files/{file["id"]}/collaboration', headers=headers(tokens)).json()['objects']
    assert objects[A]['todo'] == todo, 'object storage keeps it'
    exported = import_prg(base64.b64decode(c.get(f'/files/{file["id"]}', headers=headers(tokens)).json()['content']))
    assert exported[A]['todo'] == todo, 'and exports it again'
