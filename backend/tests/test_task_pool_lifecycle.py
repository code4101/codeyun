"""Business lifecycle through ``coordinator.tick`` with the real providers.

Only the LocalJob runtime (create/launch/get), the planner model and the
native CLI are faked. Submissions, plan_apply, scheduling, launch,
attempt_state/execution, planning_job, both monitors and writeback run for
real on a temporary SQLite database. Fake jobs run their real handler
synchronously inside ``launch`` (outside every guard, like a worker) and on
completion REPLACE ``result_json`` (dropping ``__progress__``) like LocalJob.
"""
import copy
import itertools
import json
from functools import partial

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.core.notes.documents import (NoteDocUpdateRequest, apply_note_doc_update, get_note_doc, plate_envelope,
                                   plate_value)
from backend.api.routes.notes.notes import build_note_node
from backend.core.project_graph import conversations as conv
from backend.core.task_pool import (attempt_monitor, coordinator, execution, launch, planning_job, scheduling, store,
                                    submissions, writeback)
from backend.core.task_pool.planner import PlannerResult
from backend.core.task_pool.planner_monitor import reconcile_planner
from backend.models import TaskPlannerSetting, User
from backend.schemas import NoteCreate

DEAD = lambda identity: False  # noqa: E731  Every worker/child of a finished fake job has exited.
_PIDS = itertools.count(4_100_000)  # Never-existing PIDs: no real process is ever addressed.
ROUND_1 = [{'type': 'p', 'children': [{'text': '1. 整理 @docs/a.md 的结论'}]},
           {'type': 'p', 'children': [{'text': '2. 保留原有编号 @cc 不要拆分'}]}]
ROUND_2 = [{'type': 'p', 'children': [{'text': '1. 基于上一轮结论 @a'}]},
           {'type': 'p', 'children': [{'text': '2. 写出第二步说明'}]}]


def _identity():
    return {'pid': next(_PIDS), 'created': 1_000.0}


class FakeJobs:
    """LocalJob stand-in: rows in memory, real handlers, terminal result replaces progress."""

    def __init__(self, engine, tmp_path, lock_root, planner, native):
        self.engine, self.tmp, self.lock_root = engine, tmp_path, lock_root
        self.planner, self.native, self.jobs = planner, native, {}

    def create(self, job_type, payload, owner_id):
        job_id = f'job-{len(self.jobs) + 1}'
        self.jobs[job_id] = type('Job', (), {})()
        self.jobs[job_id].__dict__.update(id=job_id, job_type=job_type, input_json=copy.deepcopy(payload),
                                          user_id=owner_id, status='queued', result_json={},
                                          worker_pid=None, worker_started_at=None)
        return job_id

    def get(self, job_id):
        return self.jobs.get(job_id)

    def launch(self, job_id):
        job, worker = self.jobs[job_id], _identity()
        with Session(self.engine) as s:  # Attached before launch, outside any guard/transaction.
            if job.job_type == launch.PLAN_JOB:
                assert s.get(TaskPlannerSetting, job.user_id).planner_run['jobId'] == job_id
            else:
                assert store.require(s, job.input_json['taskId']).session_json['jobId'] == job_id
        job.__dict__.update(status='running', worker_pid=worker['pid'], worker_started_at=worker['created'])
        context = type('Ctx', (), {'db_engine': self.engine, 'run_id': job_id,
                                   'raise_if_cancelled': lambda self: None,
                                   'heartbeat': lambda self, **kw: job.result_json.update(
                                       __progress__={'metadata': copy.deepcopy(kw.get('metadata') or {})})})()
        try:
            if job.job_type == launch.PLAN_JOB:
                result = planning_job.run_plan_job(context, job.input_json, planner=self.planner,
                                                   worker_identity=worker)
            else:
                result = execution.run_attempt_job(context, job.input_json, native_runner=self.native,
                                                   artifact_root=self.tmp / 'attempts', lock_root=self.lock_root)
            job.__dict__.update(status='succeeded', result_json=copy.deepcopy(result))
        except Exception as exc:  # pragma: no cover - surfaced through the assertions
            job.__dict__.update(status='failed', result_json={}, error=type(exc).__name__)


@pytest.fixture
def world(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'pool.db'}", connect_args={'check_same_thread': False})
    SQLModel.metadata.create_all(engine)
    # The attempt worker is a separate (fake, exited) process, not this pytest process.
    with Session(engine) as s:
        s.add(User(id=1, username='owner', hashed_password='x', is_active=True, is_superuser=True))
        s.commit()
    return engine, tmp_path


def _document(engine, title, value) -> str:
    with Session(engine) as s:
        note = build_note_node(NoteCreate(title=title, format_type='plate', content=plate_envelope(value)), 1, s)
        s.add(note)
        s.commit()
        return str(note.numeric_id)


def _value(engine, doc_id):
    with Session(engine) as s:
        return plate_value(get_note_doc(s, doc_id))


def _save_draft(engine, doc_id, conversation_id, blocks) -> str:
    """The editor saving the trailing draft (a user edit through the note-docs provider)."""
    with Session(engine) as s:
        note, user = get_note_doc(s, doc_id), s.get(User, 1)
        value = copy.deepcopy(plate_value(note))
        draft = next(b for b in value if b.get('conversationId') == conversation_id)['children'][-1]
        draft['children'] = copy.deepcopy(blocks)
        apply_note_doc_update(s, note, NoteDocUpdateRequest(base_version=int(note.version),
                                                            expected_fields={'content': note.content},
                                                            content=plate_envelope(value)), user)
        return draft['id']


def _submit(engine, doc_id, conversation_id, draft_id, key, blocks, workspace) -> str:
    with Session(engine) as s:
        out = submissions.submit(s, s.get(User, 1), document_id=doc_id, conversation_id=conversation_id,
                                 draft_id=draft_id, key=key, executor='cc', blocks=blocks, workspace=workspace)
        assert out['status'] == 'created'
        return out['task'].id


def _tasks(engine):
    with Session(engine) as s:
        return {t.id: t for t in store.list_tasks(s, 1, limit=None)}


def test_two_rounds_plan_execute_accept_and_write_back_exactly_once(world):
    engine, tmp = world
    workspace, lock_root = tmp / 'ws', tmp / 'locks'
    workspace.mkdir()
    conversation_id, seed = conv.stable_id('lifecycle', 'conversation'), 'lifecycle'
    draft = {'type': conv.DRAFT, 'id': conv.stable_id(seed, 'draft'), 'children': copy.deepcopy(ROUND_1)}
    intro = {'type': 'p', 'children': [{'text': '文档原有内容，不能被改动'}]}
    doc = _document(engine, '需求文档', [intro, {'type': conv.CONVERSATION, 'id': conversation_id,
                                                'conversationId': conversation_id, 'title': '对话',
                                                'children': [draft]}])
    other_value = [{'type': 'p', 'children': [{'text': '另一个独立文档'}]}]
    other = _document(engine, '其他文档', other_value)
    a = _submit(engine, doc, conversation_id, draft['id'], 'k1', ROUND_1, str(workspace))
    draft_2 = _save_draft(engine, doc, conversation_id, ROUND_2)
    b = _submit(engine, doc, conversation_id, draft_2, 'k2', ROUND_2, str(workspace))
    pending_draft = [{'type': 'p', 'children': [{'text': '还没提交的草稿'}]}]
    _save_draft(engine, doc, conversation_id, pending_draft)

    planner_calls, native_calls = [], []

    def planner(snapshot, config, *, artifact_dir, on_event):
        planner_calls.append(dict(snapshot['targets']))
        child = _identity()
        on_event({'type': 'process', 'identity': child})
        decisions = []
        for tid, phase in snapshot['targets'].items():
            if phase == 'verifying':
                outputs = snapshot['tasks'][tid]['outputs']
                decisions.append({'taskId': tid, 'action': 'accept', 'reason': '报告满足验收标准',
                                  'summary': outputs['summary'], 'details': outputs['details']})
            else:
                name = 'a' if tid == a else 'b'
                decisions.append({'taskId': tid, 'action': 'execute', 'reason': '可直接执行',
                                  'dependsOn': [a] if tid == b else [], 'instructions': f'完成 {name}',
                                  'acceptance': '给出结论',
                                  'resources': [{'key': f'file:{workspace}/docs/{name}.md', 'mode': 'write'}]})
        on_event({'type': 'process', 'identity': {}})
        return PlannerResult(ok=True, backend=config.backend, proposal={'decisions': decisions, 'confidence': 'high'},
                             process=child, versions=snapshot['versions'], targets=snapshot['targets'])

    def native(application, prompt, *, directory, session_id, resume, timeout, on_event, log_directory):
        native_calls.append(application)
        n = len(native_calls)
        on_event({'type': 'session', 'session_id': f's-{n}', 'confirmed': True})
        on_event({'type': 'process', 'identity': _identity()})
        on_event({'type': 'process', 'identity': {}})
        report = {'status': 'completed', 'summary': f'第{n}轮已完成', 'details': f'细节 {n}\n第二行',
                  'artifacts': [], 'receipts': []}
        return {'ok': True, 'text': '```json\n' + json.dumps(report, ensure_ascii=False) + '\n```'}

    jobs = FakeJobs(engine, tmp, lock_root, planner, native)
    writes = []

    def writer(session, task, summary, details='', *, stage=None):
        writes.append(task.id)
        if len(writes) == 1:  # First write meets a concurrent edit: retryable conflict, nothing written.
            return {'status': 'unavailable', 'reason': 'conflict', 'documentVersion': None, 'retryable': True}
        return submissions.write_answer(session, task, summary, details, stage=stage)

    providers = {
        'reconcile_planner': partial(reconcile_planner, get_job=jobs.get, is_alive=DEAD),
        'reconcile_attempts': partial(attempt_monitor.reconcile_attempts, get_job=jobs.get, is_alive=DEAD),
        'reconcile_readiness': partial(scheduling.reconcile_readiness, is_alive=DEAD),
        'claim_next': partial(scheduling.claim_next, is_alive=DEAD),
        'flush_answers': partial(writeback.flush_answers, write_answer=writer),
        'start_plan': partial(launch.start_plan, create_job=jobs.create, launch_job=jobs.launch),
        'start_attempt_job': partial(launch.start_attempt_job, create_job=jobs.create, launch_job=jobs.launch),
    }
    tick = partial(coordinator.tick, db_engine=engine, artifact_root=tmp / 'plans', lock_root=lock_root,
                   providers=providers)
    for _ in range(10):
        assert tick()['errors'] == 0
        tasks = _tasks(engine)
        if all(t.state == 'completed' for t in tasks.values()) and tasks[b].answer_state == 'written':
            break
    tasks = _tasks(engine)
    assert set(tasks) == {a, b} and all(t.outputs_json['accepted'] is True for t in tasks.values())
    assert (tasks[a].answer_state, tasks[b].answer_state) == ('pending', 'written')  # a: conflict, backing off.
    assert native_calls == ['claude', 'claude']
    assert planner_calls == [{a: 'planning', b: 'planning'}, {a: 'verifying'}, {b: 'verifying'}]
    assert tasks[a].input_json['text'] == '1. 整理 @docs/a.md 的结论\n2. 保留原有编号 @cc 不要拆分'
    assert tasks[b].input_json['blocks'] == ROUND_2 and tasks[b].input_json['context']['priorTaskIds'] == [a]
    assert tasks[b].depends_on == [a] and tasks[b].started_at >= tasks[a].outputs_json['acceptedAt']
    ws_key = str(workspace).replace(chr(92), '/').casefold()
    assert tasks[a].resources == [{'key': f'file:{ws_key}:docs/a.md', 'mode': 'write'}]
    upstream = tasks[b].input_artifacts
    assert [r['taskId'] for r in upstream] == [a] and upstream[0]['outputs']['accepted'] is True
    assert upstream[0]['outputs']['summary'] == tasks[a].outputs_json['summary']

    tick(now=tasks[a].retry_at + 1)  # Past the bounded backoff: the real provider writes it once.
    for _ in range(3):  # Idle ticks: no planner, executor or writer activity.
        assert tick()['errors'] == 0
    tasks = _tasks(engine)
    assert (tasks[a].answer_state, tasks[b].answer_state) == ('written', 'written')
    assert native_calls == ['claude', 'claude'] and len(planner_calls) == 3 and sorted(writes) == sorted([a, b, a])
    value = _value(engine, doc)
    assert value[0] == intro and _value(engine, other) == other_value
    conversation = next(block for block in value if block.get('conversationId') == conversation_id)
    answers = [child for turn in conv.turns(conversation) for child in turn['children']
               if child.get('type') == conv.ANSWER]
    assert sorted(x['aiTaskId'] for x in answers) == sorted([a, b])
    assert [conv.question_of(turn)['children'] for turn in conv.turns(conversation)] == [ROUND_1, ROUND_2]
    assert conversation['children'][-1]['type'] == conv.DRAFT
    assert conversation['children'][-1]['children'] == pending_draft
