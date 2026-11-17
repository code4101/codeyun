"""Real SQLite writer contention, without copying the production database."""
from __future__ import annotations

from contextlib import contextmanager

import pytest
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, create_engine, select

from backend.core.ai import auto_git_commit
from backend.models import AutoGitCommitRun


@contextmanager
def database(path):
    engine = create_engine(f'sqlite:///{path.as_posix()}', connect_args={'timeout':0})
    AutoGitCommitRun.__table__.create(engine)
    try:
        yield engine
    finally:
        engine.dispose()


def test_writer_contention_recovers_as_exactly_one_run(tmp_path, monkeypatch):
    with database(tmp_path/'contention.db') as engine, engine.connect() as writer:
        writer.exec_driver_sql('BEGIN IMMEDIATE')
        waits = []
        def release(delay):
            waits.append(delay)
            writer.rollback()
        monkeypatch.setattr(auto_git_commit.time, 'sleep', release)
        with Session(engine) as session:
            run = auto_git_commit.create_auto_git_commit_run(session, trigger_reason='test', enqueue=False)
            rows = session.exec(select(AutoGitCommitRun)).all()
            assert [row.id for row in rows] == [run.id]
            assert run.status == 'pending'
        assert waits == [0.2]


def test_persistent_lock_is_bounded_and_leaves_session_usable(tmp_path, monkeypatch):
    with database(tmp_path/'locked.db') as engine, engine.connect() as writer:
        writer.exec_driver_sql('BEGIN IMMEDIATE')
        waits = []
        monkeypatch.setattr(auto_git_commit.time, 'sleep', waits.append)
        with Session(engine) as session:
            with pytest.raises(OperationalError, match='locked'):
                auto_git_commit.create_auto_git_commit_run(session, enqueue=False)
            assert waits == [0.2,0.4]
            assert not session.new
            writer.rollback()
            assert session.exec(select(AutoGitCommitRun)).all() == []


def test_other_sql_errors_are_not_retried(tmp_path, monkeypatch):
    engine = create_engine(f'sqlite:///{(tmp_path/"missing.db").as_posix()}')
    waits = []
    monkeypatch.setattr(auto_git_commit.time, 'sleep', waits.append)
    try:
        with Session(engine) as session:
            with pytest.raises(OperationalError, match='no such table'):
                auto_git_commit.create_auto_git_commit_run(session, enqueue=False)
            assert waits == []
    finally:
        engine.dispose()
