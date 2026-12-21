from types import SimpleNamespace

import pytest
from filelock import FileLock
from sqlmodel import Session, create_engine

from backend import db
from backend.core.video import subtitle_services as services
from backend.models import AppSetting
from backend.services import subtitle_daemon as daemon


@pytest.fixture
def local_runtime(tmp_path, monkeypatch):
    engine = create_engine(f'sqlite:///{tmp_path / "settings.sqlite"}')
    AppSetting.__table__.create(engine)
    monkeypatch.setattr(db, 'engine', engine)
    monkeypatch.setattr(services, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(services, 'codeyun_temp_root', lambda *args: tmp_path)
    yield engine
    engine.dispose()


def test_catalog_exposes_services_instead_of_jobs(local_runtime, monkeypatch):
    from backend.core.jobs import scheduler
    from backend.core.jobs.local_runtime import list_local_job_specs
    from backend.core.runtime import management

    monkeypatch.setattr(services, 'read_independent_services', lambda: [])
    keys = services.SUBTITLE_SERVICES.keys()
    assert not keys & {spec.key for spec in scheduler.BACKGROUND_TASK_SPECS}
    assert not keys & {spec['job_type'] for spec in list_local_job_specs()}
    for service in services.SUBTITLE_SERVICES.values():
        item = management._serialize_subtitle_service_item(service)
        assert item['kind'] == 'service'
        assert item['next_run_at'] is None
        assert item['actions'] == ['trigger', 'stop', 'logs']
        assert item['enabled'] is service.default_enabled


def test_recover_old_switch_and_respect_persisted_stop(local_runtime, monkeypatch):
    with Session(local_runtime) as session:
        session.add(AppSetting(key='background_task.chan_transcription.enabled', value={'enabled': True}))
        session.add(AppSetting(key='background_task.video_study_ocr.deleted', value={'deleted': True}))
        session.commit()
    processes = []
    monkeypatch.setattr(services, 'read_independent_services', lambda: processes.copy())

    def launch(command, *, service_key, **kwargs):
        assert command[-2:] == [services.DAEMON_MODULE, service_key]
        processes.append({'service_key': service_key, 'pid': 123})
        return SimpleNamespace(pid=123)

    monkeypatch.setattr(services, 'popen_independent_service', launch)
    assert services.ensure_subtitle_services()['chan_transcription']['status'] == 'started'
    assert services.ensure_subtitle_services()['chan_transcription']['status'] == 'already_running'
    assert services.ensure_subtitle_services()['video_study_ocr']['status'] == 'disabled'
    assert len(processes) == 1
    assert services.stop_subtitle_service(services.CHAN_TRANSCRIPTION)['status'] == 'stopping'
    processes.clear()
    assert services.ensure_subtitle_services()['chan_transcription']['status'] == 'disabled'
    assert not processes
    assert services.start_subtitle_service(services.CHAN_TRANSCRIPTION)['status'] == 'started'


def test_slices_yield_to_other_service_and_finish_legacy_worker(local_runtime, monkeypatch):
    monkeypatch.setattr(daemon, 'find_active_local_job_run', lambda *keys: object())
    monkeypatch.setattr(daemon, 'run_video_study_ocr_slice', lambda **kwargs: {'status': 'yielded'})
    with FileLock(str(services.subtitle_service_root() / 'idle-media.lock')):
        deferred = daemon.run_slice(services.VIDEO_STUDY_OCR, should_stop=lambda: False)
        assert deferred['reason'] == 'other-subtitle-service' and deferred['next_delay'] == 5.0
    deferred = daemon.run_slice(services.VIDEO_STUDY_OCR, should_stop=lambda: False)
    assert deferred['reason'] == 'previous-job-finishing' and deferred['next_delay'] == 5.0
    monkeypatch.setattr(daemon, 'find_active_local_job_run', lambda *keys: None)
    assert daemon.run_slice(services.VIDEO_STUDY_OCR, should_stop=lambda: False)['status'] == 'yielded'
    with FileLock(str(services.subtitle_service_root() / 'idle-media.lock'), timeout=0):
        pass


@pytest.mark.parametrize('service', services.SUBTITLE_SERVICES.values())
def test_service_owns_its_timer_and_observes_stop(service, monkeypatch):
    now = 0
    started = []

    def sleep(seconds):
        nonlocal now
        now += seconds

    def slice_work(spec, *, should_stop):
        assert spec == service
        assert not should_stop()
        started.append(now)
        return {'status': 'deferred'}

    monkeypatch.setattr(daemon, 'time', SimpleNamespace(monotonic=lambda: now, sleep=sleep))
    monkeypatch.setattr(daemon, 'subtitle_service_enabled', lambda spec: len(started) < 2)
    monkeypatch.setattr(daemon, 'run_slice', slice_work)
    daemon.run_service(service)
    assert started == [0, service.interval_seconds]


def test_service_shortens_timer_for_active_priority_slice(monkeypatch):
    service = services.VIDEO_STUDY_OCR
    now = 0
    started = []

    def sleep(seconds):
        nonlocal now
        now += seconds

    def slice_work(spec, *, should_stop):
        started.append(now)
        return {'status': 'yielded', 'next_delay': 2}

    monkeypatch.setattr(daemon, 'time', SimpleNamespace(monotonic=lambda: now, sleep=sleep))
    monkeypatch.setattr(daemon, 'subtitle_service_enabled', lambda spec: len(started) < 2)
    monkeypatch.setattr(daemon, 'run_slice', slice_work)
    daemon.run_service(service)
    assert started == [0, 2]


def test_service_survives_slice_exception_before_result(monkeypatch):
    service = services.VIDEO_STUDY_OCR
    calls = []
    now = 0

    def sleep(seconds):
        nonlocal now
        now += seconds

    def slice_work(spec, *, should_stop):
        calls.append(1)
        raise RuntimeError('slice failed')

    monkeypatch.setattr(daemon, 'time', SimpleNamespace(monotonic=lambda: now, sleep=sleep))
    monkeypatch.setattr(daemon, 'subtitle_service_enabled', lambda spec: len(calls) < 2)
    monkeypatch.setattr(daemon, 'run_slice', slice_work)
    daemon.run_service(service)
    assert len(calls) == 2


def test_service_exits_when_worker_code_changes(monkeypatch):
    service = services.VIDEO_STUDY_OCR
    now = 0
    calls = []
    signatures = iter(('code-a', 'code-b'))

    def sleep(seconds):
        nonlocal now
        now += seconds

    def slice_work(spec, *, should_stop):
        calls.append(now)
        return {'status': 'deferred'}

    monkeypatch.setattr(daemon, 'time', SimpleNamespace(monotonic=lambda: now, sleep=sleep))
    monkeypatch.setattr(daemon, 'subtitle_service_enabled', lambda spec: True)
    monkeypatch.setattr(daemon, 'subtitle_worker_code_signature', lambda: next(signatures))
    monkeypatch.setattr(daemon, 'run_slice', slice_work)
    daemon.run_service(service)
    assert calls == [0]
