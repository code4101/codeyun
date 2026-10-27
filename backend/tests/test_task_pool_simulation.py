"""Core simulation through real providers with fake jobs and a scripted planner (no models, no processes).

submit -> tick (plan job) -> apply execute -> tick (claim + attempt job) -> worker report
-> tick (verification plan) -> apply accept -> write answer. Monitors that live in other
modules are no-ops here; their own suites cover them.
"""
import json
from functools import partial

from sqlmodel import Session

from backend.core.project_graph import conversations as conv
from backend.core.task_pool import attempt_state, coordinator, launch, plan_apply, store, submissions
from backend.models import TaskPoolItem, User
from backend.tests.test_task_pool_submissions import RICH, add_doc, conversation, doc_value, engine  # noqa: F401


def decision(task_id, action, **extra):
    return {'taskId': task_id, 'action': action, 'reason': 'r', 'dependsOn': [], 'resources': [],
            'instructions': '', 'acceptance': '', 'subtasks': [], 'summary': '', 'details': '', **extra}


def planner_result(engine, decisions):  # noqa: F811
    with Session(engine) as session:
        run = store.get_settings_row(session, 1).planner_run
    result = {'ok': True, 'backend': run['config']['backend'], 'targets': run['targets'], 'versions': run['versions'],
              'permission_denials': [], 'proposal': {'confidence': 'high', 'decisions': decisions}}
    return run['id'], result


def test_submit_plan_execute_verify_accept_writeback(engine, tmp_path):  # noqa: F811
    locks, artifacts = tmp_path / 'locks', tmp_path / 'artifacts'
    add_doc(engine, [conversation(RICH)])
    with Session(engine) as session:
        task_id = submissions.submit(session, session.get(User, 1), document_id='7', conversation_id='c1',
                                     draft_id='d1', key='d1', executor='cc', blocks=RICH,
                                     workspace=str(tmp_path))['task'].id
    jobs = []

    def create(job_type, payload, owner_id):
        jobs.append((job_type, payload))
        return f'job-{len(jobs)}'

    noop = lambda owner_id, **kw: {}  # noqa: E731
    providers = {'reconcile_planner': noop, 'reconcile_attempts': noop, 'flush_answers': noop,
                 'start_plan': partial(launch.start_plan, create_job=create, launch_job=lambda job_id: None),
                 'start_attempt_job': partial(launch.start_attempt_job, create_job=create,
                                              launch_job=lambda job_id: None)}

    def tick():
        return coordinator.tick(db_engine=engine, artifact_root=artifacts, lock_root=locks, providers=providers)

    assert tick()['plans'] == 1 and jobs[-1][0] == 'task-pool.plan'
    run_id, result = planner_result(engine, [decision(
        task_id, 'execute', instructions='回答问题', acceptance='给出结论',
        resources=[{'key': 'file:notes.md', 'mode': 'write'}])])
    assert plan_apply.apply_plan_result(1, run_id, result, db_engine=engine, lock_root=locks,
                                        is_alive=lambda identity: False)['status'] == 'applied'

    counts = tick()
    assert counts['claimed'] == 1 and counts['launched'] == 1 and jobs[-1][0] == 'task-pool.attempt'
    payload = jobs[-1][1]
    with Session(engine) as session:
        assert session.get(TaskPoolItem, task_id).session_json['jobId'] == f'job-{len(jobs)}'
    attempt_state.start_attempt(task_id, payload['attempt'], payload['nonce'], f'job-{len(jobs)}', db_engine=engine,
                                lock_root=locks, worker_identity={'pid': 999999, 'created': 1.0})
    report = {'status': 'completed', 'summary': '已完成', 'details': '第一行\n第二行'}
    finished = attempt_state.finish_attempt(task_id, payload['attempt'], payload['nonce'],
                                            {'ok': True, 'text': json.dumps(report, ensure_ascii=False)},
                                            db_engine=engine, lock_root=locks)
    assert finished['state'] == 'verifying', finished

    assert tick()['plans'] == 1
    run_id, result = planner_result(engine, [decision(task_id, 'accept', summary='已完成', details='第一行\n第二行')])
    assert plan_apply.apply_plan_result(1, run_id, result, db_engine=engine, lock_root=locks,
                                        is_alive=lambda identity: False)['status'] == 'applied'
    with Session(engine) as session:
        task = session.get(TaskPoolItem, task_id)
        assert (task.state, task.answer_state, task.outputs_json.get('accepted')) == ('completed', 'pending', True)
        assert submissions.write_answer(session, task, task.outputs_json.get('summary', '已完成'),
                                        task.outputs_json.get('details', ''))['status'] == 'applied'
    [turn] = conv.turns(doc_value(engine)[0])
    [answer] = [child for child in turn['children'] if child['type'] == conv.ANSWER]
    assert answer['aiTaskId'] == task_id and answer['children'][0]['children'][0]['text'] == '已完成'
    assert tick()['plans'] == 0  # Nothing left to plan; no model is ever called by the tick.
