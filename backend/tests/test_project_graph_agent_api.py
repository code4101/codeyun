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

from backend.api.note_docs import router as note_docs_router
from backend.api.project_graph_files import router as files_router
from backend.core.access.auth import get_current_active_user, get_optional_current_user_from_token
from backend.core.collaboration import objects as collaboration
from backend.core.project_graph import agent_view as view
from backend.core.project_graph.codec import import_prg
from backend.db import get_session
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
            return db.get(User, who['id'])
    app.dependency_overrides[get_session] = sessions
    app.dependency_overrides[get_current_active_user] = current
    app.dependency_overrides[get_optional_current_user_from_token] = current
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
