"""Coordinator tick and supervisor loop: structured owners, order, isolation, capacity, outbox, loop."""
import asyncio
import threading
import time

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.core.task_pool import coordinator, store, supervisor
from backend.models import TaskPlannerSetting, TaskPoolEvent, TaskPoolItem, TaskPoolLock, User

NOW = 1_000_000.0


@pytest.fixture
def engine(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'pool.db').as_posix()}", connect_args={'check_same_thread': False})
    SQLModel.metadata.create_all(engine, tables=[User.__table__, *(m.__table__ for m in store.TABLES)])
    with Session(engine) as session:
        session.add(User(id=1, username='admin', hashed_password='x', is_active=True, is_superuser=True))
        session.add(User(id=2, username='plain', hashed_password='x', is_active=True))
        session.add(User(id=3, username='other', hashed_password='x', is_active=True, is_superuser=True))
        session.commit()
    yield engine
    engine.dispose()


def add_task(engine, owner_id=1, **fields):
    with Session(engine) as session:
        task = TaskPoolItem(owner_id=owner_id, kind='submission', title='t', workspace='/repo', **fields)
        task.root_id = task.id
        session.add(task)
        session.commit()
        return task.id


def add_event(engine, owner_id, kind='submitted'):
    with Session(engine) as session:
        event = store.add_event(session, owner_id, '', kind)
        session.commit()
        return event.id


def pending_ids(engine):
    with Session(engine) as session:
        return {e.id for e in store.pending_events(session)}


class Fake:
    """Records ``(owner, step)`` calls; ``claims`` per owner are handed out by claim_next."""

    def __init__(self, claims=None, fail=None):
        self.calls, self.claims, self.fail, self.launched = [], dict(claims or {}), fail or {}, []

    def _step(self, name, owner_id):
        self.calls.append((owner_id, name))
        if self.fail.get((owner_id, name)):
            raise self.fail[(owner_id, name)]

    def providers(self):
        def simple(name):
            return lambda owner_id, **kw: self._step(name, owner_id)

        def readiness(db_engine, owner_id, **kw):
            self._step('reconcile_readiness', owner_id)

        def claim_next(db_engine, owner_id, *, max_parallel, **kw):
            self._step('claim_next', owner_id)
            self.max_parallel = max_parallel
            queue = self.claims.get(owner_id, [])
            return queue.pop(0) if queue else None

        def start_attempt_job(claim, owner_id, **kw):
            self._step('start_attempt_job', owner_id)
            self.launched.append(claim['taskId'])
            return {'status': 'launched', 'taskId': claim['taskId'], 'jobId': 'j'}

        def start_plan(owner_id, **kw):
            self._step('start_plan', owner_id)
            return None

        return {'reconcile_planner': simple('reconcile_planner'), 'reconcile_attempts': simple('reconcile_attempts'),
                'flush_answers': simple('flush_answers'), 'reconcile_readiness': readiness,
                'claim_next': claim_next, 'start_attempt_job': start_attempt_job, 'start_plan': start_plan}


def run_tick(engine, fake):
    return coordinator.tick(db_engine=engine, now=NOW, providers=fake.providers())


def test_order_and_missed_outbox_still_finds_structured_work(engine):
    add_task(engine, state='planning')  # No event at all: a missed wake.
    fake = Fake(claims={1: [{'taskId': 'x', 'attempt': 1, 'nonce': 'n', 'mode': 'fresh'}]})
    counts = run_tick(engine, fake)
    assert [step for owner, step in fake.calls] == [
        'reconcile_planner', 'reconcile_attempts', 'flush_answers', 'reconcile_readiness',
        'claim_next', 'start_attempt_job', 'claim_next', 'start_plan']
    assert counts == {'owners': 1, 'errors': 0, 'claimed': 1, 'launched': 1, 'relaunched': 0, 'plans': 0, 'events': 0}


def test_owner_discovery_includes_terminal_lock_holders_answers_and_planner_runs(engine):
    held = add_task(engine, owner_id=3, state='completed')
    with Session(engine) as session:
        session.add(TaskPoolLock(resource_key='workspace:/repo', task_id=held))
        session.add(TaskPlannerSetting(owner_id=2, planner_run={'id': 'r', 'state': 'queued'}))
        session.add(TaskPlannerSetting(owner_id=5, planner_run={'id': 'old', 'state': 'applied'}))
        session.commit()
    add_task(engine, owner_id=4, state='completed', answer_state='pending')
    add_task(engine, owner_id=6, state='completed', answer_state='written')
    with Session(engine) as session:
        assert coordinator.candidate_owners(session) == {2, 3, 4}


def test_inactive_owner_gets_only_conservative_monitors(engine):
    add_task(engine, owner_id=2, state='ready')
    fake = Fake(claims={2: [{'taskId': 'x', 'attempt': 1, 'nonce': 'n', 'mode': 'fresh'}]})
    run_tick(engine, fake)
    assert fake.calls == [(2, 'reconcile_planner'), (2, 'reconcile_attempts')] and fake.launched == []


def test_one_owner_failure_does_not_starve_others_and_keeps_its_events(engine):
    add_task(engine, owner_id=1, state='planning')
    add_task(engine, owner_id=3, state='planning')
    failed, ok = add_event(engine, 1), add_event(engine, 3)
    fake = Fake(fail={(1, 'reconcile_readiness'): RuntimeError('token=SECRET')})
    counts = run_tick(engine, fake)
    assert counts['errors'] == 1 and counts['events'] == 1
    assert (3, 'start_plan') in fake.calls and (1, 'start_plan') not in fake.calls
    assert pending_ids(engine) == {failed} and ok not in pending_ids(engine)


def test_events_created_during_the_pass_stay_pending(engine):
    add_task(engine, state='planning')
    initial = add_event(engine, 1)
    fake = Fake()
    created = []
    providers = fake.providers()
    providers['start_plan'] = lambda owner_id, **kw: created.append(add_event(engine, owner_id, 'planner_preparing'))
    coordinator.tick(db_engine=engine, now=NOW, providers=providers)
    assert pending_ids(engine) == set(created) and initial not in pending_ids(engine)


def test_capacity_is_bounded_and_clamped(engine):
    add_task(engine, state='ready')
    claims = [{'taskId': f't{i}', 'attempt': 1, 'nonce': 'n', 'mode': 'fresh'} for i in range(20)]
    for stored, expected in ((3, 3), (99, 8), (0, 2)):
        with Session(engine) as session:
            row = store.get_settings_row(session, 1)
            row.max_parallel = stored
            session.add(row)
            session.commit()
        fake = Fake(claims={1: list(claims)})
        run_tick(engine, fake)
        assert len(fake.launched) == expected and fake.max_parallel == expected


def test_committed_claim_without_job_is_relaunched_through_the_fence(engine):
    add_task(engine, state='running', attempt_count=2, session_json={'nonce': 'abc', 'mode': 'resume', 'jobId': ''})
    add_task(engine, state='running', attempt_count=1, session_json={'nonce': 'n2', 'jobId': 'has-job'})
    add_task(engine, state='running', attempt_count=1, session_json={'nonce': 'n3', 'cancelRequestedAt': NOW})
    fake = Fake()
    counts = run_tick(engine, fake)
    assert len(fake.launched) == 1 and counts['relaunched'] == 1
    with Session(engine) as session:
        task = session.get(TaskPoolItem, fake.launched[0])
        assert task.session_json['nonce'] == 'abc'


def test_supervisor_loop_wakes_does_not_block_and_cancels():
    ticks, beats = [], []

    def slow_tick():
        ticks.append(time.monotonic())
        time.sleep(0.2)  # Blocking work runs in a thread, not on the event loop.

    async def main():
        loop_task = asyncio.create_task(supervisor.supervisor_loop(tick=slow_tick, interval=30))

        async def heartbeat():
            for _ in range(10):
                beats.append(time.monotonic())
                await asyncio.sleep(0.02)

        await heartbeat()
        await asyncio.sleep(0.3)
        supervisor.wake()
        for _ in range(100):
            if len(ticks) >= 2:
                break
            await asyncio.sleep(0.02)
        loop_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await loop_task

    asyncio.run(main())
    assert len(ticks) == 2  # The first tick, then exactly one woken tick (interval is 30s).
    assert len(beats) == 10 and beats[-1] - beats[0] < 0.6
    supervisor.WAKE.set()  # Release the cancelled waiter thread.


def test_supervisor_loop_survives_tick_errors():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError('boom')

    async def main():
        task = asyncio.create_task(supervisor.supervisor_loop(tick=flaky, interval=0.05))
        while len(calls) < 3:
            await asyncio.sleep(0.02)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert len(calls) >= 3
