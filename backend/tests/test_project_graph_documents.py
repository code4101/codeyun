"""Independent documents referenced by pgraph nodes, through public HTTP APIs."""
import base64
import copy
import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor

import msgpack
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from backend.api.routes.notes.note_docs import router as note_docs_router
from backend.api.routes.project_graph.project_graph import router as files_router
from backend.core.access.auth import get_current_active_user, get_optional_current_user_from_token
from backend.core.collaboration import objects as collaboration
from backend.core.project_graph import document_refs as refs
from backend.core.project_graph.codec import import_prg, export_prg
from backend.core.project_graph.merge import merge_prg
from backend.db import get_session
from backend.models import GraphResource, NoteNode, ResourceAccessGrant, User

A = '11111111-1111-4111-8111-111111111111'
B = '22222222-2222-4222-8222-222222222222'
RICH = [
    {'type': 'h1', 'id': 'h', 'children': [{'text': '标题', 'bold': True}]},
    {'type': 'p', 'id': 'q', 'children': [{'text': '1、问题 '}, {'text': '@claude', 'italic': True}]},
    {'type': 'p', 'aiTaskId': 'a' * 32, 'children': [{'text': '+、回答'}]},
    {'type': 'codeyun-collapse', 'title': 'AI 处理详情', 'collapsed': True, 'aiTaskId': 'a' * 32,
     'children': [{'type': 'p', 'children': [{'text': '详情'}]}]},
    {'type': 'img', 'url': 'data:image/png;base64,iVBORw0KGgo=', 'children': [{'text': ''}]},
]


def archive(nodes, extra=None):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as z:
        z.writestr('stage.msgpack', msgpack.packb(nodes, use_bin_type=True))
        z.writestr('unknown-extra.bin', b'kept')
        for name, value in (extra or {}).items():
            z.writestr(name, value)
    return output.getvalue()


def text_node(uuid, details, text='节点'):
    return {'_': 'TextNode', 'uuid': uuid, 'text': text, 'details': details, 'createdAt': 1000, 'updatedAt': 1000}


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@pytest.fixture
def api(tmp_path):
    collaboration.rooms.clear()
    engine = create_engine(f'sqlite:///{tmp_path / "docs.db"}', connect_args={'check_same_thread': False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([User(id=i, username=f'user{i}', hashed_password='', is_active=True) for i in (1, 2, 3)])
        db.commit()
    app = FastAPI()
    app.include_router(files_router, prefix='/files')
    app.include_router(note_docs_router, prefix='/note-docs')
    who = {'id': 1}

    def sessions():
        with Session(engine) as db:
            yield db

    def current():
        with Session(engine) as db:
            return db.get(User, who['id'])
    app.dependency_overrides[get_session] = sessions
    app.dependency_overrides[get_current_active_user] = current
    app.dependency_overrides[get_optional_current_user_from_token] = current
    with TestClient(app) as client:
        yield client, who, engine
    engine.dispose()
    collaboration.rooms.clear()


def graph(client, nodes, title='图'):
    response = client.post('/files', json={'title': title, 'content': b64(archive(nodes))})
    assert response.status_code == 200, response.text
    return response.json()['id']


def objects_of(client, rid):
    return import_prg(base64.b64decode(client.get(f'/files/{rid}').json()['content']))


def doc_value(client, doc_id):
    return json.loads(client.get(f'/note-docs/{doc_id}').json()['content'])['value']


def stored_images(value):
    """``value`` with each ``img`` URL masked: documents keep attachment URLs, never inline data images."""
    assert 'data:image' not in json.dumps(value)
    return [{**block, 'url': 'IMG'} if block.get('type') == 'img' else block for block in value]


def stored_images_expected():
    return [{**block, 'url': 'IMG'} if block.get('type') == 'img' else block for block in RICH]


def notes(engine):
    with Session(engine) as db:
        return db.exec(select(NoteNode)).all()


def test_independent_document_create_read_update_share(api):
    client, who, _ = api
    created = client.post('/note-docs/', json={'title': '独立文档'})
    assert created.status_code == 200, created.text
    doc = created.json()
    doc_id = str(doc['numeric_id'])
    assert doc['format_type'] == 'plate' and doc['access']['role'] == 'manager'
    body = json.dumps({'schema': 'codeyun.plate', 'version': 1, 'value': [{'type': 'p', 'children': [{'text': 'v2'}]}]})
    updated = client.put(f'/note-docs/{doc_id}', json={'content': body, 'base_version': doc['version'],
                                                       'expected_fields': {'content': doc['content']}})
    assert updated.status_code == 200 and updated.json()['version'] == doc['version'] + 1
    stale = client.put(f'/note-docs/{doc_id}', json={'content': body.replace('v2', 'v3'), 'base_version': doc['version'],
                                                     'expected_fields': {'content': doc['content']}})
    assert stale.status_code == 409
    who['id'] = 2
    assert client.get(f'/note-docs/{doc_id}').status_code == 403
    who['id'] = 1
    assert client.put(f'/note-docs/{doc_id}/access', json={'grants': [
        {'subject_type': 'user', 'username': 'user2', 'role': 'viewer'}]}).status_code == 200
    who['id'] = 2
    assert client.get(f'/note-docs/{doc_id}').json()['access']['role'] == 'viewer'
    assert client.put(f'/note-docs/{doc_id}', json={'content': body}).status_code == 403


def test_promotion_preserves_full_plate_atomically_and_is_idempotent(api):
    client, _, engine = api
    rid = graph(client, [text_node(A, copy.deepcopy(RICH), 'AI 节点')])
    revision = client.get(f'/files/{rid}').json()['revision']
    first = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'promote'}).json()
    assert first['created'] is True and first['document']['title'] == 'AI 节点'
    promoted = doc_value(client, first['documentId'])
    # AI ids and collapse metadata intact; inline data images move to attachments, stored by URL.
    assert 'data:image' not in json.dumps(promoted)
    assert json.loads(json.dumps(promoted).replace(next(b['url'] for b in promoted if b.get('type') == 'img'),
                                                  next(b['url'] for b in RICH if b.get('type') == 'img'))) == RICH
    node = objects_of(client, rid)[A]
    assert refs.document_ref(node) == first['documentId'] and node['details'] == refs.ref_details(first['documentId'])
    again = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'promote'}).json()
    assert again['documentId'] == first['documentId'] and again['created'] is False
    assert len(notes(engine)) == 1
    assert client.get(f'/files/{rid}').json()['revision'] == revision + 1
    info = client.get(f'/files/{rid}/nodes/{A}/document').json()
    assert info['state'] == 'linked' and info['document']['available'] is True


def test_concurrent_promotion_creates_exactly_one_document(api):
    client, _, engine = api
    rid = graph(client, [text_node(A, copy.deepcopy(RICH))])
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda _: client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'promote'}), range(6)))
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    assert len({r.json()['documentId'] for r in results}) == 1
    assert sum(r.json()['created'] for r in results) == 1
    assert len(notes(engine)) == 1


def test_failed_promotion_preserves_inline_body_and_leaves_no_document(api):
    client, _, engine = api
    invalid = [{'type': 'p', 'children': []}]  # Not a valid Plate element.
    rid = graph(client, [text_node(A, invalid)])
    before = client.get(f'/files/{rid}').json()
    response = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'promote'})
    assert response.status_code == 422
    after = client.get(f'/files/{rid}').json()
    assert after['revision'] == before['revision'] and after['content'] == before['content']
    assert objects_of(client, rid)[A]['details'] == invalid
    assert notes(engine) == []
    # Linking would discard an inline body; it is refused explicitly.
    doc = client.post('/note-docs/', json={'title': 'x'}).json()
    rid2 = graph(client, [text_node(A, copy.deepcopy(RICH))], '图2')
    assert client.post(f'/files/{rid2}/nodes/{A}/document', json={'action': 'link', 'documentId': str(doc['numeric_id'])}).status_code == 409
    assert client.post(f'/files/{rid2}/nodes/{A}/document', json={'action': 'create'}).status_code == 409
    assert objects_of(client, rid2)[A]['details'] == RICH


def test_lost_graph_cas_rolls_back_new_document(api, monkeypatch):
    client, _, engine = api
    rid = graph(client, [text_node(A, copy.deepcopy(RICH))])
    from backend.core.project_graph import documents as module
    original, attempts = module.graph_objects, []
    def racing_read(session, entry):
        # Another writer commits after our read; our CAS write must fail, roll
        # back the document created in that attempt, and retry on fresh state.
        result = original(session, entry)
        attempts.append(entry.revision)
        if len(attempts) == 1:
            with Session(engine) as db:
                row = db.get(GraphResource, rid)
                row.revision += 1
                db.add(row)
                db.commit()
        return result
    monkeypatch.setattr(module, 'graph_objects', racing_read)
    result = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'promote'}).json()
    assert len(attempts) == 2 and attempts[1] == attempts[0] + 1
    assert len(notes(engine)) == 1  # The losing attempt's document was rolled back.
    assert refs.document_ref(objects_of(client, rid)[A]) == result['documentId']


def test_shared_references_detach_and_graph_deletion_keep_document(api):
    client, _, engine = api
    rid = graph(client, [text_node(A, []), text_node(B, [])])
    doc_id = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'create'}).json()['documentId']
    assert client.post(f'/files/{rid}/nodes/{B}/document', json={'action': 'link', 'documentId': doc_id}).status_code == 200
    other = graph(client, [text_node(A, [])], '另一张图')
    assert client.post(f'/files/{other}/nodes/{A}/document', json={'action': 'link', 'documentId': doc_id}).status_code == 200
    assert set(refs.graph_refs(objects_of(client, rid)).values()) == {doc_id}
    detached = client.delete(f'/files/{rid}/nodes/{A}/document').json()
    assert detached['detached'] is True and objects_of(client, rid)[A]['details'] == []
    assert client.delete(f'/files/{rid}/nodes/{A}/document').json()['detached'] is False
    assert client.delete(f'/files/{rid}').status_code == 200
    assert client.get(f'/note-docs/{doc_id}').status_code == 200
    assert refs.document_ref(objects_of(client, other)[A]) == doc_id
    assert len(notes(engine)) == 1


def test_document_body_edits_do_not_touch_graph_revision(api):
    client, _, _ = api
    rid = graph(client, [text_node(A, [])])
    doc_id = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'create'}).json()['documentId']
    graph_before = client.get(f'/files/{rid}').json()
    doc = client.get(f'/note-docs/{doc_id}').json()
    body = json.dumps({'schema': 'codeyun.plate', 'version': 1, 'value': [{'type': 'p', 'children': [{'text': '正文'}]}]})
    assert client.put(f'/note-docs/{doc_id}', json={'content': body, 'base_version': doc['version'],
                                                   'expected_fields': {'content': doc['content']}}).status_code == 200
    graph_after = client.get(f'/files/{rid}').json()
    assert graph_after['revision'] == graph_before['revision'] and graph_after['content'] == graph_before['content']


def test_document_denied_despite_graph_grant_stays_hidden_via_info_link_or_export(api):
    client, who, _ = api
    rid = graph(client, [text_node(A, [{'type': 'p', 'children': [{'text': '机密正文'}]}], '机密')])
    doc_id = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'promote'}).json()['documentId']
    client.put(f'/files/{rid}/access', json={'userId': 2, 'role': 'editor'})
    # The graph lends 编辑 to its documents; the document's own deny overrides that.
    assert client.put(f'/note-docs/{doc_id}/access', json={'grants': [{'subject_type': 'user', 'username': 'user2', 'role': 'deny'}]}).status_code == 200
    who['id'] = 2
    info = client.get(f'/files/{rid}/nodes/{A}/document').json()
    assert info['document'] == {'id': doc_id, 'available': False, 'role': 'none'}
    assert '机密正文' not in client.get(f'/files/{rid}').text
    exported = client.get(f'/files/{rid}/portable')
    assert exported.status_code == 200 and exported.headers['X-CodeYun-Unavailable-Documents'] == '1'
    manifest = refs.read_portable_manifest(exported.content)
    assert manifest['documents'] == {} and manifest['unavailable'] == [doc_id]
    assert '机密正文'.encode() not in exported.content
    # A writable graph cannot be used to reference somebody else's private document.
    own = graph(client, [text_node(A, [])], 'mine')
    assert client.post(f'/files/{own}/nodes/{A}/document', json={'action': 'link', 'documentId': doc_id}).status_code == 404
    assert client.post(f'/files/{own}/nodes/{A}/document', json={'action': 'link', 'documentId': '99999999'}).status_code == 404
    # Detaching in a shared graph never deletes or alters the owner's document.
    assert client.delete(f'/files/{rid}/nodes/{A}/document').status_code == 200
    who['id'] = 1
    assert doc_value(client, doc_id)[0]['children'][0]['text'] == '机密正文'


def test_portable_export_restores_new_owned_documents_and_never_trusts_ids(api):
    client, who, engine = api
    rid = graph(client, [text_node(A, copy.deepcopy(RICH)), text_node(B, [])])
    doc_id = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'promote'}).json()['documentId']
    client.post(f'/files/{rid}/nodes/{B}/document', json={'action': 'link', 'documentId': doc_id})
    # Ordinary reads stay reference-only; only the explicit export carries bodies.
    assert refs.PORTABLE_MEMBER not in zipfile.ZipFile(io.BytesIO(base64.b64decode(client.get(f'/files/{rid}').json()['content']))).namelist()
    portable = client.get(f'/files/{rid}/portable').content
    manifest = refs.read_portable_manifest(portable)
    assert stored_images(json.loads(manifest['documents'][doc_id]['content'])['value']) == stored_images_expected()
    who['id'] = 2
    imported = client.post('/files', json={'title': '导入', 'content': b64(portable)}).json()
    objects = objects_of(client, imported['id'])
    new_id = refs.document_ref(objects[A])
    assert new_id != doc_id and refs.document_ref(objects[B]) == new_id  # Shared refs stay shared.
    assert stored_images(doc_value(client, new_id)) == stored_images_expected()
    assert client.get(f'/note-docs/{new_id}').json()['access']['role'] == 'manager'
    assert refs.PORTABLE_MEMBER not in zipfile.ZipFile(io.BytesIO(client.get(f'/files/{imported["id"]}/original').content)).namelist()
    assert 'unknown-extra.bin' in zipfile.ZipFile(io.BytesIO(base64.b64decode(client.get(f'/files/{imported["id"]}').json()['content']))).namelist()
    # A forged snapshot claiming the owner's document ID only creates a new document.
    forged = refs.replace_members(archive([text_node(A, refs.ref_details(doc_id))]), {refs.PORTABLE_MEMBER: refs.portable_manifest(
        {doc_id: {'title': '伪造', 'format_type': 'plate', 'content': json.dumps({'schema': 'codeyun.plate', 'version': 1, 'value': [{'type': 'p', 'children': [{'text': '覆盖'}]}]})}}, [])})
    forged_graph = client.post('/files', json={'title': '伪造', 'content': b64(forged)}).json()
    assert refs.document_ref(objects_of(client, forged_graph['id'])[A]) != doc_id
    assert client.get(f'/note-docs/{doc_id}').status_code == 403
    who['id'] = 1
    assert stored_images(doc_value(client, doc_id)) == stored_images_expected()
    # Portable bytes are an import format, never an ordinary save.
    revision = client.get(f'/files/{rid}').json()['revision']
    assert client.put(f'/files/{rid}/content', json={'content': b64(portable), 'expectedRevision': revision}).status_code == 422
    assert len(notes(engine)) == 3


def test_copy_keeps_references_and_collaborative_mode_uses_commit_log(api):
    client, _, engine = api
    rid = graph(client, [text_node(A, copy.deepcopy(RICH)), text_node(B, [])])
    revision = client.get(f'/files/{rid}').json()['revision']
    assert client.post(f'/files/{rid}/collaboration', json={'expectedRevision': revision}).status_code == 200
    promoted = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'promote'}).json()
    operations = client.get(f'/files/{rid}/collaboration?after=0').json()['operations']
    assert any(op['mutationId'].startswith('doc-ref-') for op in operations)
    assert refs.document_ref(objects_of(client, rid)[A]) == promoted['documentId']
    copied = client.post('/files/operations', json={'action': 'copy', 'ids': [rid]}).json()['entries'][0]
    assert refs.document_ref(objects_of(client, copied['id'])[A]) == promoted['documentId']
    assert len(notes(engine)) == 1  # Copy keeps reference semantics; no document duplication.


def test_codec_and_merge_preserve_references():
    ref = refs.ref_details('123')
    content = archive([text_node(A, ref), text_node(B, [])])
    objects = import_prg(content)
    assert refs.graph_refs(objects) == {A: '123'}
    assert import_prg(export_prg(content, objects)) == objects
    base = content
    mine = export_prg(content, {**objects, B: {**objects[B], 'text': 'mine'}})
    theirs = export_prg(content, {**objects, A: {**objects[A], 'details': refs.ref_details('456')}})
    merged = import_prg(merge_prg(base, mine, theirs))
    assert refs.document_ref(merged[A]) == '456' and merged[B]['text'] == 'mine'
    assert refs.node_state(text_node(A, [{'type': 'p', 'children': [{'text': 'x'}]}])) == 'inline'
    assert refs.document_ref(text_node(A, ref + ref)) is None  # Only an exact single block is a reference.


@pytest.fixture
def agents(api, tmp_path, monkeypatch):
    from backend.core.project_graph import agent_tasks as tasks
    client, who, engine = api
    root = tmp_path / 'agents'
    root.mkdir()
    monkeypatch.setattr(tasks, 'agent_root', lambda: root)
    from backend.core.project_graph import agent_readiness
    monkeypatch.setattr(agent_readiness, 'SETTLE_SECONDS', 0)  # These tests isolate execution/merge, not quiet-period timing.
    monkeypatch.setattr(tasks, 'launch_task', lambda doc, task: tasks.get_task(doc, task))
    with Session(engine) as db:
        admin = db.get(User, 1)
        admin.is_superuser = True
        db.add(admin)
        db.commit()
    return client, who, engine, tasks


def test_agent_reads_and_replies_inside_linked_document_without_graph_write(agents):
    from backend.core.project_graph.agent_content import reply_blocks
    from backend.core.project_graph.agent_sources import resolve_source
    from backend.core.project_graph.conversation_content import find_mentions
    client, _, engine, tasks = agents
    question = [{'type': 'p', 'id': 'q', 'children': [{'text': '1、问题'}]},
                {'type': 'p', 'id': 'm', 'children': [{'text': '@claude 请回答'}]}]
    rid = graph(client, [text_node(A, copy.deepcopy(question))])
    doc_id = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'promote'}).json()['documentId']
    client.put(f'/files/{rid}/ai-agent', json={'enabled': True})
    # A legacy task already on disk (scanning no longer creates any).
    with Session(engine) as db:
        owner, node = db.get(User, 1), objects_of(client, rid)[A]
        source = resolve_source(db, owner, A, node)
        mention = find_mentions({**node, 'details': source['details']})[0]
        task_id = tasks.create_task(rid, node, mention, {}, owner, 'http://127.0.0.1:1', source=source)['id']
    context = client.get(f'/files/{rid}/ai-agent/tasks/{task_id}/context', params={'nodeId': A}).json()
    assert context['documentId'] == doc_id and context['details'] == question
    # A concurrent user edit in the document must survive the reply merge.
    doc = client.get(f'/note-docs/{doc_id}').json()
    edited = question + [{'type': 'p', 'id': 'later', 'children': [{'text': '用户后续编辑'}]}]
    client.put(f'/note-docs/{doc_id}', json={'content': json.dumps({'schema': 'codeyun.plate', 'version': 1, 'value': edited}),
                                            'base_version': doc['version'], 'expected_fields': {'content': doc['content']}})
    graph_before = client.get(f'/files/{rid}').json()
    blocks = reply_blocks(task_id, {'summary': '回答'})
    tasks.update_task(rid, task_id, state='applying', replyBlocks=blocks)
    for _ in range(2):
        response = client.post(f'/files/{rid}/ai-agent/tasks/{task_id}/finish', json={'blocks': blocks})
        assert response.status_code == 200, response.text
    value = doc_value(client, doc_id)
    from backend.core.project_graph import conversations as model
    [conversation] = [block for block in value if block.get('type') == model.CONVERSATION]
    [turn] = model.turns(conversation)
    assert [block['id'] for block in model.question_of(turn)['children']] == ['q', 'm']
    assert [a['aiTaskId'] for a in turn['children'] if a['type'] == model.ANSWER] == [task_id]
    assert value[-1]['children'][0]['text'] == '用户后续编辑'
    graph_after = client.get(f'/files/{rid}').json()
    assert graph_after['revision'] == graph_before['revision'] and graph_after['content'] == graph_before['content']
    assert client.post(f'/files/{rid}/ai-agent/scan', json={}).json()['created'] == []


def test_agent_body_never_reads_a_document_denied_to_the_user(api):
    from backend.api.routes.project_graph.project_graph_documents import effective_body
    client, _, engine = api
    rid = graph(client, [text_node(A, [{'type': 'p', 'children': [{'text': '@claude 机密'}]}])])
    doc_id = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'promote'}).json()['documentId']
    node = objects_of(client, rid)[A]
    with Session(engine) as db:
        owner, stranger = db.get(User, 1), db.get(User, 2)
        assert effective_body(db, owner, node)['details'][0]['children'][0]['text'] == '@claude 机密'
        denied = effective_body(db, stranger, node)
        assert denied['details'] == [] and denied['documentAvailable'] is False and denied['documentId'] == doc_id


def test_document_function_grants_stack_signed_in_and_guest_subjects(api):
    client, who, _ = api
    doc_id = str(client.post('/note-docs/', json={'title': '分组权限'}).json()['numeric_id'])

    def put(grants):
        return client.put(f'/note-docs/{doc_id}/access', json={'grants': grants})
    assert put([{'subject_type': 'anonymous', 'role': 'editor'}]).status_code == 400
    assert put([{'subject_type': 'authenticated', 'role': 'manager'}]).status_code == 400
    saved = put([{'subject_type': 'authenticated', 'role': 'editor'}, {'subject_type': 'anonymous', 'role': 'viewer'},
                 {'subject_type': 'user', 'username': 'user2', 'role': 'viewer'}, {'subject_type': 'user', 'username': 'user3', 'role': 'deny'}])
    assert saved.status_code == 200, saved.text
    assert {g['subject_key']: g['role'] for g in saved.json()['grants']} == {
        'authenticated': 'editor', 'anonymous': 'viewer', 'user:2': 'viewer', 'user:3': 'deny'}
    who['id'] = 2  # In 查看 by name and 编辑 as a signed-in user: the functions stack.
    assert client.get(f'/note-docs/{doc_id}').json()['access']['role'] == 'editor'
    who['id'] = 3  # An explicit per-user deny still overrides the shared subjects.
    assert client.get(f'/note-docs/{doc_id}').status_code == 403


def test_access_writes_store_both_role_and_capabilities(api):
    """Old clients (role) and new ones (capabilities) both work; every write fills both columns."""
    client, _, engine = api
    doc_id = str(client.post('/note-docs/', json={'title': '双写'}).json()['numeric_id'])
    saved = client.put(f'/note-docs/{doc_id}/access', json={'grants': [
        {'subject_type': 'user', 'username': 'user2', 'role': 'editor'},
        {'subject_type': 'authenticated', 'capabilities': ['view']},
    ]})
    assert saved.status_code == 200, saved.text
    assert {g['subject_key']: (g['role'], g['capabilities']) for g in saved.json()['grants']} == {
        'user:2': ('editor', ['view', 'download', 'edit']), 'authenticated': ('viewer', ['view'])}
    assert client.put(f'/note-docs/{doc_id}/access', json={'grants': [
        {'subject_type': 'anonymous', 'capabilities': ['view', 'edit']}]}).status_code == 400  # 游客只能查看/下载
    rid = graph(client, [text_node(A, [])])
    assert client.put(f'/files/{rid}/access', json={'userId': 2, 'capabilities': ['view', 'edit']}).status_code == 200
    assert client.put(f'/files/{rid}/access', json={'subject': 'authenticated', 'role': 'viewer'}).status_code == 200
    with Session(engine) as db:
        rows = {(r.resource_type, r.subject_key): (r.role, r.capabilities) for r in db.exec(select(ResourceAccessGrant)).all()}
    assert rows[('project_graph', 'user:2')] == ('editor', ['view', 'edit'])
    assert rows[('project_graph', 'authenticated')] == ('viewer', ['view', 'download'])
    assert rows[('note', 'user:2')] == ('editor', ['view', 'download', 'edit'])


def test_graph_grants_lend_to_referenced_documents_and_own_grants_override(api):
    client, who, _ = api
    rid = graph(client, [text_node(A, [{'type': 'p', 'children': [{'text': '共享正文'}]}])])
    doc_id = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'promote'}).json()['documentId']
    assert client.put(f'/files/{rid}/access', json={'userId': 2, 'role': 'editor'}).status_code == 200
    assert client.put(f'/files/{rid}/access', json={'subject': 'authenticated', 'role': 'viewer'}).status_code == 200
    detail = client.get(f'/note-docs/{doc_id}/access').json()
    assert detail['grants'] == []
    assert {(g['subject_key'], g['role'], tuple(x['id'] for x in g['graphs'])) for g in detail['inherited_grants']} == {
        ('user:2', 'editor', (str(rid),)), ('authenticated', 'viewer', (str(rid),))}
    who['id'] = 2
    assert client.get(f'/note-docs/{doc_id}').json()['access']['role'] == 'editor'
    who['id'] = 3  # Every signed-in user reads through the graph's 注册用户 grant.
    assert client.get(f'/note-docs/{doc_id}').json()['access']['role'] == 'viewer'
    who['id'] = 1  # × in this document only: user 2 keeps 查看, 注册用户 is cancelled here.
    put = client.put(f'/note-docs/{doc_id}/access', json={'grants': [
        {'subject_type': 'user', 'username': 'user2', 'role': 'viewer'}, {'subject_type': 'authenticated', 'role': 'deny'}]})
    assert put.status_code == 200, put.text
    who['id'] = 2
    assert client.get(f'/note-docs/{doc_id}').json()['access']['role'] == 'viewer'
    who['id'] = 3
    assert client.get(f'/note-docs/{doc_id}').status_code == 403
    assert client.get(f'/files/{rid}').status_code == 200  # The graph itself is unaffected.


def test_graph_never_lends_a_document_of_another_owner(api):
    client, who, _ = api
    doc_id = str(client.post('/note-docs/', json={'title': '他人文档'}).json()['numeric_id'])
    assert client.put(f'/note-docs/{doc_id}/access', json={'grants': [{'subject_type': 'user', 'username': 'user2', 'role': 'editor'}]}).status_code == 200
    who['id'] = 2  # user 2 may reference the document, but sharing their graph does not share it.
    rid = graph(client, [text_node(A, [])], 'theirs')
    assert client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'link', 'documentId': doc_id}).status_code == 200
    assert client.put(f'/files/{rid}/access', json={'userId': 3, 'role': 'editor'}).status_code == 200
    who['id'] = 3
    assert client.get(f'/files/{rid}/nodes/{A}/document').json()['document']['available'] is False
    assert client.get(f'/note-docs/{doc_id}').status_code == 403
