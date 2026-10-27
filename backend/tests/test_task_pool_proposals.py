"""Planner proposal validation: whole-graph DAG, targets, staleness and confidence."""
from backend.core.task_pool.proposals import validate_proposal
from backend.core.task_pool.resources import normalize_workspace

WS = '/repo'


def pool(**tasks):
    return {task_id: {'state': 'planning', 'dependsOn': [], 'workspace': WS, 'parentId': None, 'version': 1, **spec}
            for task_id, spec in tasks.items()}


def execute(task_id, depends=(), resources=()):
    return {'taskId': task_id, 'action': 'execute', 'reason': 'r', 'dependsOn': list(depends),
            'resources': list(resources), 'instructions': 'do it', 'acceptance': 'ok'}


def split(task_id, *subtasks):
    return {'taskId': task_id, 'action': 'split', 'reason': 'r',
            'subtasks': [{'ref': ref, 'title': ref, 'instructions': 'step', 'acceptance': '',
                          'dependsOn': list(depends), 'resources': []} for ref, depends in subtasks]}


def run(decisions, tasks, targets, confidence='high', snapshot=None):
    return validate_proposal({'decisions': decisions, 'confidence': confidence},
                             pool=tasks, targets=targets, snapshot=snapshot)


def test_split_and_other_root_form_one_dag():
    tasks = pool(A={}, B={}, done={'state': 'completed'})
    accepted, rejected, ignored = run([split('A', ('s1', []), ('s2', ['s1', 'done'])), execute('B', ['A'])],
                                      tasks, {'A': 'planning', 'B': 'planning'})
    assert (rejected, ignored) == ({}, [])
    assert [d['taskId'] for d in accepted] == ['A', 'B']
    assert accepted[0]['subtasks'][1]['dependsOn'] == ['s1', 'done']


def test_cycle_spanning_split_and_another_root_rejects_both():
    tasks = pool(A={}, B={}, C={})
    # A waits for its subtask s1, s1 waits for B, B waits for A.
    accepted, rejected, _ = run([split('A', ('s1', ['B'])), execute('B', ['A']), execute('C')],
                                tasks, {'A': 'planning', 'B': 'planning', 'C': 'planning'})
    assert set(rejected) == {'A', 'B'} and all('环' in reason for reason in rejected.values())
    assert [d['taskId'] for d in accepted] == ['C']


def test_cycle_through_existing_edges_rejects_only_the_new_edge():
    tasks = pool(A={}, B={}, C={'state': 'waiting', 'dependsOn': ['A']})
    accepted, rejected, _ = run([execute('A', ['C']), execute('B', ['C'])], tasks,
                                {'A': 'planning', 'B': 'planning'})
    assert set(rejected) == {'A'}
    assert [d['taskId'] for d in accepted] == ['B']


def test_unknown_failed_cancelled_self_and_child_dependencies_rejected():
    tasks = pool(A={}, F={'state': 'failed'}, X={'state': 'cancelled'}, K={'state': 'waiting', 'parentId': 'A'})
    for depends, fragment in ((['nope'], '不存在'), (['F'], '失败'), (['X'], '失败'), (['A'], '自身'),
                              (['K'], '子任务')):
        accepted, rejected, _ = run([execute('A', depends)], tasks, {'A': 'planning'})
        assert accepted == [] and fragment in rejected['A'], depends
    _, rejected, _ = run([split('A', ('s1', ['F']))], tasks, {'A': 'planning'})
    assert '失败' in rejected['A']


def test_invalid_subtask_refs_rejected():
    tasks = pool(A={}, B={})
    for decision in (split('A', ('B', [])), split('A', ('s', []), ('s', [])), split('A', ('s', ['s'])),
                     split('A', ('s', ['A'])), split('A', ('a:b', [])), split('A')):
        accepted, rejected, _ = run([decision], tasks, {'A': 'planning'})
        assert accepted == [] and 'A' in rejected, decision


def test_duplicate_decisions_reject_that_target_only():
    tasks = pool(A={}, B={})
    accepted, rejected, _ = run([execute('A'), execute('A'), execute('B')], tasks,
                                {'A': 'planning', 'B': 'planning'})
    assert '多个' in rejected['A'] and [d['taskId'] for d in accepted] == ['B']


def test_non_target_decisions_are_ignored_and_uncovered_targets_rejected():
    tasks = pool(A={}, R={'state': 'running'})
    accepted, rejected, ignored = run([{'taskId': 'R', 'action': 'bogus'}, execute('ghost')], tasks,
                                      {'A': 'planning'})
    assert accepted == [] and 'R' not in rejected and 'ghost' not in rejected
    assert {item['taskId'] for item in ignored} == {'R', 'ghost'}
    assert '未覆盖' in rejected['A']


def test_stale_snapshot_ignored_not_rejected():
    tasks = pool(A={'version': 3}, B={'version': 1})
    accepted, rejected, ignored = run([execute('A'), execute('B')], tasks, {'A': 'planning', 'B': 'planning'},
                                      snapshot={'A': 2, 'B': 1})
    assert [d['taskId'] for d in accepted] == ['B'] and rejected == {}
    assert ignored == [{'taskId': 'A', 'reason': 'stale'}]


def test_low_confidence_only_allows_attention():
    tasks = pool(A={}, B={}, V={'state': 'verifying'})
    accepted, rejected, _ = run([execute('A'), {'taskId': 'B', 'action': 'attention', 'reason': ''},
                                 {'taskId': 'V', 'action': 'accept', 'reason': 'ok', 'summary': 'done'}],
                                tasks, {'A': 'planning', 'B': 'planning', 'V': 'verifying'}, confidence='low')
    assert set(rejected) == {'A', 'V'} and all('置信度' in reason for reason in rejected.values())
    assert accepted == [{'taskId': 'B', 'action': 'attention', 'reason': '规划器无法确定安全方案'}]
    # Missing confidence is treated as low.
    _, rejected, _ = validate_proposal({'decisions': [execute('A')]}, pool=tasks, targets={'A': 'planning'})
    assert 'A' in rejected


def test_phase_actions_and_accept_summary():
    tasks = pool(A={}, V={'state': 'verifying'})
    _, rejected, _ = run([execute('V')], tasks, {'V': 'verifying'})
    assert '不允许' in rejected['V']
    _, rejected, _ = run([{'taskId': 'A', 'action': 'accept', 'summary': 's'}], tasks, {'A': 'planning'})
    assert '不允许' in rejected['A']
    _, rejected, _ = run([{'taskId': 'V', 'action': 'accept', 'summary': ''}], tasks, {'V': 'verifying'})
    assert '摘要' in rejected['V']


def test_malformed_proposal_rejects_all_live_targets():
    tasks = pool(A={'version': 2}, B={})
    accepted, rejected, ignored = validate_proposal('nope', pool=tasks, targets={'A': 'planning', 'B': 'planning'},
                                                    snapshot={'A': 1})
    assert accepted == [] and set(rejected) == {'B'} and ignored == [{'taskId': 'A', 'reason': 'stale'}]


def test_execute_resources_canonicalized():
    tasks = pool(A={})
    accepted, _, _ = run([execute('A', resources=[{'key': 'file:./src//a.py', 'mode': 'read'}])], tasks,
                         {'A': 'planning'})
    assert accepted[0]['resources'] == [{'key': f'file:{normalize_workspace(WS)}:src/a.py', 'mode': 'read'}]
    accepted, _, _ = run([execute('A')], tasks, {'A': 'planning'})
    assert accepted[0]['resources'] == [{'key': 'workspace:' + normalize_workspace(WS), 'mode': 'write'}]
