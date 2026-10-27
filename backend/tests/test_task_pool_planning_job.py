import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.core.jobs.local_runtime import LocalJobCancelledError
from backend.core.task_pool import store
from backend.core.task_pool.planner import PlannerConfig, PlannerResult
from backend.core.task_pool.planning_job import PlanRunFenced, run_plan_job
from backend.models import TaskPlannerSetting, User

WORKER = {'pid': 111, 'created': 5.0}
CHILD = {'pid': 222, 'created': 6.0}
CONFIG = {'backend': 'cc', 'timeout_seconds': 300}


class Ctx:
    def __init__(self, engine):
        self.run_id, self.db_engine, self.cancelled, self.beats = 'job-p', engine, False, []

    def raise_if_cancelled(self):
        if self.cancelled:
            raise LocalJobCancelledError('cancel')

    def heartbeat(self, **kw):
        self.raise_if_cancelled()
        self.beats.append(copy.deepcopy(kw))


@pytest.fixture
def env(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'pool.db'}", connect_args={'check_same_thread': False})
    SQLModel.metadata.create_all(engine, tables=[User.__table__, *(m.__table__ for m in store.TABLES)])
    with Session(engine) as session:
        session.add(User(id=1, username='admin', hashed_password='x', is_superuser=True))
        session.add(TaskPlannerSetting(owner_id=1, backend='cc', planner_run={'id': 'run-1', 'jobId': 'job-p'}))
        session.commit()
    snapshot = tmp_path / 'snapshot.json'
    snapshot.write_text(json.dumps({'ownerId': 1, 'versions': {'t1': 1}, 'targets': {'t1': 'planning'}}), 'utf-8')
    payload = {'ownerId': 1, 'planRunId': 'run-1', 'snapshotPath': str(snapshot),
               'artifactDir': str(tmp_path / 'art'), 'config': dict(CONFIG)}
    yield engine, payload
    engine.dispose()


def update_setting(engine, **values):
    with Session(engine) as session:
        row = session.get(TaskPlannerSetting, 1)
        for key, value in values.items():
            setattr(row, key, value)
        session.add(row)
        session.commit()


class FakePlanner:
    def __init__(self, during=None):
        self.calls, self.during = [], during or (lambda: None)

    def __call__(self, snapshot, config, *, artifact_dir, on_event):
        self.calls.append((snapshot, config, artifact_dir))
        on_event({'type': 'session', 'session_id': 'sess-1', 'confirmed': True})
        on_event({'type': 'process', 'identity': CHILD})
        self.during()
        on_event({'type': 'activity', 'phase': 'tool-start', 'tool': 'Read', 'id': 'u1', 'input': 'SECRET_ARG'})
        on_event({'type': 'session', 'session_id': 'other'})
        on_event({'type': 'process', 'identity': {}})
        return PlannerResult(ok=True, backend=config.backend, proposal={'decisions': []}, session_id='sess-1')


def run(env, planner, ctx=None):
    engine, payload = env
    ctx = ctx or Ctx(engine)
    return ctx, run_plan_job(ctx, payload, planner=planner, worker_identity=WORKER)


def test_valid_run_projects_ownership_and_returns_planner_result(env):
    planner = FakePlanner()
    ctx, result = run(env, planner)
    assert result['ok'] and result['proposal'] == {'decisions': []} and result['backend'] == 'cc'
    snapshot, config, artifact_dir = planner.calls[0]
    assert config == PlannerConfig(**CONFIG) and snapshot['ownerId'] == 1 and artifact_dir == Path(env[1]['artifactDir'])
    metas = [b['metadata'] for b in ctx.beats]
    assert all(b['stage'] == 'planning' for b in ctx.beats)
    assert metas[0]['worker'] == WORKER and metas[0]['child'] == {} and metas[0]['budget']['timeoutSeconds'] == 300
    assert metas[2]['child'] == CHILD == metas[2]['lastChild'] and metas[2]['phase'] == 'executing'
    last = metas[-2]
    assert last['child'] == {} and last['lastChild'] == CHILD and last['sessionId'] == 'sess-1'
    assert last['sessionConfirmed'] and last['observedSessionId'] == 'other' and last['error']
    assert 'SECRET_ARG' not in json.dumps(metas) and metas[-1]['phase'] == 'finished'


@pytest.mark.parametrize('stale', ['run', 'job', 'owner', 'snapshot'])
def test_stale_authority_never_calls_planner(env, stale, tmp_path):
    engine, payload = env
    if stale == 'run':
        update_setting(engine, planner_run={'id': 'run-2', 'jobId': 'job-p'})
    elif stale == 'job':
        update_setting(engine, planner_run={'id': 'run-1', 'jobId': 'job-other'})
    elif stale == 'owner':
        with Session(engine) as session:
            session.get(User, 1).is_superuser = False
            session.commit()
    else:
        Path(payload['snapshotPath']).write_text(json.dumps({'ownerId': 2, 'versions': {}, 'targets': {}}), 'utf-8')
    planner, ctx = FakePlanner(), Ctx(engine)
    with pytest.raises(PlanRunFenced):
        run(env, planner, ctx)
    assert planner.calls == [] and ctx.beats == []


def test_cancel_or_fence_midrun_propagates_out_of_planner_callback(env):
    engine, _ = env
    ctx = Ctx(engine)
    with pytest.raises(LocalJobCancelledError):
        run(env, FakePlanner(during=lambda: setattr(ctx, 'cancelled', True)), ctx)
    with pytest.raises(PlanRunFenced):
        run(env, FakePlanner(during=lambda: update_setting(engine, planner_run={'id': 'run-1', 'jobId': 'x'})))


def test_settings_changed_midrun_keep_captured_config(env):
    engine, _ = env
    planner = FakePlanner(during=lambda: update_setting(engine, backend='ollama', ollama_model='qwen'))
    ctx, result = run(env, planner)
    assert planner.calls[0][1].backend == 'cc' and result['backend'] == 'cc'
    assert all(b['metadata']['budget']['backend'] == 'cc' for b in ctx.beats)


def test_planner_errors_are_sanitized(env):
    def boom(*a, **k):
        raise RuntimeError('token=SECRET_KEY')
    with pytest.raises(RuntimeError) as info:
        run(env, boom)
    assert str(info.value) == 'planner_error' and info.value.__cause__ is None


def test_fresh_process_registry_has_internal_task_pool_jobs():
    code = ("from backend.core.jobs.local_runtime import get_local_job_spec as g;"
            "p=g('task-pool.plan');a=g('task-pool.attempt');"
            "print(p.user_submittable, a.user_submittable, p.resource_key({'ownerId': 1, 'planRunId': 'r'}))")
    out = subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).resolve().parents[2], capture_output=True,
                         text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().splitlines()[-1] == 'False False resource:task-pool-plan:1:r'
