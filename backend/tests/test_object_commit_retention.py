"""Commit log retention: old commits pruned, protected ones kept, the floor follows the prune line."""
from sqlmodel import SQLModel, Session, create_engine

from backend.core.collaboration.objects import ObjectCommit, ObjectHead, prune_commits, retained_floor


def seeded(count=10, old_before=8):
    engine = create_engine('sqlite://')
    SQLModel.metadata.create_all(engine, tables=[ObjectHead.__table__, ObjectCommit.__table__])
    session = Session(engine)
    session.add(ObjectHead(resource_id=1, revision=count))
    for revision in range(1, count + 1):
        mutation = 'doc-ref-x' if revision == 3 else f'm{revision}'
        session.add(ObjectCommit(resource_id=1, mutation_id=mutation, revision=revision, user_id=1,
                                 created_at=0.0 if revision <= old_before else 9e9, changes=[]))
    session.commit()
    return session


def test_prune_keeps_latest_young_and_protected_commits():
    session = seeded()
    assert retained_floor(session, 1, 'doc-ref-') == 0
    removed = prune_commits(session, 1, keep=4, seconds=60, protected_prefix='doc-ref-', now=1000.0)
    left = sorted(row.revision for row in session.query(ObjectCommit).all())
    assert removed == 5 and left == [3, 7, 8, 9, 10], 'revisions <= 6 and old go, except the reference commit'
    assert retained_floor(session, 1, 'doc-ref-') == 6, 'clients at or before 6 resume from a snapshot'


def test_young_commits_survive_even_beyond_keep():
    session = seeded(old_before=2)
    prune_commits(session, 1, keep=4, seconds=60, protected_prefix='doc-ref-', now=1000.0)
    assert sorted(row.revision for row in session.query(ObjectCommit).all()) == [3, 4, 5, 6, 7, 8, 9, 10]
    assert retained_floor(session, 1, 'doc-ref-') == 3


def test_short_logs_are_untouched():
    session = seeded(count=3)
    assert prune_commits(session, 1, keep=4, seconds=0, now=1e10) == 0


def test_retention_runs_as_a_visible_daily_background_task():
    from backend.core.jobs import scheduler
    import backend.core.jobs.local_handlers  # noqa: F401 (registers handlers)
    from backend.core.jobs.local_runtime import _JOB_SPECS
    spec = next(item for item in scheduler.BACKGROUND_TASK_SPECS if item.key == scheduler.OBJECT_COMMIT_RETENTION_TASK_KEY)
    assert spec.default_visible and scheduler.OBJECT_COMMIT_RETENTION_TASK_KEY in scheduler.DEFAULT_ENABLED_TASK_KEYS
    assert scheduler._default_background_task_schedule_policy(spec.key) is not None
    assert 'collaboration.commit-retention' in _JOB_SPECS
