from backend.core.task_pool.proposals import MAX_TEXT, validate_proposal


def item(state='planning', depends=(), parent=None):
    return {'state': state, 'dependsOn': list(depends), 'workspace': 'C:/ws', 'parentId': parent, 'version': 1}


def child(ref, depends=(), **extra):
    return {'ref': ref, 'title': ref, 'instructions': f'do {ref}', 'acceptance': 'ok', 'dependsOn': list(depends),
            'resources': [], **extra}


def decision(task_id, action='split', depends=(), subtasks=(), **extra):
    return {'taskId': task_id, 'action': action, 'reason': 'r', 'dependsOn': list(depends), 'resources': [],
            'instructions': 'do', 'acceptance': 'ok', 'subtasks': list(subtasks), 'summary': '', 'details': '',
            **extra}


def run(pool, targets, *decisions):
    return validate_proposal({'confidence': 'high', 'decisions': list(decisions)}, pool=pool, targets=targets)


def test_split_root_dependency_is_inherited_by_every_child():
    pool = {'A': item('running'), 'B': item()}
    accepted, rejected, _ = run(pool, {'B': 'planning'},
                                decision('B', depends=['A'], subtasks=[child('x'), child('y', ['x'])]))
    assert rejected == {}
    [split] = accepted
    assert split['dependsOn'] == ['A']
    assert [c['dependsOn'] for c in split['subtasks']] == [['A'], ['x', 'A']]


def test_revise_keeps_old_children_on_root_but_does_not_inherit_them():
    pool = {'P': item('completed'), 'R': item('verifying', ['P', 'old']), 'old': item('completed', parent='R')}
    accepted, rejected, _ = run(pool, {'R': 'verifying'}, decision('R', 'revise', subtasks=[child('fix')]))
    assert rejected == {} and accepted[0]['subtasks'][0]['dependsOn'] == ['P']


def test_unknown_failed_or_self_root_dependency_rejects_the_split():
    pool = {'B': item(), 'F': item('failed')}
    for depends in (['missing'], ['F'], ['B']):
        accepted, rejected, _ = run(pool, {'B': 'planning'}, decision('B', depends=depends, subtasks=[child('x')]))
        assert accepted == [] and 'B' in rejected


def test_cycle_through_inherited_root_dependency_is_rejected():
    pool = {'A': item(), 'B': item()}
    accepted, rejected, _ = run(pool, {'A': 'planning', 'B': 'planning'},
                                decision('A', 'execute', depends=['B']),
                                decision('B', depends=['A'], subtasks=[child('x')]))
    assert accepted == [] and set(rejected) == {'A', 'B'}
    # Parent -> child aggregation alone is not a cycle.
    accepted, rejected, _ = run(pool, {'B': 'planning'}, decision('B', subtasks=[child('x'), child('y', ['x'])]))
    assert rejected == {} and len(accepted) == 1


def test_oversize_execution_text_is_rejected_not_truncated():
    pool = {'B': item()}
    long = 'x' * MAX_TEXT + '最后的关键约束'
    for raw in (decision('B', 'execute', instructions=long), decision('B', 'execute', acceptance=long),
                decision('B', subtasks=[child('x', instructions=long)])):
        accepted, rejected, _ = run(pool, {'B': 'planning'}, raw)
        assert accepted == [] and '拒绝截断' in rejected['B']
    accepted, _, _ = run(pool, {'B': 'planning'}, decision('B', 'execute', instructions='y' * MAX_TEXT))
    assert accepted[0]['instructions'] == 'y' * MAX_TEXT
