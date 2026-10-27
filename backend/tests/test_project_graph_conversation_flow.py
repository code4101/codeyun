import base64

from backend.tests.test_project_graph_agents import agent_library, create_question, archive, paragraph  # noqa: F401
from backend.tests.test_project_graph_files import library  # noqa: F401
from backend.core.project_graph import conversations as model, agent_tasks as tasks
from backend.core.project_graph.agent_content import reply_blocks
from backend.core.project_graph.codec import import_prg


def read_node(client, doc):
    return import_prg(base64.b64decode(client.get(f'/files/{doc}').json()['content']))['fixture']


def save_node(client, doc, value):
    row = client.get(f'/files/{doc}').json()
    response = client.put(f'/files/{doc}/content', json={'content': archive(value), 'expectedRevision': row['revision']})
    assert response.status_code == 200, response.text


def finish(client, doc, identity, summary):
    blocks = reply_blocks(identity, {'summary': summary, 'details': summary + '详细内容'})
    tasks.update_task(doc, identity, state='applying', replyBlocks=blocks)
    response = client.post(f'/files/{doc}/ai-agent/tasks/{identity}/finish', json={'blocks': blocks})
    assert response.status_code == 200, response.text


def test_scan_claims_conversation_then_followup_reuses_it_with_history(agent_library):
    (client, _, _), _ = agent_library
    doc, _ = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    [first] = client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created']
    pending = tasks.get_task(doc, first)
    assert pending.get('conversationId') and pending.get('roundId'), pending
    first_node = read_node(client, doc)
    assert first_node['details'][0]['type'] == model.CONVERSATION
    conversation_id = first_node['details'][0]['conversationId']
    assert client.get(f'/files/{doc}/ai-agent/tasks/{first}/context').status_code == 200
    finish(client, doc, first, '首轮回答')
    value = read_node(client, doc)
    value['details'][0]['children'][-1]['children'] = [paragraph('继续追问 @cx', 'followup')]
    value['details'].append(paragraph('2、其他问题保留', 'other'))
    save_node(client, doc, value)
    [second] = client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created']
    second_task = tasks.get_task(doc, second)
    assert second_task['conversationId'] == conversation_id and second_task['roundId'] != pending['roundId']
    context = client.get(f'/files/{doc}/ai-agent/tasks/{second}/context')
    assert context.status_code == 200, context.text
    assert '首轮回答' in str(context.json()['history'])
    assert '继续追问' not in str(context.json()['history'])
    finish(client, doc, second, '第二轮回答')
    final = read_node(client, doc)
    assert len(model.turns(final['details'][0])) == 2
    assert final['details'][1] == value['details'][1]
    assert client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created'] == []
    finish(client, doc, second, '第二轮回答')
    assert read_node(client, doc) == final


def test_followup_waits_for_previous_round_before_it_is_claimed(agent_library):
    (client, _, _), _ = agent_library
    doc, _ = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    [first] = client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created']
    value = read_node(client, doc)
    value['details'][0]['children'][-1]['children'] = [paragraph('下一轮 @cx', 'followup')]
    save_node(client, doc, value)
    assert client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created'] == []
    finish(client, doc, first, '首轮完成')
    assert len(client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created']) == 1


def answers(turn):
    return [(a['aiTaskId'], a['application'], [b['children'][0]['text'] for b in a['children']])
            for a in turn['children'] if a['type'] == model.ANSWER]


def test_same_turn_agents_answer_in_one_round_while_draft_edits_survive(agent_library):
    (client, _, _), launched = agent_library
    value = {'_': 'TextNode', 'uuid': 'fixture', 'text': 'Q', 'createdAt': 1000, 'updatedAt': 1000,
             'details': [{'type': 'p', 'id': 'q', 'children': [{'text': '1、同一', 'bold': True}, {'text': '问题'}]},
                         {'type': 'img', 'id': 'pic', 'url': 'https://example.com/a.png', 'children': [{'text': ''}]},
                         paragraph('@claude 与 @codex', 'm')]}
    doc = client.post('/files', json={'title': 'multi', 'content': archive(value)}).json()['id']
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    created = client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created']
    assert len(created) == 2
    claimed = [tasks.get_task(doc, identity) for identity in created]
    assert len({(t['conversationId'], t['roundId']) for t in claimed}) == 1
    by_app = {t['application']: t['id'] for t in claimed}
    finish(client, doc, by_app['codex'], '乙答')
    # The user types a follow-up draft (with a marker) while the other agent still works.
    current = read_node(client, doc)
    current['details'][0]['children'][-1]['children'] = [paragraph('草稿 @cx', 'draft')]
    save_node(client, doc, current)
    assert client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created'] == []
    finish(client, doc, by_app['claude'], '甲答')
    final = read_node(client, doc)
    [conversation] = final['details']
    [turn] = model.turns(conversation)
    question = model.question_of(turn)['children']
    assert question[:2] == value['details'][:2]
    assert question[2] == paragraph('claude 与 codex', 'm')
    assert answers(turn) == [(by_app['codex'], 'codex', ['乙答', '乙答详细内容']),
                             (by_app['claude'], 'claude', ['甲答', '甲答详细内容'])]
    assert conversation['children'][-1] == current['details'][0]['children'][-1]
    assert len(client.get(f'/files/{doc}/ai-agent').json()['tasks']) == 2
    # Only now is the preserved draft promoted into the next round.
    [third] = client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created']
    assert tasks.get_task(doc, third)['conversationId'] == conversation['conversationId']
    turns = model.turns(read_node(client, doc)['details'][0])
    assert len(turns) == 2 and model.question_of(turns[1])['children'][0]['id'] == 'draft'
