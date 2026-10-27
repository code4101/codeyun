"""Agent tasks whose source is an independent document (isolated task root, no CLI)."""
import copy
import json

import pytest
from sqlmodel import Session

from backend.core.project_graph.agent_content import reply_blocks
from backend.core.project_graph.agent_sources import resolve_source
from backend.core.project_graph import conversations as model
from backend.core.project_graph import document_refs as refs
from backend.models import User
from backend.tests.test_project_graph_documents import A, B, api, graph, text_node, doc_value, objects_of  # noqa: F401

QUESTION = [{'type': 'p', 'id': 'q', 'children': [{'text': '1、问题'}]},
            {'type': 'p', 'id': 'm', 'children': [{'text': '@claude 请回答'}]}]


@pytest.fixture
def agents(api, tmp_path, monkeypatch):
    from backend.core.project_graph import agent_tasks as tasks
    client, who, engine = api
    root = tmp_path / 'agents'
    root.mkdir()
    monkeypatch.setattr(tasks, 'agent_root', lambda: root)
    from backend.core.project_graph import agent_readiness
    monkeypatch.setattr(agent_readiness, 'SETTLE_SECONDS', 0)  # These tests isolate execution/merge, not quiet-period timing.
    launched = []
    monkeypatch.setattr(tasks, 'launch_task', lambda doc, task: launched.append((doc, task)) or tasks.get_task(doc, task))
    with Session(engine) as db:
        admin = db.get(User, 1)
        admin.is_superuser = True
        db.add(admin)
        db.commit()
    return client, who, engine, tasks, launched


def linked_graph(client, title='图', nodes=(A,)):
    rid = graph(client, [text_node(node, copy.deepcopy(QUESTION) if index == 0 else [])
                         for index, node in enumerate(nodes)], title)
    doc_id = client.post(f'/files/{rid}/nodes/{nodes[0]}/document', json={'action': 'promote'}).json()['documentId']
    for node in nodes[1:]:
        assert client.post(f'/files/{rid}/nodes/{node}/document', json={'action': 'link', 'documentId': doc_id}).status_code == 200
    client.put(f'/files/{rid}/ai-agent', json={'enabled': True})
    return rid, doc_id


def texts(blocks):
    return [block['children'][0]['text'] for block in blocks]


def prepared_turns(value):
    [conversation] = [b for b in value if b.get('type') == model.CONVERSATION]
    return conversation, model.turns(conversation)


def all_tasks(client, *graphs):
    return [task for rid in graphs for task in client.get(f'/files/{rid}/ai-agent').json()['tasks']]


def seed_doc_task(client, engine, tasks, rid, node_id=A):
    """A document-sourced legacy task already on disk (scanning no longer creates any)."""
    from backend.core.project_graph.conversation_content import find_mentions, prepare_conversations
    with Session(engine) as db:
        source = resolve_source(db, db.get(User, 1), node_id, objects_of(client, rid)[node_id])
    save_doc(client, source['documentId'], prepare_conversations(source['details'], source['subject']))
    with Session(engine) as db:
        user = db.get(User, 1)
        node = objects_of(client, rid)[node_id]
        source = resolve_source(db, user, node_id, node)
        mention = find_mentions({**node, 'details': source['details']})[0]
        return tasks.create_task(rid, node, mention, {}, user, 'http://127.0.0.1:1', source=source)['id']


def test_document_mentions_never_create_tasks_in_any_graph(agents):
    client, who, engine, tasks, launched = agents
    first, doc_id = linked_graph(client, '甲', (A, B))
    second = graph(client, [text_node(A, [])], '乙')
    client.post(f'/files/{second}/nodes/{A}/document', json={'action': 'link', 'documentId': doc_id})
    client.put(f'/files/{second}/ai-agent', json={'enabled': True})
    before = doc_value(client, doc_id)
    for _ in range(2):
        for rid in (first, second):
            result = client.post(f'/files/{rid}/ai-agent/scan', json={}).json()
            assert result['created'] == [] and result['disabled'] is True
    assert all_tasks(client, first, second) == [] and launched == []
    assert doc_value(client, doc_id) == before
    assert not (tasks.agent_root() / 'document-claims.json').exists()
    # Read-only source resolution still reports execution authority as context.
    client.put(f'/note-docs/{doc_id}/access', json={'grants': [{'subject_type': 'user', 'username': 'user2', 'role': 'editor'}]})
    with Session(engine) as db:
        source = resolve_source(db, db.get(User, 1), A, objects_of(client, first)[A])
        assert source['details'] == QUESTION and source['executable'] is False


def test_reference_change_or_lost_authority_blocks_context_and_finish(agents):
    client, _, engine, tasks, _ = agents
    rid, doc_id = linked_graph(client)
    task_id = seed_doc_task(client, engine, tasks, rid)
    assert client.get(f'/files/{rid}/ai-agent/tasks/{task_id}/context').status_code == 200
    prepared = doc_value(client, doc_id)
    _, [turn] = prepared_turns(prepared)
    assert model.question_of(turn)['children'] == QUESTION
    blocks = reply_blocks(task_id, {'summary': '回答'})
    tasks.update_task(rid, task_id, state='applying', replyBlocks=blocks)
    # The node now references a different document with an identical question.
    client.delete(f'/files/{rid}/nodes/{A}/document')
    replacement = client.post('/note-docs/', json={'title': '另一个', 'content': json.dumps(
        {'schema': 'codeyun.plate', 'version': 1, 'value': QUESTION})}).json()
    client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'link', 'documentId': str(replacement['numeric_id'])})
    response = client.post(f'/files/{rid}/ai-agent/tasks/{task_id}/finish', json={'blocks': blocks})
    assert response.status_code == 403
    assert tasks.get_task(rid, task_id)['state'] == 'blocked'
    # The rejected reply leaves the prepared source untouched and never writes into the fresh raw document.
    assert doc_value(client, doc_id) == prepared and doc_value(client, str(replacement['numeric_id'])) == QUESTION
    # Sharing the source document for editing also stops a queued task at context read.
    rid2, doc2 = linked_graph(client, '图2')
    task2 = seed_doc_task(client, engine, tasks, rid2)
    client.put(f'/note-docs/{doc2}/access', json={'grants': [{'subject_type': 'user', 'username': 'user3', 'role': 'editor'}]})
    assert client.get(f'/files/{rid2}/ai-agent/tasks/{task2}/context').status_code == 403


def test_own_document_reply_merges_once_with_concurrent_user_text(agents):
    client, _, engine, tasks, _ = agents
    rid, doc_id = linked_graph(client, '图', (A, B))
    task_id = seed_doc_task(client, engine, tasks, rid)
    doc = client.get(f'/note-docs/{doc_id}').json()
    # Edit the persisted prepared body; saving the stale raw QUESTION would invalidate the round.
    edited = doc_value(client, doc_id) + [{'type': 'p', 'id': 'later', 'children': [{'text': '用户后续编辑'}]}]
    client.put(f'/note-docs/{doc_id}', json={'content': json.dumps({'schema': 'codeyun.plate', 'version': 1, 'value': edited}),
                                            'base_version': doc['version'], 'expected_fields': {'content': doc['content']}})
    graph_before = client.get(f'/files/{rid}').json()
    blocks = reply_blocks(task_id, {'summary': '回答'})
    tasks.update_task(rid, task_id, state='applying', replyBlocks=blocks)
    for _ in range(2):
        assert client.post(f'/files/{rid}/ai-agent/tasks/{task_id}/finish', json={'blocks': blocks}).status_code == 200
    value = doc_value(client, doc_id)
    conversation, [turn] = prepared_turns(value)
    question, *answers = turn['children']
    assert [b['id'] for b in question['children']] == ['q', 'm']
    assert texts(question['children']) == ['1、问题', 'claude 请回答']
    assert [(a['aiTaskId'], texts(a['children'])) for a in answers] == [(task_id, ['回答'])]
    assert value[-1] == {'type': 'p', 'id': 'later', 'children': [{'text': '用户后续编辑'}]}
    assert conversation['children'][-1]['type'] == model.DRAFT
    assert len(all_tasks(client, rid)) == 1
    assert client.get(f'/files/{rid}').json()['revision'] == graph_before['revision']
    assert refs.document_ref(objects_of(client, rid)[A]) == doc_id
    # The consumed mention no longer creates tasks from either referencing node.
    assert client.post(f'/files/{rid}/ai-agent/scan', json={}).json()['created'] == []


def make_superuser(engine, user_id):
    with Session(engine) as db:
        user = db.get(User, user_id)
        user.is_superuser = True
        db.add(user)
        db.commit()


def save_doc(client, doc_id, value):
    doc = client.get(f'/note-docs/{doc_id}').json()
    response = client.put(f'/note-docs/{doc_id}', json={
        'content': json.dumps({'schema': 'codeyun.plate', 'version': 1, 'value': value}),
        'base_version': doc['version'], 'expected_fields': {'content': doc['content']}})
    assert response.status_code == 200, response.text


def finish_doc_task(client, tasks, rid, task_id, summary):
    blocks = reply_blocks(task_id, {'summary': summary})
    tasks.update_task(rid, task_id, state='applying', replyBlocks=blocks)
    response = client.post(f'/files/{rid}/ai-agent/tasks/{task_id}/finish', json={'blocks': blocks})
    assert response.status_code == 200, response.text


def test_linked_document_finish_keeps_followup_draft_without_queueing_it(agents):
    client, _, engine, tasks, launched = agents
    rid, doc_id = linked_graph(client, '图', (A, B))
    first = seed_doc_task(client, engine, tasks, rid)
    finish_doc_task(client, tasks, rid, first, '首轮回答')
    value = doc_value(client, doc_id)
    conversation, _ = prepared_turns(value)
    conversation['children'][-1]['children'] = [{'type': 'p', 'id': 'next', 'children': [{'text': '继续 @cx'}]}]
    save_doc(client, doc_id, value)
    assert client.post(f'/files/{rid}/ai-agent/scan', json={}).json()['created'] == []
    conversation, turns = prepared_turns(doc_value(client, doc_id))
    assert [texts(model.question_of(t)['children']) for t in turns] == [['1、问题', 'claude 请回答']]
    assert [[a['aiTaskId'] for a in t['children'][1:]] for t in turns] == [[first]]
    assert conversation['children'][-1]['children'][0]['children'][0]['text'] == '继续 @cx'
    assert [t['id'] for t in all_tasks(client, rid)] == [first] and launched == []
