import pytest

from backend.core.task_pool.proposals import DECISION_SCHEMA, PROPOSAL_SCHEMA, validate_proposal

POOL = {'t1': {'state': 'planning', 'dependsOn': [], 'workspace': 'C:/ws', 'parentId': None, 'version': 1}}


def decide(action='execute', **extra):
    decision = {'taskId': 't1', 'action': action, 'reason': 'r', 'dependsOn': [], 'resources': [],
                'instructions': 'do', 'acceptance': 'ok', 'subtasks': [], 'summary': '', 'details': '', **extra}
    return validate_proposal({'confidence': 'high', 'decisions': [decision]}, pool=POOL,
                             targets={'t1': 'planning'}, snapshot={'t1': 1})


def subtask(**extra):
    return {'ref': 'a', 'title': 'A', 'instructions': 'do a', 'acceptance': 'ok', 'dependsOn': [],
            'resources': [], **extra}


def test_recovery_policy_is_optional_and_defaults_to_manual():
    assert 'recoveryPolicy' not in DECISION_SCHEMA['required']
    assert DECISION_SCHEMA['properties']['recoveryPolicy']['enum'] == ['manual', 'local_reversible']
    assert PROPOSAL_SCHEMA['properties']['decisions']['items'] is DECISION_SCHEMA
    accepted, rejected, _ = decide()
    assert rejected == {} and accepted[0]['recoveryPolicy'] == 'manual'
    accepted, _, _ = decide('split', subtasks=[subtask()])
    assert accepted[0]['subtasks'][0]['recoveryPolicy'] == 'manual'


def test_explicit_local_reversible_is_kept():
    accepted, _, _ = decide(recoveryPolicy='local_reversible')
    assert accepted[0]['recoveryPolicy'] == 'local_reversible'
    accepted, _, _ = decide('split', subtasks=[subtask(recoveryPolicy='local_reversible')])
    assert accepted[0]['subtasks'][0]['recoveryPolicy'] == 'local_reversible'


@pytest.mark.parametrize('extra', [{'recoveryPolicy': 'auto_replay'},
                                   {'subtasks': [subtask(recoveryPolicy='always')]}])
def test_unknown_recovery_policy_rejects_the_decision(extra):
    action = 'split' if 'subtasks' in extra else 'execute'
    accepted, rejected, _ = decide(action, **extra)
    assert accepted == [] and '恢复策略' in rejected['t1']
