import base64
import copy
from types import SimpleNamespace

from backend.tests.test_project_graph_agents import agent_library, create_question, archive, paragraph  # noqa: F401
from backend.tests.test_project_graph_files import library  # noqa: F401
from backend.core.project_graph import agent_tasks as tasks, agent_readiness as readiness
from backend.core.project_graph.agent_content import parse_reply, reply_blocks
from backend.core.project_graph.codec import import_prg
from backend.core.project_graph.conversation_content import apply_reply, find_mentions, prepare_conversations
from backend.core.project_graph.agent_content import claim_key


def persisted(client, doc):
    return import_prg(base64.b64decode(client.get(f'/files/{doc}').json()['content']))['fixture']


def test_final_fenced_report_after_progress_is_accepted():
    assert parse_reply('Checked the existing fix.\n\n```json\n{"outcome":"completed","summary":"verified"}\n```')['summary'] == 'verified'


def test_observation_resets_on_body_edits_and_editor_lease():
    source = {'details': [paragraph('draft @cc', 'q')]}
    first = readiness.observe({}, source, 100)
    assert not readiness.is_ready(first, 159)
    assert readiness.is_ready(readiness.observe(first, source, 160), 160)
    changed = copy.deepcopy(source)
    changed['details'].append(paragraph('still writing after the marker', 'later'))
    second = readiness.observe(first, changed, 150)
    assert not readiness.is_ready(second, 160)
    held = readiness.observe(second, changed, 209, editing=True)
    assert not readiness.is_ready(held, 210)
    assert readiness.is_ready(held, 269)
    # Metadata-only revision bumps are not typing; changed user text is.
    changed['revision'] = 2
    assert readiness.is_ready(readiness.observe(held, changed, 300), 300)
    changed['details'][-1]['children'][0]['text'] += '!'
    assert not readiness.is_ready(readiness.observe(held, changed, 300), 300)


def test_grouping_and_answer_arrival_do_not_reset_but_pending_question_edits_do():
    source = {'uuid': 'n', 'details': [paragraph('1、q', 'q'), paragraph('@cc @cx go', 'm')]}
    ready = readiness.observe({}, source, 100)
    first, second = find_mentions(source)
    wrapped = {**source, 'details': prepare_conversations(source['details'], 'n')}
    task = {**first, 'id': 'a' * 32, 'nodeId': 'n', 'claimKey': claim_key('n', first)}
    answered = apply_reply(wrapped, task, reply_blocks(task['id'], {'summary': 'ok'}))
    # Wrapping, consuming the first marker and the answer arriving are GAI writes, not typing.
    for value in (wrapped, answered):
        assert readiness.is_ready(readiness.observe(ready, value, 160), 160)
    [pending] = find_mentions(answered)
    assert claim_key('n', pending) == claim_key('n', second)
    [conversation] = answered['details']
    question = conversation['children'][0]['children'][0]
    assert question['type'] == 'codeyun-conversation-question'
    typed_draft = copy.deepcopy(answered)
    typed_draft['details'][0]['children'][-1]['children'] = [paragraph('next @cx', 'd')]
    assert not readiness.is_ready(readiness.observe(ready, typed_draft, 160), 160)
    question['children'][1]['children'][0]['text'] += ' more'
    assert not readiness.is_ready(readiness.observe(ready, answered, 160), 160)


def test_automatic_scan_waits_and_rechecks_queue_before_execution(agent_library, monkeypatch):
    import backend.api.project_graph_agents as api
    (client, _, _), launched = agent_library
    monkeypatch.setattr(readiness, 'SETTLE_SECONDS', 60)
    clock = [1000.]
    monkeypatch.setattr(api, 'time', SimpleNamespace(time=lambda: clock[0]))
    doc, value = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    scan = lambda: client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created']
    assert scan() == [] and launched == []
    clock[0] += 59
    assert scan() == []
    value['details'].append(paragraph('editing below @', 'later'))
    revision = client.get(f'/files/{doc}').json()['revision']
    client.put(f'/files/{doc}/content', json={'content': archive(value), 'expectedRevision': revision})
    assert scan() == []
    clock[0] += 60
    [identity] = scan()
    assert client.get(f'/files/{doc}/ai-agent/tasks/{identity}/context').status_code == 200
    # Keep typing in the current prepared body; the claimed round stays wrapped and identified.
    value = persisted(client, doc)
    assert value['details'][0]['type'] == 'codeyun-conversation'
    assert value['details'][-1]['id'] == 'later'
    value['details'][-1]['children'][0]['text'] = 'more unsent draft'
    revision = client.get(f'/files/{doc}').json()['revision']
    client.put(f'/files/{doc}/content', json={'content': archive(value), 'expectedRevision': revision})
    assert client.get(f'/files/{doc}/ai-agent/tasks/{identity}/context').status_code == 423
    assert scan() == []
    clock[0] += 60
    assert scan() == []
    assert client.get(f'/files/{doc}/ai-agent/tasks/{identity}/context').status_code == 200


def test_changed_question_refreshes_after_settling_and_consumed_task_is_retired(agent_library, monkeypatch):
    import backend.api.project_graph_agents as api
    (client, _, _), _ = agent_library
    monkeypatch.setattr(readiness, 'SETTLE_SECONDS', 60)
    clock = [1000.]
    monkeypatch.setattr(api, 'time', SimpleNamespace(time=lambda: clock[0]))
    doc, value = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    scan = lambda: client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created']
    scan()
    clock[0] += 60
    [identity] = scan()
    tasks.update_task(doc, identity, state='conflict', replyBlocks=[paragraph('obsolete report')])
    value['details'][0]['children'][0]['text'] = 'new complete question'
    def save():
        revision = client.get(f'/files/{doc}').json()['revision']
        client.put(f'/files/{doc}/content', json={'content': archive(value), 'expectedRevision': revision})
    save()
    scan()
    assert tasks.get_task(doc, identity)['state'] == 'conflict'
    clock[0] += 60
    scan()
    refreshed = tasks.get_task(doc, identity)
    assert refreshed['state'] == 'queued' and refreshed['replyBlocks'] is None
    assert 'new complete question' in refreshed['question']
    assert len(refreshed['previousReports']) == 1
    tasks.update_task(doc, identity, state='blocked', error='invalid_reply')
    value['details'][1]['children'][0]['text'] = 'claude answer'
    save()
    scan()
    assert tasks.get_task(doc, identity)['state'] == 'superseded'


def test_saved_fenced_receipt_is_reused_and_replaced_source_is_archived(agent_library):
    (client, _, _), _ = agent_library
    doc, _ = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    scan = lambda: client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created']
    [identity] = scan()
    tasks.update_task(doc, identity, state='blocked', error='invalid_reply',
                      progress='Already checked.\n```json\n{"outcome":"completed","summary":"saved result"}\n```')
    assert scan() == []
    repaired = tasks.get_task(doc, identity)
    assert repaired['state'] == 'applying'
    assert repaired['replyBlocks'][0]['children'][0]['text'] == '+、saved result'
    assert len(tasks.list_tasks(doc)) == 1
    tasks.update_task(doc, identity, state='blocked', error='permission_denied', documentId='obsolete-source')
    scan()
    assert tasks.get_task(doc, identity)['state'] == 'superseded'


def test_legacy_interruption_resumes_automatically_without_manual_retry(agent_library):
    (client, _, _), _ = agent_library
    doc, _ = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    [identity] = client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created']
    tasks.update_task(doc, identity, state='blocked', error='invalid_reply', sessionId='original-session', progress='work saved')
    tasks.update_task(doc, identity, recoverAt=0.01)
    client.post(f'/files/{doc}/ai-agent/scan', json={})
    task = tasks.get_task(doc, identity)
    assert task['state'] == 'queued' and task['sessionId'] == 'original-session'
    assert task['cooldownCount'] == 1


def test_recovery_cooldown_releases_worker_and_does_not_bypass_permissions():
    exhausted = {'state': 'blocked', 'error': 'invalid_reply', 'sessionId': 'old', 'retryCount': 3, 'generation': 1}
    patch = tasks.cooldown_changes(exhausted, 'invalid_reply', 100)
    cooled = {**exhausted, **patch}
    assert cooled['state'] == 'blocked'  # A scheduler record, not a sleeping writer.
    assert cooled['recoverAt'] == 1000
    assert not tasks.blocked_task_recovery(cooled, now=999)['due']
    assert tasks.blocked_task_recovery(cooled, now=1000)['due']
    for error in ('permission_denied', 'authentication_error', 'configuration_error', 'blocked'):
        assert not tasks.blocked_task_recovery({**exhausted, 'error': error}, now=100)['recoverable']
    assert not tasks.blocked_task_recovery({**exhausted, 'cooldownCount': len(tasks.COOLDOWN_SECONDS)}, now=100)['recoverable']


def test_restart_reuses_legacy_fenced_receipt_without_model(agent_library, monkeypatch):
    from backend.core.project_graph import agent_worker as worker
    (client, _, _), _ = agent_library
    doc, _ = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    [identity] = client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created']
    tasks.update_task(doc, identity, error='invalid_reply', progress='Checked.\n```json\n{"outcome":"completed","summary":"saved"}\n```')
    applied = []
    monkeypatch.setattr(worker, 'apply_saved_reply', lambda task: applied.append(task['replyBlocks']))
    def no_model(*args, **kwargs):
        raise AssertionError('Must reuse saved completion')
    monkeypatch.setattr(worker, 'run_native_agent', no_model)
    worker.run_task(doc, identity)
    assert applied[0][0]['children'][0]['text'] == '+、saved'
