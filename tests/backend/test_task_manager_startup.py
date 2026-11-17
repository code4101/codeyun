import datetime
import time
from types import SimpleNamespace

from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, text

from backend.core.services import task_runtime as task_manager_module
from backend.core.devices.device import TaskStatus
from backend.migrations.manager import (
    run_startup_schema_repairs,
    v55_migrate_documentasset_primary_key_to_numeric,
)
from backend.models import Task
from tests.task_manager_schedule_assertions import assert_schedule_next_run_synced


class _RecordingScheduler:
    timezone = None

    def __init__(self, existing_jobs=None):
        self.existing_jobs = set(existing_jobs or [])
        self.added_jobs = []
        self.removed_job_ids = []

    def get_job(self, task_id):
        return object() if task_id in self.existing_jobs else None

    def add_job(self, func, trigger, **kwargs):
        self.added_jobs.append({"func": func, "trigger": trigger, "kwargs": kwargs})

    def remove_job(self, task_id):
        self.removed_job_ids.append(task_id)
        self.existing_jobs.discard(task_id)

    def shutdown(self, wait=False):
        return None


def test_task_manager_constructor_defers_database_work(monkeypatch):
    calls = []

    def fake_scan(self, restore_timeouts=False):
        calls.append(("scan", restore_timeouts))

    def fake_load(self):
        calls.append(("load",))

    monkeypatch.setattr(task_manager_module.TaskManager, "scan_running_tasks", fake_scan)
    monkeypatch.setattr(task_manager_module.TaskManager, "load_schedules", fake_load)

    manager = task_manager_module.TaskManager()
    try:
        assert calls == []

        manager.initialize_runtime_state(restore_timeouts=True)
        assert calls == [("scan", True), ("load",)]

        manager.initialize_runtime_state(restore_timeouts=True)
        assert calls == [("scan", True), ("load",)]
    finally:
        manager.scheduler.shutdown(wait=False)


def test_task_manager_schedule_jobs_allow_startup_misfire_grace(engine, monkeypatch):
    monkeypatch.setattr(task_manager_module, "engine", engine)
    calls = []

    class FakeScheduler:
        def get_job(self, task_id):
            return None

        def add_job(self, func, trigger, **kwargs):
            calls.append(kwargs)

    manager = task_manager_module.TaskManager()
    try:
        manager.scheduler.shutdown(wait=False)
        manager.scheduler = FakeScheduler()

        manager.update_schedule("task-1", "20,50 * * * *")

        assert calls
        assert calls[0]["misfire_grace_time"] == task_manager_module.SCHEDULED_TASK_MISFIRE_GRACE_SECONDS
        assert calls[0]["coalesce"] is True
        assert calls[0]["max_instances"] == 1
    finally:
        if hasattr(manager.scheduler, "shutdown"):
            manager.scheduler.shutdown(wait=False)


def test_task_manager_missing_task_update_schedule_installs_cron_job(engine, monkeypatch):
    scheduler = _RecordingScheduler()
    manager = task_manager_module.TaskManager()
    try:
        manager.scheduler.shutdown(wait=False)
        manager.scheduler = scheduler
        monkeypatch.setattr(task_manager_module, "engine", engine)

        manager.update_schedule("missing-cron", "20,50 * * * *")

        assert scheduler.added_jobs
        assert scheduler.added_jobs[0]["kwargs"]["id"] == "missing-cron"
        assert scheduler.added_jobs[0]["kwargs"]["misfire_grace_time"] == (
            task_manager_module.SCHEDULED_TASK_MISFIRE_GRACE_SECONDS
        )
        assert scheduler.removed_job_ids == []
    finally:
        manager.scheduler.shutdown(wait=False)


def test_task_manager_missing_task_update_schedule_installs_policy_job(engine, monkeypatch):
    scheduler = _RecordingScheduler()
    manager = task_manager_module.TaskManager()
    try:
        manager.scheduler.shutdown(wait=False)
        manager.scheduler = scheduler
        monkeypatch.setattr(task_manager_module, "engine", engine)

        manager.update_schedule(
            "missing-policy",
            schedule_policy={
                "enabled": True,
                "trigger": {"type": "daily", "time": "00:05"},
                "action": {"type": "enqueue"},
            },
        )

        assert scheduler.added_jobs
        assert scheduler.added_jobs[0]["kwargs"]["id"] == "missing-policy"
        assert scheduler.removed_job_ids == []
    finally:
        manager.scheduler.shutdown(wait=False)


def test_task_manager_missing_task_update_schedule_clears_existing_job(engine, monkeypatch):
    scheduler = _RecordingScheduler(existing_jobs={"missing-clear"})
    manager = task_manager_module.TaskManager()
    try:
        manager.scheduler.shutdown(wait=False)
        manager.scheduler = scheduler
        monkeypatch.setattr(task_manager_module, "engine", engine)

        manager.update_schedule("missing-clear")

        assert scheduler.added_jobs == []
        assert scheduler.removed_job_ids == ["missing-clear"]
    finally:
        manager.scheduler.shutdown(wait=False)


def test_task_status_projection_names_schedule_status():
    task = Task(
        id="task-schedule-projection",
        name="schedule-projection",
        command="python job.py",
        device_id="local-device",
        runtime_kind="job",
        schedule_policy={
            "enabled": True,
            "trigger": {"type": "daily", "time": "00:00"},
            "action": {"type": "enqueue"},
        },
        next_run_at="2099-05-10T06:00:00",
        created_at=time.time(),
    )
    status = TaskStatus(id=task.id, running=False)

    payload = task_manager_module._task_status_projection(task, status)

    assert payload["next_run_at"] == "2099-05-10T06:00:00"
    assert payload["schedule_status"] == {
        "next_run_at": "2099-05-10T06:00:00",
        "configured": True,
    }
    assert payload["status"]["running"] is False


def test_task_manager_preserves_explicit_next_run_at(engine, session, monkeypatch):
    task = Task(
        id="task-next-run",
        name="next-run",
        command="python job.py",
        device_id="local-device",
        runtime_kind="job",
        schedule_policy={
            "enabled": True,
            "trigger": {"type": "daily", "time": "00:00"},
            "action": {"type": "enqueue"},
        },
        next_run_at="2099-05-10T06:00:00",
        created_at=time.time(),
    )
    session.add(task)
    session.commit()

    calls = []

    class FakeScheduler:
        def get_job(self, task_id):
            return None

        def add_job(self, func, trigger, **kwargs):
            calls.append({"trigger": trigger, "kwargs": kwargs})

    manager = task_manager_module.TaskManager()
    try:
        manager.scheduler.shutdown(wait=False)
        manager.scheduler = FakeScheduler()
        monkeypatch.setattr(task_manager_module, "engine", engine)

        manager.update_schedule(task.id)

        session.expire_all()
        refreshed = session.get(Task, task.id)
        assert refreshed.next_run_at == "2099-05-10T06:00:00"
        assert calls
        assert calls[0]["kwargs"]["id"] == task.id
    finally:
        if hasattr(manager.scheduler, "shutdown"):
            manager.scheduler.shutdown(wait=False)


def test_task_manager_advances_stale_next_run_at_on_schedule_restore(engine, session, monkeypatch):
    task = Task(
        id="task-stale-next-run",
        name="stale-next-run",
        command="python job.py",
        device_id="local-device",
        runtime_kind="job",
        schedule="0 * * * *",
        schedule_state={"next_trigger_at": "2026-06-03T22:00:00+08:00"},
        next_run_at="2026-06-03T22:00:00+08:00",
        created_at=time.time(),
    )
    session.add(task)
    session.commit()

    calls = []
    real_datetime = datetime.datetime

    class FrozenDateTime(real_datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is not None:
                return real_datetime(2026, 6, 4, 19, 35, tzinfo=tz)
            return real_datetime(2026, 6, 4, 19, 35)

        @classmethod
        def fromisoformat(cls, date_string):
            return real_datetime.fromisoformat(date_string)

    class FakeScheduler:
        def get_job(self, task_id):
            return None

        def add_job(self, func, trigger, **kwargs):
            calls.append({"trigger": trigger, "kwargs": kwargs})

    manager = task_manager_module.TaskManager()
    try:
        manager.scheduler.shutdown(wait=False)
        manager.scheduler = FakeScheduler()
        monkeypatch.setattr(task_manager_module, "engine", engine)
        monkeypatch.setattr(task_manager_module.dt, "datetime", FrozenDateTime)

        manager.update_schedule(task.id)

        session.expire_all()
        refreshed = session.get(Task, task.id)
        assert_schedule_next_run_synced(refreshed, "2026-06-04T20:00:00+08:00")
        assert calls and calls[0]["kwargs"]["id"] == task.id
    finally:
        if hasattr(manager.scheduler, "shutdown"):
            manager.scheduler.shutdown(wait=False)


def test_task_manager_scheduled_result_can_override_next_run_at(engine, session, monkeypatch):
    task = Task(
        id="task-result-next-run",
        name="result-next-run",
        command="python job.py",
        device_id="local-device",
        runtime_kind="job",
        schedule_policy={
            "enabled": True,
            "trigger": {"type": "weekly", "weekdays": [5], "time": "06:00"},
            "action": {"type": "enqueue"},
        },
        next_run_at="2026-05-22T06:00:00",
        created_at=time.time(),
    )
    session.add(task)
    session.commit()

    calls = []

    class FakeScheduler:
        def get_job(self, task_id):
            return None

        def add_job(self, func, trigger, **kwargs):
            calls.append(kwargs)

    manager = task_manager_module.TaskManager()
    try:
        manager.scheduler.shutdown(wait=False)
        manager.scheduler = FakeScheduler()
        monkeypatch.setattr(task_manager_module, "engine", engine)

        manager._finish_scheduled_task(
            task.id,
            task_manager_module.RESULT_SUCCESS,
            next_run_at="2026-05-22T08:00:00",
        )

        session.expire_all()
        refreshed = session.get(Task, task.id)
        assert_schedule_next_run_synced(refreshed, "2026-05-22T08:00:00")
        assert calls and calls[0]["id"] == task.id
    finally:
        if hasattr(manager.scheduler, "shutdown"):
            manager.scheduler.shutdown(wait=False)


def test_startup_schema_repairs_add_runtime_columns_to_legacy_task_table():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE task (
                id VARCHAR NOT NULL PRIMARY KEY,
                name VARCHAR NOT NULL,
                command VARCHAR NOT NULL,
                cwd VARCHAR,
                description VARCHAR,
                device_id VARCHAR NOT NULL,
                schedule VARCHAR,
                timeout INTEGER,
                "order" INTEGER,
                created_at FLOAT NOT NULL
            )
            """
        )
        conn.exec_driver_sql("CREATE TABLE system_version (version INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("INSERT INTO system_version (version) VALUES (61)")

    run_startup_schema_repairs(engine)

    with Session(engine) as session:
        columns = {row[1] for row in session.exec(text("PRAGMA table_info(task)")).all()}
        indexes = {row[1] for row in session.exec(text("PRAGMA index_list(task)")).all()}

    assert {"runtime_kind", "schedule_policy", "schedule_state", "next_run_at"} <= columns
    assert "ix_task_runtime_kind" in indexes
    assert "ix_task_next_run_at" in indexes


def test_task_manager_deep_scans_missing_services_only(engine, session, monkeypatch):
    service = Task(
        id="service-api",
        name="api-service",
        command="python api_service.py",
        device_id="local-device",
        runtime_kind="service",
        created_at=time.time(),
    )
    job = Task(
        id="job-weekly",
        name="weekly",
        command="python weekly.py",
        device_id="local-device",
        runtime_kind="job",
        created_at=time.time(),
    )
    session.add(service)
    session.add(job)
    session.commit()

    class FakeDevice:
        def __init__(self):
            self.calls = []
            self.running = set()

        def scan_running_tasks(self, tasks, *, deep_scan=False):
            ids = [task.id for task in tasks]
            self.calls.append((ids, deep_scan))
            if deep_scan:
                self.running.update(ids)

        def get_task_status(self, task_id):
            return SimpleNamespace(running=task_id in self.running)

    fake_device = FakeDevice()
    manager = task_manager_module.TaskManager()
    try:
        monkeypatch.setattr(task_manager_module, "engine", engine)
        monkeypatch.setattr(manager, "_get_local_device_id", lambda: "local-device")
        monkeypatch.setattr(task_manager_module.device_manager, "get_device", lambda device_id: fake_device)

        manager.scan_running_tasks()

        assert fake_device.calls == [
            (["service-api"], False),
            (["service-api"], True),
        ]
    finally:
        manager.scheduler.shutdown(wait=False)


def test_task_manager_scan_skips_legacy_codeyun_command(engine, session, monkeypatch):
    legacy = Task(
        id="legacy-codeyun-command",
        name="codeyun",
        command="uv run dev.py",
        device_id="local-device",
        runtime_kind="service",
        created_at=time.time(),
    )
    normal = Task(
        id="normal-service",
        name="capture",
        command="python capture.py",
        device_id="local-device",
        runtime_kind="service",
        created_at=time.time(),
    )
    session.add(legacy)
    session.add(normal)
    session.commit()

    class FakeDevice:
        def __init__(self):
            self.calls = []

        def scan_running_tasks(self, tasks, *, deep_scan=False):
            self.calls.append(([task.id for task in tasks], deep_scan))

        def get_task_status(self, task_id):
            return SimpleNamespace(running=False)

    fake_device = FakeDevice()
    manager = task_manager_module.TaskManager()
    try:
        monkeypatch.setattr(task_manager_module, "engine", engine)
        monkeypatch.setattr(manager, "_get_local_device_id", lambda: "local-device")
        monkeypatch.setattr(task_manager_module.device_manager, "get_device", lambda device_id: fake_device)

        manager.scan_running_tasks()

        assert fake_device.calls == [
            (["normal-service"], False),
            (["normal-service"], True),
        ]
    finally:
        manager.scheduler.shutdown(wait=False)


def test_documentasset_numeric_migration_drops_stale_readable_views():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE documentasset (
                id VARCHAR NOT NULL PRIMARY KEY,
                user_id INTEGER NOT NULL,
                title VARCHAR NOT NULL,
                original_filename VARCHAR NOT NULL,
                media_type VARCHAR NOT NULL,
                file_ext VARCHAR NOT NULL,
                size_bytes INTEGER NOT NULL,
                sha256 VARCHAR NOT NULL,
                source_char_count INTEGER NOT NULL,
                status VARCHAR NOT NULL,
                latest_run_id VARCHAR,
                latest_summary VARCHAR NOT NULL,
                latest_query_at FLOAT,
                run_count INTEGER NOT NULL,
                created_at FLOAT NOT NULL,
                updated_at FLOAT NOT NULL
            )
            """
        )
        conn.exec_driver_sql(
            """
            INSERT INTO documentasset (
                id, user_id, title, original_filename, media_type, file_ext,
                size_bytes, sha256, source_char_count, status, latest_summary,
                run_count, created_at, updated_at
            )
            VALUES (
                'legacy-doc', 1, 'Doc', 'doc.txt', 'text/plain', '.txt',
                12, 'sha', 12, 'uploaded', '', 0, 1000, 1000
            )
            """
        )
        conn.exec_driver_sql("CREATE VIEW attendancerun_readable AS SELECT * FROM attendancerun")

    with Session(engine) as session:
        v55_migrate_documentasset_primary_key_to_numeric(session)

    with Session(engine) as session:
        view = session.exec(
            text("SELECT name FROM sqlite_master WHERE type = 'view' AND name = 'attendancerun_readable'")
        ).first()
        id_column = next(row for row in session.exec(text("PRAGMA table_info(documentasset)")).all() if row[1] == "id")
        row = session.exec(text("SELECT id, legacy_id FROM documentasset")).one()

    assert view is None
    assert str(id_column[2]).upper().startswith("INTEGER")
    assert row == (1, "legacy-doc")
