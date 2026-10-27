import base64

from backend.tests.test_project_graph_agents import (  # noqa: F401
    agent_library, create_question, archive, paragraph, seed_promoted_legacy_task,
)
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


def test_legacy_finish_answers_its_round_and_draft_markers_never_queue(agent_library):
    """Already-created legacy work still finishes; follow-ups need explicit submission."""
    (client, _, _), launched = agent_library
    doc, value = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    first = seed_promoted_legacy_task(client, doc, value)
    pending = tasks.get_task(doc, first)
    assert pending.get('conversationId') and pending.get('roundId'), pending
    finish(client, doc, first, '首轮回答')
    value = read_node(client, doc)
    value['details'][0]['children'][-1]['children'] = [paragraph('继续追问 @cx', 'followup')]
    value['details'].append(paragraph('2、其他问题 @claude', 'other'))
    save_node(client, doc, value)
    for _ in range(2):
        result = client.post(f'/files/{doc}/ai-agent/scan', json={}).json()
        assert result['created'] == [] and result['disabled'] is True
    assert [t['id'] for t in tasks.list_tasks(doc)] == [first] and launched == []
    final = read_node(client, doc)
    assert final == value
    assert len(model.turns(final['details'][0])) == 1
    finish(client, doc, first, '首轮回答')
    assert read_node(client, doc) == final
