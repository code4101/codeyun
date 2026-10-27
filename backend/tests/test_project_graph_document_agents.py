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


def test_one_document_mention_is_one_task_across_nodes_and_graphs(agents):
    client, _, _, tasks, launched = agents
    first, doc_id = linked_graph(client, '甲', (A, B))
    second = graph(client, [text_node(A, [])], '乙')
    client.post(f'/files/{second}/nodes/{A}/document', json={'action': 'link', 'documentId': doc_id})
    client.put(f'/files/{second}/ai-agent', json={'enabled': True})
    for _ in range(2):
        client.post(f'/files/{first}/ai-agent/scan', json={})
        client.post(f'/files/{second}/ai-agent/scan', json={})
    created = all_tasks(client, first, second)
    # Rescans may re-ensure the same worker (launch is idempotent), never a second task.
    assert len(created) == 1 and {task for _, task in launched} == {created[0]["id"]}
    assert created[0]['documentId'] == doc_id and created[0]['claimSubject'] == f'document:{doc_id}'


def test_shared_editable_or_foreign_document_mentions_never_execute(agents):
    client, who, engine, tasks, launched = agents
    rid, doc_id = linked_graph(client)
    client.put(f'/note-docs/{doc_id}/access', json={'grants': [{'subject_type': 'user', 'username': 'user2', 'role': 'editor'}]})
    assert client.post(f'/files/{rid}/ai-agent/scan', json={}).json()['created'] == []
    [task] = all_tasks(client, rid)
    assert task['state'] == 'blocked' and '其他可编辑成员' in task['error'] and launched == []
    # A document owned by somebody else, readable by the graph owner, is context only.
    who['id'] = 2
    foreign = client.post('/note-docs/', json={'title': '他人', 'content': json.dumps(
        {'schema': 'codeyun.plate', 'version': 1, 'value': QUESTION})}).json()
    foreign_id = str(foreign['numeric_id'])
    client.put(f'/note-docs/{foreign_id}/access', json={'grants': [{'subject_type': 'user', 'username': 'user1', 'role': 'viewer'}]})
    who['id'] = 1
    other = graph(client, [text_node(A, [])], '外部')
    client.post(f'/files/{other}/nodes/{A}/document', json={'action': 'link', 'documentId': foreign_id})
    client.put(f'/files/{other}/ai-agent', json={'enabled': True})
    assert client.post(f'/files/{other}/ai-agent/scan', json={}).json()['created'] == []
    [blocked] = all_tasks(client, other)
    assert blocked['state'] == 'blocked' and '不属于图所有者' in blocked['error'] and launched == []
    with Session(engine) as db:
        source = resolve_source(db, db.get(User, 1), A, objects_of(client, other)[A])
        assert source['details'] == QUESTION and source['executable'] is False


def test_reference_change_or_lost_authority_blocks_context_and_finish(agents):
    client, _, _, tasks, _ = agents
    rid, doc_id = linked_graph(client)
    task_id = client.post(f'/files/{rid}/ai-agent/scan', json={}).json()['created'][0]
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
    task2 = client.post(f'/files/{rid2}/ai-agent/scan', json={}).json()['created'][0]
    client.put(f'/note-docs/{doc2}/access', json={'grants': [{'subject_type': 'user', 'username': 'user3', 'role': 'editor'}]})
    assert client.get(f'/files/{rid2}/ai-agent/tasks/{task2}/context').status_code == 403


def test_own_document_reply_merges_once_with_concurrent_user_text(agents):
    client, _, _, tasks, _ = agents
    rid, doc_id = linked_graph(client, '图', (A, B))
    [task_id] = client.post(f'/files/{rid}/ai-agent/scan', json={}).json()['created']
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


def test_foreign_observation_never_blocks_the_document_owner_in_another_graph(agents):
    client, who, engine, tasks, launched = agents
    make_superuser(engine, 2)
    # user2 owns the document and lets user1 read it.
    who['id'] = 2
    own_graph, doc_id = linked_graph(client, '所有者图')
    client.put(f'/note-docs/{doc_id}/access', json={'grants': [{'subject_type': 'user', 'username': 'user1', 'role': 'viewer'}]})
    # user1 references it first: a context-only blocked observation, no execution claim.
    who['id'] = 1
    foreign = graph(client, [text_node(A, [])], '引用者图')
    client.post(f'/files/{foreign}/nodes/{A}/document', json={'action': 'link', 'documentId': doc_id})
    client.put(f'/files/{foreign}/ai-agent', json={'enabled': True})
    assert client.post(f'/files/{foreign}/ai-agent/scan', json={}).json()['created'] == []
    [observation] = all_tasks(client, foreign)
    assert observation['state'] == 'blocked' and observation['executionClaimed'] is False
    # The owner still runs the mention in their own graph, exactly once.
    who['id'] = 2
    created = client.post(f'/files/{own_graph}/ai-agent/scan', json={}).json()['created']
    assert len(created) == 1 and {task for _, task in launched} == set(created)
    # Retrying the foreign observation cannot start a second local CLI run.
    who['id'] = 1
    assert client.post(f'/files/{foreign}/ai-agent/tasks/{observation["id"]}/retry').status_code == 403
    assert {task for _, task in launched} == set(created)


def test_retried_observation_needs_the_global_claim(agents):
    client, _, _, tasks, launched = agents
    first, doc_id = linked_graph(client, '甲')
    client.put(f'/note-docs/{doc_id}/access', json={'grants': [{'subject_type': 'user', 'username': 'user3', 'role': 'editor'}]})
    client.post(f'/files/{first}/ai-agent/scan', json={})
    [observation] = all_tasks(client, first)
    assert observation['state'] == 'blocked'
    client.put(f'/note-docs/{doc_id}/access', json={'grants': []})  # Authority restored.
    second = graph(client, [text_node(A, [])], '乙')
    client.post(f'/files/{second}/nodes/{A}/document', json={'action': 'link', 'documentId': doc_id})
    client.put(f'/files/{second}/ai-agent', json={'enabled': True})
    [running] = client.post(f'/files/{second}/ai-agent/scan', json={}).json()['created']
    assert client.post(f'/files/{first}/ai-agent/tasks/{observation["id"]}/retry').status_code == 409
    assert {task for _, task in launched} == {running}
    # Once that task is finished, the observation may take the claim and run.
    tasks.update_task(second, running, state='completed')
    assert client.post(f'/files/{first}/ai-agent/tasks/{observation["id"]}/retry').status_code == 200
    assert tasks.get_task(first, observation['id'])['executionClaimed'] is True


def test_claim_is_reserved_before_the_task_is_published(agents, monkeypatch):
    client, _, _, tasks, launched = agents
    rid, doc_id = linked_graph(client)
    original = tasks._write_task
    # Crash between reservation and publication: no task exists, the claim is reclaimable.
    monkeypatch.setattr(tasks, '_write_task', lambda *a, **k: (_ for _ in ()).throw(OSError('crash')))
    with pytest.raises(OSError):
        client.post(f'/files/{rid}/ai-agent/scan', json={})
    assert all_tasks(client, rid) == []
    registry = json.loads((tasks.agent_root() / 'document-claims.json').read_text(encoding='utf-8'))
    assert len(registry) == 1  # Reservation written first.
    monkeypatch.setattr(tasks, '_write_task', original)
    [created] = client.post(f'/files/{rid}/ai-agent/scan', json={}).json()['created']
    registry = json.loads((tasks.agent_root() / 'document-claims.json').read_text(encoding='utf-8'))
    assert [entry['taskId'] for entry in registry.values()] == [created]
    # A failed reservation never publishes an executable task.
    tasks.update_task(rid, created, state='completed')
    monkeypatch.setattr(tasks, '_reserve', lambda *a: (_ for _ in ()).throw(OSError('disk')))
    other = graph(client, [text_node(A, copy.deepcopy(QUESTION))], '丙')
    client.post(f'/files/{other}/nodes/{A}/document', json={'action': 'promote'})
    client.put(f'/files/{other}/ai-agent', json={'enabled': True})
    with pytest.raises(OSError):
        client.post(f'/files/{other}/ai-agent/scan', json={})
    assert all_tasks(client, other) == []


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


def test_linked_document_two_rounds_share_conversation_and_history(agents):
    client, _, _, tasks, _ = agents
    rid, doc_id = linked_graph(client, '图', (A, B))
    [first] = client.post(f'/files/{rid}/ai-agent/scan', json={}).json()['created']
    finish_doc_task(client, tasks, rid, first, '首轮回答')
    value = doc_value(client, doc_id)
    conversation, _ = prepared_turns(value)
    conversation['children'][-1]['children'] = [{'type': 'p', 'id': 'next', 'children': [{'text': '继续 @cx'}]}]
    save_doc(client, doc_id, value)
    [second] = client.post(f'/files/{rid}/ai-agent/scan', json={}).json()['created']
    first_task, second_task = tasks.get_task(rid, first), tasks.get_task(rid, second)
    assert second_task['conversationId'] == first_task['conversationId']
    assert second_task['roundId'] != first_task['roundId']
    context = client.get(f'/files/{rid}/ai-agent/tasks/{second}/context')
    assert context.status_code == 200, context.text
    assert '首轮回答' in str(context.json()['history']) and '继续' not in str(context.json()['history'])
    finish_doc_task(client, tasks, rid, second, '第二轮回答')
    conversation, turns = prepared_turns(doc_value(client, doc_id))
    assert [texts(model.question_of(t)['children']) for t in turns] == [['1、问题', 'claude 请回答'], ['继续 cx']]
    assert [[a['aiTaskId'] for a in t['children'][1:]] for t in turns] == [[first], [second]]
    assert [c['type'] for c in conversation['children']].count(model.DRAFT) == 1
    assert conversation['children'][-1]['type'] == model.DRAFT
    assert client.post(f'/files/{rid}/ai-agent/scan', json={}).json()['created'] == []
    assert len(all_tasks(client, rid)) == 2
