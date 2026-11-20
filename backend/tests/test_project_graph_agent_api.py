"""Read-only agent views /files/{id}/agent/..., ordinary and collaborative storage."""
import base64
import io
import json
import zipfile

import msgpack
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from backend.api.routes.notes.note_docs import router as note_docs_router
from backend.api.routes.project_graph.project_graph import router as files_router
from backend.core.access.auth import get_current_active_user, get_optional_current_user_from_token
from backend.core.collaboration import objects as collaboration
from backend.core.project_graph import agent_view as view
from backend.core.project_graph.codec import import_prg
from backend.db import get_session
from fastapi import HTTPException
from backend.api.routes.project_graph import project_graph_agent_view as agent_api
from backend.models import User

A, B, C, D, I = (f'{n}{n}{n}{n}{n}{n}{n}{n}-0000-4000-8000-000000000000' for n in '12345')
PNG = 'iVBORw0KGgo='


def node(uuid, text, details=(), created=1000, updated=None, x=0.0):
    return {'_': 'TextNode', 'uuid': uuid, 'text': text, 'details': list(details), 'createdAt': created,
            'updatedAt': updated or created,
            'collisionBox': {'_': 'CollisionBox', 'shapes': [{'_': 'Rectangle', 'location': {'_': 'Vector', 'x': x, 'y': 1.0},
                                                              'size': {'_': 'Vector', 'x': 10, 'y': 10}}]}}


def edge(uuid, source, target, text=''):
    return {'_': 'LineEdge', 'uuid': uuid, 'text': text, 'createdAt': 1000, 'updatedAt': 1000,
            'associationList': [{'$': f'/{source}'}, {'$': f'/{target}'}]}


def p(text):
    return {'type': 'p', 'children': [{'text': text}]}


STAGE = [
    node(A, '根 #规划', [{'type': 'h2', 'children': [{'text': '目标'}]}, p('苹果计划')], created=1000, updated=5000),
    node(B, '子节点', [p('香蕉'), {'type': 'img', 'url': 'data:image/png;base64,' + PNG, 'children': [{'text': ''}]}],
         created=2000),
    node(C, '孙节点', [p('樱桃' * 200)], created=3000),
    node(D, '孤立', created=4000),
    node(I, '#agent 使用说明', [p('先读 overview')], created=500),
    edge('e1', 0, 1, '包含'),
    edge('e2', 1, 2),
]


def archive():
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as z:
        z.writestr('stage.msgpack', msgpack.packb(STAGE, use_bin_type=True))
    return output.getvalue()


@pytest.fixture
def api(tmp_path):
    collaboration.rooms.clear()
    engine = create_engine(f'sqlite:///{tmp_path / "agent.db"}', connect_args={'check_same_thread': False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([User(id=i, username=f'user{i}', hashed_password='', is_active=True) for i in (1, 2)])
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
            return db.get(User, who['id']) if who['id'] else None
    app.dependency_overrides[get_session] = sessions
    app.dependency_overrides[get_current_active_user] = current
    app.dependency_overrides[get_optional_current_user_from_token] = current
    app.dependency_overrides[agent_api.optional_jwt_user] = current
    with TestClient(app) as client:
        response = client.post('/files', json={'title': '图', 'content': base64.b64encode(archive()).decode()})
        assert response.status_code == 200, response.text
        yield client, who, response.json()['id']
    engine.dispose()


def check_views(client, rid, collaborative):
    base = f'/files/{rid}/agent'
    overview = client.get(f'{base}/overview').json()
    assert overview['collaborative'] is collaborative
    assert (overview['nodeCount'], overview['edgeCount']) == (5, 2)
    assert overview['instructionNode']['id'] == I and overview['instructions'] == '先读 overview'
    assert {item['path'].split('?')[0].rsplit('/agent', 1)[1] for item in overview['api']} >= {
        '/overview', '/nodes', '/graph', '/nodes/{node_id}'}

    listed = client.get(f'{base}/nodes?sort=created_desc&limit=2').json()
    assert listed['total'] == 5 and [i['id'] for i in listed['items']] == [D, C]
    assert [i['id'] for i in client.get(f'{base}/nodes?sort=created_asc&offset=1&limit=1').json()['items']] == [A]
    assert client.get(f'{base}/nodes?sort=updated_desc&limit=1').json()['items'][0]['id'] == A
    root = next(i for i in client.get(f'{base}/nodes').json()['items'] if i['id'] == A)
    assert root['degree'] == 1 and root['tags'] == ['规划'] and root['hasBody'] and root['bodyChars'] > 0
    isolated = next(i for i in client.get(f'{base}/nodes').json()['items'] if i['id'] == D)
    assert (isolated['hasBody'], isolated['bodyChars'], isolated['degree']) == (False, 0, 0)
    assert [i['id'] for i in client.get(f'{base}/nodes', params={'q': '香蕉'}).json()['items']] == [B]
    assert [i['id'] for i in client.get(f'{base}/nodes', params={'q': '孙'}).json()['items']] == [C]

    graph = client.get(f'{base}/graph').json()
    assert {(e['source'], e['target'], e['label']) for e in graph['edges']} == {(A, B, '包含'), (B, C, '')}
    assert next(n for n in graph['nodes'] if n['id'] == A)['x'] == 0.0
    md = client.get(f'{base}/graph?format=md').text
    assert md.index(A) < md.index(f'[包含] 子节点 `{B}`') < md.index(C)
    assert '## 孤立节点' in md and md.index('## 孤立节点') < md.index(D)

    detail = client.get(f'{base}/nodes/{B}').json()
    assert detail['text'] == '香蕉' and 'base64' not in json.dumps(detail)
    assert detail['images'] == [{'index': 0, 'url': f'/api/project-graph/files/{rid}/agent/nodes/{B}/images/0'}]
    assert detail['markdown'].startswith('香蕉') and '![image 0](' in detail['markdown']
    assert [(n['id'], n['label']) for n in detail['incoming']] == [(A, '包含')]
    assert [n['id'] for n in detail['outgoing']] == [C] and 'summary' not in detail['outgoing'][0]
    deep = client.get(f'{base}/nodes/{B}?depth=1').json()
    assert deep['outgoing'][0]['summary'].endswith('…') and len(deep['outgoing'][0]['summary']) == view.SUMMARY_CHARS + 1
    assert 'secondHop' not in deep
    assert client.get(f'{base}/nodes/{C}?depth=2').json()['secondHop'] == [
        {'id': A, 'title': '根 #规划', 'via': B, 'summary': '目标\n苹果计划'}]
    assert client.get(f'{base}/nodes/{A}').json()['markdown'] == '## 目标\n\n苹果计划'
    image = client.get(f'{base}/nodes/{B}/images/0')
    assert image.status_code == 200 and image.headers['content-type'] == 'image/png'
    assert image.content == base64.b64decode(PNG)
    assert client.get(f'{base}/nodes/{B}/images/1').status_code == 404
    assert client.get(f'{base}/nodes/missing').status_code == 404


def test_views_in_ordinary_storage(api):
    client, _, rid = api
    check_views(client, rid, False)


def test_views_in_collaborative_storage(api):
    client, _, rid = api
    revision = client.get(f'/files/{rid}').json()['revision']
    assert client.post(f'/files/{rid}/collaboration', json={'expectedRevision': revision}).status_code == 200
    check_views(client, rid, True)


def test_viewer_reads_and_strangers_get_404(api):
    client, who, rid = api
    who['id'] = 2
    assert client.get(f'/files/{rid}/agent/overview').status_code == 404
    who['id'] = 1
    assert client.put(f'/files/{rid}/access', json={'userId': 2, 'role': 'viewer'}).status_code == 200
    who['id'] = 2
    assert client.get(f'/files/{rid}/agent/nodes').json()['total'] == 5


def test_linked_document_body_respects_document_acl(api):
    client, who, rid = api
    promoted = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'promote'})
    assert promoted.status_code == 200, promoted.text
    assert client.get(f'/files/{rid}/agent/nodes/{A}').json()['text'] == '目标\n苹果计划'
    assert [i['id'] for i in client.get(f'/files/{rid}/agent/nodes', params={'q': '苹果'}).json()['items']] == [A]
    assert client.put(f'/files/{rid}/access', json={'userId': 2, 'role': 'viewer'}).status_code == 200
    doc_id = promoted.json()['documentId']  # The graph lends 查看; the document's own deny overrides it.
    assert client.put(f'/note-docs/{doc_id}/access', json={'grants': [{'subject_type': 'user', 'subject_user_id': 2, 'role': 'deny'}]}).status_code == 200
    who['id'] = 2
    assert client.get(f'/files/{rid}/agent/nodes/{A}').json()['text'] == ''


def test_reads_never_write(api):
    client, _, rid = api
    before = client.get(f'/files/{rid}/head').json()['revision']
    for path in ('overview', 'nodes', 'graph', 'graph?format=md', f'nodes/{A}?depth=2'):
        assert client.get(f'/files/{rid}/agent/{path}').status_code == 200
    assert client.get(f'/files/{rid}/head').json()['revision'] == before


def test_legacy_nodes_without_dates_get_in_memory_times():
    objects = import_prg(archive())
    del objects[D]['createdAt'], objects[D]['updatedAt']
    listed = view.node_list(objects, lambda _, n: n.get('details') or [], file_created_at=42)
    assert next(i for i in listed['items'] if i['id'] == D)['createdAt'] == 42
    assert 'createdAt' not in objects[D]


def check_writes(client, rid, collaborative):
    base = f'/files/{rid}/agent'
    revision = client.get(f'{base}/overview').json()['revision']
    stale = client.post(f'{base}/nodes', json={'title': 'x', 'expectedRevision': revision - 1})
    assert stale.status_code == 409
    added = client.post(f'{base}/nodes', json={'title': '新节点', 'body': '# 标题\n- 甲\n- 乙\n正文', 'parentId': A,
                                               'expectedRevision': revision})
    assert added.status_code == 200, added.text
    new = added.json()
    assert new['revision'] > revision and new['collaborative'] is collaborative
    # The body is the node's independent document (as after "promote"), never inline.
    reference = client.get(f'/files/{rid}/nodes/{new["id"]}/document').json()
    assert reference['state'] == 'linked' and reference['document']['id'] == new['documentId']
    assert reference['document']['title'] == '新节点' and reference['document']['formatType'] == 'plate'
    detail = client.get(f'{base}/nodes/{new["id"]}').json()
    assert detail['text'] == '标题\n甲\n乙\n正文' and detail['incoming'][0]['id'] == A
    listed = next(i for i in client.get(f'{base}/nodes', params={'q': '甲'}).json()['items'] if i['id'] == new['id'])
    assert listed['hasBody'] and listed['bodyChars'] > 0
    assert detail['createdAt'] == detail['updatedAt']
    boxes = [(n['x'], n['y']) for n in client.get(f'{base}/graph').json()['nodes'] if n['id'] != new['id']]
    assert (new['x'], new['y']) not in boxes

    edited = client.patch(f'{base}/nodes/{new["id"]}', json={'title': '改名', 'body': '新正文'})
    assert edited.status_code == 200, edited.text
    assert edited.json()['changed'] and edited.json()['documentId'] == new['documentId']
    detail2 = client.get(f'{base}/nodes/{new["id"]}').json()
    assert (detail2['title'], detail2['text']) == ('改名', '新正文')
    assert '新正文' in client.get(f'/note-docs/{new["documentId"]}').json()['content']
    assert client.get(f'/files/{rid}/nodes/{new["id"]}/document').json()['state'] == 'linked'
    body_only = client.patch(f'{base}/nodes/{new["id"]}', json={'body': '只改正文'}).json()
    assert body_only['changed'] and client.get(f'{base}/nodes/{new["id"]}').json()['text'] == '只改正文'
    titled = client.post(f'{base}/nodes', json={'title': '无正文'}).json()
    assert 'documentId' not in titled
    assert client.get(f'/files/{rid}/nodes/{titled["id"]}/document').json()['state'] == 'none'
    first = client.patch(f'{base}/nodes/{titled["id"]}', json={'body': '首次正文'}).json()
    assert first['documentId'] and client.get(f'{base}/nodes/{titled["id"]}').json()['text'] == '首次正文'
    assert client.get(f'/files/{rid}/nodes/{titled["id"]}/document').json()['state'] == 'linked'
    assert client.delete(f'{base}/nodes/{titled["id"]}').status_code == 200
    # Legacy inline bodies are replaced in place and never migrated.
    assert client.patch(f'{base}/nodes/{B}', json={'body': '内嵌新正文'}).status_code == 200
    assert client.get(f'/files/{rid}/nodes/{B}/document').json()['state'] == 'inline'
    assert client.get(f'{base}/nodes/{B}').json()['text'] == '内嵌新正文'
    assert detail2['updatedAt'] >= detail['updatedAt'] and detail2['createdAt'] == detail['createdAt']

    orphan = client.post(f'{base}/nodes', json={'title': '孤立新节点'}).json()
    edge = client.post(f'{base}/edges', json={'source': new['id'], 'target': orphan['id'], 'label': '下一步'})
    assert edge.status_code == 200, edge.text
    assert client.post(f'{base}/edges', json={'source': 'missing', 'target': A}).status_code == 404
    assert client.get(f'{base}/overview').json()['edgeCount'] == 4
    assert client.delete(f'{base}/edges/{edge.json()["id"]}').status_code == 200
    assert client.get(f'{base}/overview').json()['edgeCount'] == 3

    removed = client.delete(f'{base}/nodes/{new["id"]}')
    assert removed.status_code == 200, removed.text
    assert removed.json()['edges'] == [new['edgeId']]
    overview = client.get(f'{base}/overview').json()
    assert (overview['nodeCount'], overview['edgeCount']) == (6, 2)
    assert client.get(f'{base}/nodes/{new["id"]}').status_code == 404
    assert {'POST', 'PATCH', 'DELETE'} <= {item['method'] for item in overview['api']}


def test_writes_in_ordinary_storage(api):
    client, _, rid = api
    check_writes(client, rid, False)
    # The stored PRG still round-trips through the ordinary reader.
    assert client.get(f'/files/{rid}').status_code == 200


def test_writes_in_collaborative_storage(api):
    client, _, rid = api
    revision = client.get(f'/files/{rid}').json()['revision']
    assert client.post(f'/files/{rid}/collaboration', json={'expectedRevision': revision}).status_code == 200
    check_writes(client, rid, True)


def test_writes_need_editor_and_linked_body_goes_to_document(api):
    client, who, rid = api
    promoted = client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'promote'}).json()
    revision = client.get(f'/files/{rid}/agent/overview').json()['revision']
    stale = client.patch(f'/files/{rid}/agent/nodes/{A}', json={'body': '过期', 'expectedRevision': revision - 1})
    assert stale.status_code == 409
    assert '过期' not in client.get(f'/note-docs/{promoted["documentId"]}').json()['content']
    assert client.patch(f'/files/{rid}/agent/nodes/{A}', json={'body': '文档正文'}).status_code == 200
    assert client.get(f'/files/{rid}/agent/nodes/{A}').json()['text'] == '文档正文'
    assert client.get(f'/files/{rid}/nodes/{A}/document').json()['document']['id'] == promoted['documentId']
    assert client.patch(f'/files/{rid}/agent/nodes/{A}', json={'title': '根'}).status_code == 200
    assert client.put(f'/files/{rid}/access', json={'userId': 2, 'role': 'viewer'}).status_code == 200
    who['id'] = 2
    assert client.post(f'/files/{rid}/agent/nodes', json={'title': 'x'}).status_code in (403, 404)


def test_plain_text_separates_nested_blocks():
    value = [{'type': 'codeyun-conversation', 'children': [
        {'type': 'codeyun-conversation-question', 'children': [p('问题')]},
        {'type': 'codeyun-conversation-answer', 'application': 'claude', 'children': [p('回答')]}]}]
    assert view.block_text(value) == '历史提问：\n问题\n历史回复 · claude：\n回答'


def test_cli_writes_through_server_commit(api, tmp_path, monkeypatch):
    import backend.db
    from backend.core.project_graph import agent_cli
    client, _, rid = api
    engine = create_engine(f'sqlite:///{tmp_path / "agent.db"}', connect_args={'check_same_thread': False})
    monkeypatch.setattr(backend.db, 'engine', engine)
    revision = client.get(f'/files/{rid}/head').json()['revision']
    result = agent_cli.write_graph(rid, lambda m, s, u: m.agent_add_node(rid, m.AddNode(title='CLI', parentId=B), s, u))
    assert result['revision'] == revision + 1
    assert client.get(f'/files/{rid}/agent/nodes/{result["id"]}').json()['incoming'][0]['id'] == B
    engine.dispose()


def test_device_token_acts_as_owner_and_jwt_is_unchanged(api, monkeypatch):
    client, who, rid = api

    def validate(token):
        if token != 'device-secret':
            raise HTTPException(401, 'Invalid authentication token')
    monkeypatch.setattr(agent_api, 'validate_api_token_value', validate)
    base = f'/files/{rid}/agent'
    who['id'] = None  # No user JWT on these requests.
    for headers in ({'X-Device-Token': 'device-secret'}, {'Authorization': 'Bearer device-secret'}):
        assert client.get(f'{base}/overview', headers=headers).status_code == 200
    added = client.post(f'{base}/nodes', json={'title': '设备写入'}, headers={'X-Device-Token': 'device-secret'})
    assert added.status_code == 200, added.text
    assert client.delete(f'{base}/nodes/{added.json()["id"]}', headers={'X-Device-Token': 'device-secret'}).status_code == 200
    assert client.get(f'{base}/overview', headers={'X-Device-Token': 'wrong'}).status_code == 401
    assert client.get(f'{base}/overview').status_code == 401
    # JWT path unchanged: strangers 404, the owner reads.
    who['id'] = 2
    assert client.get(f'{base}/overview').status_code == 404
    who['id'] = 1
    assert client.get(f'{base}/overview').status_code == 200


def test_ops_on_an_empty_new_graph_creates_nodes(api):
    client, _, _ = api
    rid = client.post('/files', json={'title': '空图'}).json()['id']
    reply = client.post(f'/files/{rid}/ops', json={'opId': 'seed', 'ops': [
        {'op': 'create_node', 'id': 'acc-a', 'title': 'A', 'x': 0, 'y': 0},
        {'op': 'create_node', 'id': 'acc-b', 'title': 'B', 'x': 300, 'y': 0}]})
    assert reply.status_code == 200, reply.text
    titles = {item['title'] for item in client.get(f'/files/{rid}/agent/nodes').json()['items']}
    assert titles == {'A', 'B'}


def test_ops_export_from_an_empty_graph_is_a_complete_current_prg():
    import io, zipfile, msgpack
    from backend.core.project_graph import agent_view as view
    from backend.core.project_graph.codec import PRG_VERSION, export_prg, import_prg
    objects = {'n': view.new_node('n', 'A', [], 0, 0, 1), '@order': {'value': ['n']}}
    data = export_prg(b'', objects)
    archive = zipfile.ZipFile(io.BytesIO(data))
    assert {'stage.msgpack', 'tags.msgpack', 'reference.msgpack', 'metadata.msgpack'} <= set(archive.namelist())
    # No metadata reads as 2.0.0 and the editor blocks on an upgrade dialog.
    assert msgpack.unpackb(archive.read('metadata.msgpack'), raw=False)['version'] == PRG_VERSION
    assert import_prg(data)['n']['text'] == 'A'


def test_prg_version_matches_the_upstream_checkout():
    import os, re
    from pathlib import Path
    from backend.core.project_graph.codec import PRG_VERSION
    source = Path(os.environ.get('TEMP', '/tmp')) / 'codeyun' / 'project-graph-touch-upstream' / 'app' / 'src' / 'core' / 'ProjectFile.ts'
    if not source.exists():
        pytest.skip('upstream ProjectGraph checkout not available')
    match = re.search(r'LATEST_PROJECT_VERSION\s*=\s*"([^"]+)"', source.read_text(encoding='utf-8'))
    assert match and match.group(1) == PRG_VERSION, 'update codec.PRG_VERSION with the upstream PRG version'
