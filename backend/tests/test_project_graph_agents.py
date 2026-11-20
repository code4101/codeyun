import base64
import copy
import io
import zipfile

import msgpack
import pytest

from backend.tests.test_project_graph_files import library
from backend.core.project_graph import agent_tasks as tasks
from backend.core.project_graph.agent_content import (
    find_mentions, claim_key, apply_reply, reply_blocks, connected_context, parse_reply,
)
from backend.core.project_graph import conversations as model
from backend.core.project_graph.codec import import_prg
ORIGINAL_LAUNCH = tasks.launch_task


def paragraph(text, identity=''):
    return {'type': 'p', 'id': identity, 'children': [{'text': text}]}


def node(details):
    return {'_': 'TextNode', 'uuid': 'fixture', 'text': 'Question', 'details': details,
            'createdAt': 1000, 'updatedAt': 1000}


def conversations_of(value):
    return [b for b in value['details'] if b.get('type') == model.CONVERSATION]


def only_turn(value):
    [conversation] = conversations_of(value)
    [turn] = model.turns(conversation)
    return turn


def answers_of(turn):
    return [child for child in turn['children'] if child['type'] == model.ANSWER]


def texts(blocks):
    return [b['children'][0]['text'] for b in blocks]


def archive(value):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as z:
        z.writestr('stage.msgpack', msgpack.packb([value], use_bin_type=True))
    return base64.b64encode(output.getvalue()).decode()


def task_for(value, mention=None):
    mention = mention or find_mentions(value)[0]
    return {**mention, 'id': 'a' * 32, 'nodeId': value['uuid'], 'claimKey': claim_key(value['uuid'], mention)}


@pytest.mark.parametrize('marker,application', [('@cc', 'claude'), ('@cx', 'codex'),
                                              ('@CC', 'claude'), ('@CX', 'codex'),
                                              ('@claude', 'claude'), ('@codex', 'codex'),
                                              ('@opencode', 'opencode')])
@pytest.mark.parametrize('prefix', ['1、', '+、', '-、', ''])
def test_question_forms_and_only_consumed_at_is_removed(prefix, marker, application):
    value = node([paragraph(prefix + 'question', 'q'), paragraph(marker + ' 请回答', 'mark')])
    task = task_for(value)
    assert task['application'] == application
    assert task['marker'] == marker
    blocks = reply_blocks(task['id'], {'summary': 'answer', 'details': 'details'})
    result = apply_reply(value, task, blocks)
    assert value['details'][1]['children'][0]['text'] == marker + ' 请回答'
    [conversation] = result['details']
    turn = only_turn(result)
    question = model.question_of(turn)
    assert question['children'][0] == value['details'][0]
    assert [b['id'] for b in question['children']] == ['q', 'mark']
    assert question['children'][1]['children'][0]['text'] == marker[1:] + ' 请回答'
    [answer] = answers_of(turn)
    assert (answer['aiTaskId'], answer['application']) == (task['id'], application)
    assert texts(answer['children']) == ['answer', 'details']
    assert conversation['children'][-1]['type'] == model.DRAFT
    assert apply_reply(result, task, blocks) == result
    assert find_mentions(result) == []


def test_mentions_across_format_runs_ignore_code_links_email_and_previous_reports():
    value = node([{'type': 'p', 'id': 'split', 'children': [{'text': '@cl', 'bold': True}, {'text': 'aude answer'}]},
                  paragraph('contact someone@codex.com'),
                  {'type': 'code_block', 'children': [{'text': '@codex'}]},
                  {'type': 'p', 'children': [{'type': 'a', 'url': '/@codex', 'children': [{'text': '@codex'}]}]},
                  {'type': 'p', 'aiTaskId': 'old', 'children': [{'text': '@opencode'}]},
                  {'type': 'p', 'children': [{'text': '@codex', 'code': True}]}])
    found = find_mentions(value)
    assert [m['application'] for m in found] == ['claude']
    result = apply_reply(value, task_for(value), reply_blocks('a' * 32, {'summary': 'ok'}))
    turn = only_turn(result)
    question = model.question_of(turn)['children']
    assert question[0]['children'] == [{'text': 'cl', 'bold': True}, {'text': 'aude answer'}]
    assert result['details'][1:] == value['details'][1:]
    assert texts(answers_of(turn)[0]['children']) == ['ok']


def test_conflicting_question_is_not_overwritten_unrelated_edits_survive():
    original = node([paragraph('1、question', 'q'), paragraph('@codex answer', 'm')])
    task = task_for(original)
    changed = copy.deepcopy(original)
    changed['details'].append(paragraph('later unrelated note', 'new'))
    result = apply_reply(changed, task, reply_blocks(task['id'], {'summary': 'ok'}))
    assert result['details'][-1] == changed['details'][-1]
    changed['details'][0]['children'][0]['text'] = 'changed question'
    with pytest.raises(ValueError, match='提问'):
        apply_reply(changed, task, [])


def test_context_is_undirected_connected_component_without_any_details():
    objects = {key: {'_': 'TextNode', 'uuid': key, 'text': key, 'details': [paragraph('secret ' + key)]}
               for key in ['a', 'b', 'c', 'isolated']}
    objects['edge'] = {'_': 'LineEdge', 'text': 'relation', 'associationList': [{'$graphRef': 'b'}, {'$graphRef': 'a'}]}
    objects['edge2'] = {'_': 'LineEdge', 'associationList': [{'$graphRef': 'b'}, {'$graphRef': 'c'}]}
    result = connected_context(objects, 'a')
    assert {n['id'] for n in result['nodes']} == {'a', 'b', 'c'}
    assert 'secret' not in str(result)
    assert result['edges'][0]['source'] == 'b'


@pytest.mark.parametrize('now,period,expected', [(30, 1, 60), (60, 1, 120), (121, 5, 300), (3599, 60, 3600)])
def test_cron_boundaries(now, period, expected):
    assert tasks.next_boundary(now, period) == expected


def test_recovery_three_same_session_retries_then_bounded_fresh_handoff():
    task = {'sessionId': 'session-original', 'retryCount': 0, 'generation': 0}
    for attempt in range(3):
        task['retryCount'] = attempt
        assert tasks.recovery_action(task, 'api_error') == 'resume'
    task['retryCount'] = 3
    assert tasks.recovery_action(task, 'api_error') == 'replace'
    task['generation'] = 1
    assert tasks.recovery_action(task, 'api_error') == 'block'
    assert tasks.recovery_action(task, 'permission_denied') == 'block'


@pytest.fixture
def agent_library(library, tmp_path, monkeypatch):
    root = tmp_path / 'agents'
    root.mkdir()
    monkeypatch.setattr(tasks, 'agent_root', lambda: root)
    from backend.core.project_graph import agent_readiness
    monkeypatch.setattr(agent_readiness, 'SETTLE_SECONDS', 0)  # These tests isolate execution/merge, not quiet-period timing.
    launched = []
    monkeypatch.setattr(tasks, 'launch_task', lambda doc, task: launched.append((doc, task)) or tasks.get_task(doc, task))
    from backend.core.access.auth import get_current_active_user
    from backend.models import User
    client, owner, _ = library
    client.app.dependency_overrides[get_current_active_user] = lambda: User(id=owner['id'], username='test', hashed_password='', is_superuser=True)
    return library, launched


def create_question(client):
    value = node([paragraph('1、say hello', 'q'), paragraph('@claude answer', 'm')])
    row = client.post('/files', json={'title': 'agent test', 'content': archive(value)}).json()
    return row['id'], value


def seed_legacy_task(doc, value, owner_id=1):
    """A legacy GAI task already on disk; scanning no longer creates any."""
    from backend.models import User
    mention = find_mentions(value)[0]
    task = tasks.create_task(doc, value, mention, {}, User(id=owner_id, username='test', hashed_password=''),
                             'http://127.0.0.1:1', source={'subject': value['uuid']})
    return task['id']


def seed_promoted_legacy_task(client, doc, value, owner_id=1):
    """A legacy task created (before retirement) after promoting its question into a conversation."""
    from backend.core.project_graph.conversation_content import prepare_conversations
    promoted = {**value, 'details': prepare_conversations(value['details'], value['uuid'])}
    revision = client.get(f'/files/{doc}').json()['revision']
    assert client.put(f'/files/{doc}/content', json={'content': archive(promoted), 'expectedRevision': revision}).status_code == 200
    return seed_legacy_task(doc, promoted, owner_id)


def test_scan_is_disabled_and_never_creates_tasks_from_text(agent_library):
    (client, owner, _), launched = agent_library
    doc, _ = create_question(client)
    assert client.get(f'/files/{doc}/ai-agent').json()['enabled'] is False
    assert client.put(f'/files/{doc}/ai-agent', json={'enabled': True}).status_code == 200
    for _ in range(3):
        result = client.post(f'/files/{doc}/ai-agent/scan', json={}).json()
        assert result['created'] == [] and result['disabled'] is True
    assert launched == [] and client.get(f'/files/{doc}/ai-agent').json()['tasks'] == []
    owner['id'] = 2  # A superuser sees every graph, but only the owner runs its agents.
    assert client.post(f'/files/{doc}/ai-agent/scan', json={}).status_code == 403


def test_finished_report_merges_once_and_preserves_other_edits(agent_library):
    (client, _, _), _ = agent_library
    doc, value = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    task_id = seed_promoted_legacy_task(client, doc, value)
    body = client.get(f'/files/{doc}').json()
    # The legacy task's conversation is persisted; the user edits that body, not the stale raw value.
    value = import_prg(base64.b64decode(body['content']))['fixture']
    assert texts(model.question_of(only_turn(value))['children']) == ['1、say hello', '@claude answer']
    value['details'].append(paragraph('new user text', 'later'))
    assert client.put(f'/files/{doc}/content', json={'content': archive(value), 'expectedRevision': body['revision']}).status_code == 200
    blocks = reply_blocks(task_id, {'summary': 'hello', 'details': 'folded report'})
    # Completion cannot be manufactured by just posting a reply while running.
    assert client.post(f'/files/{doc}/ai-agent/tasks/{task_id}/finish', json={'blocks': blocks}).status_code == 409
    tasks.update_task(doc, task_id, state='applying', replyBlocks=blocks)
    for _ in range(2):
        assert client.post(f'/files/{doc}/ai-agent/tasks/{task_id}/finish', json={'blocks': blocks}).status_code == 200
    result = import_prg(base64.b64decode(client.get(f'/files/{doc}').json()['content']))['fixture']
    turn = only_turn(result)
    assert texts(model.question_of(turn)['children']) == ['1、say hello', 'claude answer']
    assert result['details'][-1]['children'][0]['text'] == 'new user text'
    [answer] = answers_of(turn)
    assert answer['aiTaskId'] == task_id and texts(answer['children']) == ['hello', 'folded report']
    assert len(client.get(f'/files/{doc}/ai-agent').json()['tasks']) == 1
    assert client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created'] == []


def test_collaborative_reply_uses_normal_commit_log(agent_library):
    (client, _, _), _ = agent_library
    doc, value = create_question(client)
    revision = client.get(f'/files/{doc}').json()['revision']
    assert client.post(f'/files/{doc}/collaboration', json={'expectedRevision': revision}).status_code == 200
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    task_id = seed_legacy_task(doc, value)
    blocks = reply_blocks(task_id, {'summary': 'hello'})
    tasks.update_task(doc, task_id, state='applying', replyBlocks=blocks)
    response = client.post(f'/files/{doc}/ai-agent/tasks/{task_id}/finish', json={'blocks': blocks})
    assert response.status_code == 200, response.text
    operations = client.get(f'/files/{doc}/collaboration?after=0').json()['operations']
    assert any(operation['mutationId'] == 'ai-' + task_id for operation in operations)


def test_incomplete_and_invalid_receipts_cannot_be_completed():
    assert parse_reply('{"outcome":"blocked","summary":"permission needed"}')['outcome'] == 'blocked'
    assert parse_reply('Checked the context.\n{"outcome":"completed","summary":"hello"}')['summary'] == 'hello'
    with pytest.raises(ValueError):
        parse_reply('I will do it')
    with pytest.raises(ValueError):
        parse_reply('{"summary":"done"}')


@pytest.mark.parametrize('first_name,second_name', [('claude', 'codex'), ('cc', 'cx'),
                                                  ('cc', 'codex'), ('claude', 'cx')])
def test_two_mentions_in_one_paragraph_keep_stable_claims_after_first_reply(first_name, second_name):
    value = node([paragraph(f'1、hello @{first_name} answer; @{second_name} answer', 'both')])
    mentions = find_mentions(value)
    first, second = task_for(value, mentions[0]), task_for(value, mentions[1])
    result = apply_reply(value, first, reply_blocks(first['id'], {'summary': 'first'}))
    second['id'] = 'b' * 32
    result = apply_reply(result, second, reply_blocks(second['id'], {'summary': 'second'}))
    assert not find_mentions(result)
    turn = only_turn(result)
    assert texts(model.question_of(turn)['children']) == [f'1、hello {first_name} answer; {second_name} answer']
    assert [(a['aiTaskId'], texts(a['children'])) for a in answers_of(turn)] == [
        (first['id'], ['first']), (second['id'], ['second'])]


def test_worker_persists_early_session_and_retries_same_session_before_fresh_handoff(agent_library, monkeypatch):
    from types import SimpleNamespace
    from backend.core.project_graph import agent_worker as worker
    (client, _, _), _ = agent_library
    doc, value = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    task_id = seed_legacy_task(doc, value)
    calls, clock = [], [1000.]
    monkeypatch.setattr(worker, 'time', SimpleNamespace(time=lambda: clock[0], sleep=lambda delay: clock.__setitem__(0, clock[0] + delay)))
    def run(application, prompt, **kwargs):
        calls.append({'session': kwargs['session_id'], 'resume': kwargs['resume'], 'prompt': prompt})
        session = kwargs['session_id'] or ('old-session' if len(calls) == 1 else 'fresh-session')
        kwargs['on_event']({'type': 'session', 'session_id': session, 'confirmed': True})
        # Visible while the application is still running, before a final result.
        current = tasks.get_task(doc, task_id)
        assert current['sessionId'] == session
        assert current['state'] == 'running'
        assert '@claude' in current['question']
        kwargs['on_event']({'type': 'progress', 'text': 'Saved progress checkpoint'})
        if len(calls) <= 4:
            return {'ok': False, 'error': 'api_error', 'text': '', 'session_id': session}
        return {'ok': True, 'error': '', 'text': '{"outcome":"completed","summary":"hello"}', 'session_id': session}
    monkeypatch.setattr(worker, 'run_native_agent', run)
    monkeypatch.setattr(worker, 'task_api', lambda *args, **kwargs: {})
    monkeypatch.setattr(worker, 'apply_saved_reply', lambda task: tasks.update_task(doc, task_id, state='completed'))
    worker.run_task(doc, task_id)
    assert len(calls) == 5
    assert all(call['session'] == 'old-session' and call['resume'] for call in calls[1:4])
    assert calls[4]['session'] == '' and not calls[4]['resume']
    assert 'old-session' in calls[4]['prompt'] and 'Saved progress checkpoint' in calls[4]['prompt']
    assert tasks.get_task(doc, task_id)['state'] == 'completed'


def test_restart_after_verified_output_only_retries_writeback(agent_library, monkeypatch):
    from backend.core.project_graph import agent_worker as worker
    (client, _, _), _ = agent_library
    doc, value = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    task_id = seed_legacy_task(doc, value)
    tasks.update_task(doc, task_id, state='applying', replyBlocks=reply_blocks(task_id, {'summary': 'saved'}))
    def forbidden(*args, **kwargs):
        raise AssertionError('Must not replay model work')
    monkeypatch.setattr(worker, 'run_native_agent', forbidden)
    applied = []
    monkeypatch.setattr(worker, 'apply_saved_reply', lambda task: applied.append(task['replyBlocks']))
    worker.run_task(doc, task_id)
    assert len(applied) == 1


def test_alive_process_owner_prevents_duplicate_worker_launch(agent_library, monkeypatch):
    (client, _, _), _ = agent_library
    doc, value = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    task_id = seed_legacy_task(doc, value)
    tasks.update_task(doc, task_id, worker={'pid': 42, 'created': 1})
    monkeypatch.setattr(tasks, 'process_alive', lambda identity: identity.get('pid') == 42)
    def forbidden(*args, **kwargs):
        raise AssertionError('A live owner must not be launched twice')
    monkeypatch.setattr(tasks, 'popen_service', forbidden)
    assert ORIGINAL_LAUNCH(doc, task_id)['worker']['pid'] == 42


def test_screenshot_report_embeds_pixels_and_keeps_fold_structure(tmp_path):
    from PIL import Image
    screenshot = tmp_path / 'checked.png'
    Image.new('RGB', (4, 4), (20, 80, 120)).save(screenshot)
    blocks = reply_blocks('a' * 32, {'summary': 'checked', 'details': 'verified in browser',
                                   'images': [{'path': str(screenshot), 'caption': 'Result'}]})
    assert blocks[1]['type'] == 'codeyun-collapse'
    assert blocks[2]['type'] == 'img'
    assert blocks[2]['url'].startswith('data:image/png;base64,')
    assert blocks[3]['children'][0]['text'] == 'Result'


def test_long_summary_is_automatically_folded_without_losing_content():
    summary = '简短结论。' + '需要完整保留的详细回答。' * 30
    blocks = reply_blocks('a' * 32, {'summary': summary})
    assert blocks[0]['children'][0]['text'] == '+、简短结论。'
    assert blocks[1]['type'] == 'codeyun-collapse'
    assert blocks[1]['children'][0]['children'][0]['text'] == summary


def test_non_admin_and_writable_shared_graph_cannot_trigger_local_execution(agent_library):
    from backend.core.access.auth import get_current_active_user
    from backend.models import User, ResourceAccessGrant
    from sqlmodel import Session
    (client, owner, engine), _ = agent_library
    doc, _ = create_question(client)
    client.app.dependency_overrides[get_current_active_user] = lambda: User(id=1, username='test', hashed_password='', is_superuser=False)
    assert client.put(f'/files/{doc}/ai-agent', json={'enabled': True}).status_code == 403
    client.app.dependency_overrides[get_current_active_user] = lambda: User(id=1, username='test', hashed_password='', is_superuser=True)
    with Session(engine) as session:
        session.add(ResourceAccessGrant(resource_type='project_graph', resource_id=str(doc), subject_key='user:2',
                                       subject_type='user', subject_user_id=2, role='editor'))
        session.commit()
    assert client.put(f'/files/{doc}/ai-agent', json={'enabled': True}).status_code == 403
    owner['id'] = 2
    client.app.dependency_overrides[get_current_active_user] = lambda: User(id=2, username='other', hashed_password='', is_superuser=True)
    # Global administrative graph access still cannot impersonate its owner.
    assert client.get(f'/files/{doc}/ai-agent').status_code == 403


def test_conflict_retry_refreshes_question_and_does_not_reapply_stale_report(agent_library):
    (client, _, _), _ = agent_library
    doc, value = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    task_id = seed_legacy_task(doc, value)
    tasks.update_task(doc, task_id, state='conflict', replyBlocks=reply_blocks(task_id, {'summary': 'old answer'}))
    value['details'][0]['children'][0]['text'] = '1、new question'
    revision = client.get(f'/files/{doc}').json()['revision']
    client.put(f'/files/{doc}/content', json={'content': archive(value), 'expectedRevision': revision})
    response = client.post(f'/files/{doc}/ai-agent/tasks/{task_id}/retry', json={})
    assert response.status_code == 200, response.text
    task = tasks.get_task(doc, task_id)
    assert task['replyBlocks'] is None and 'new question' in task['question']
    assert task['state'] == 'queued'


def test_backend_restart_recovers_existing_task_even_after_feature_is_disabled(agent_library, monkeypatch):
    import asyncio
    import backend.db
    from backend.api.routes.project_graph.project_graph_agents import scheduler_loop
    from backend.models import User
    from sqlmodel import Session
    (client, _, engine), launched = agent_library
    doc, value = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    task_id = seed_legacy_task(doc, value)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': False})
    with Session(engine) as session:
        session.add(User(id=1, username='test', hashed_password='', is_superuser=True))
        session.commit()
    launched.clear()
    monkeypatch.setattr(backend.db, 'engine', engine)
    async def stop_after_iteration(_):
        raise asyncio.CancelledError
    monkeypatch.setattr(asyncio, 'sleep', stop_after_iteration)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scheduler_loop())
    assert launched == [(doc, task_id)]
