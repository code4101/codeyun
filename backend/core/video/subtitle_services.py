"""Lifecycle for the two independent, periodic video subtitle services."""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from filelock import FileLock
from sqlmodel import Session

from backend.core.services.launcher import python_module_service_command
from backend.core.services.ownership import popen_independent_service, read_independent_services
from backend.core.settings import ROOT_DIR, get_settings
from backend.core.temp_paths import codeyun_temp_root
from backend.models import AppSetting

logger = logging.getLogger(__name__)
DAEMON_MODULE = 'backend.services.subtitle_daemon'
WORKER_SOURCE_FILES = (
    'backend/services/subtitle_daemon.py',
    'backend/core/video/subtitle_services.py',
    'backend/core/video/activity.py',
    'backend/core/video/chan_transcription.py',
    'backend/core/video/imports.py',
    'backend/core/video/ocr.py',
    'backend/core/video/ocr_jobs.py',
    'backend/core/video/segmentation.py',
    'backend/core/video/study.py',
    'backend/core/video/timing.py',
    'backend/core/video/punctuation.py',
    'backend/core/video/bilibili_import.py',
)


@dataclass(frozen=True)
class SubtitleService:
    key: str
    title: str
    description: str
    interval_seconds: int
    default_enabled: bool = False

    @property
    def log_path(self) -> Path:
        return codeyun_temp_root('subtitle-services') / f'{self.key}.log'


CHAN_TRANSCRIPTION = SubtitleService(
    'chan_transcription', '禅课闲时字幕补齐',
    '空闲时识别禅课语音，每 120 秒音频保存一个检查点。', 60,
)
VIDEO_STUDY_OCR = SubtitleService(
    'video_study_ocr', '闲时画面字幕校正',
    '空闲时分批识别视频画面字幕，有底稿时校正，无底稿时保存画面证据。', 120,
    default_enabled=True,
)
SUBTITLE_SERVICES = {service.key: service for service in (CHAN_TRANSCRIPTION, VIDEO_STUDY_OCR)}


def subtitle_worker_code_signature() -> str:
    """Fingerprint the code an independent subtitle worker has loaded."""
    digest = sha256()
    for relative in WORKER_SOURCE_FILES:
        digest.update(relative.encode('utf-8'))
        digest.update(b'\0')
        try:
            digest.update((ROOT_DIR / relative).read_bytes())
        except OSError:
            pass
        digest.update(b'\0')
    return digest.hexdigest()[:16]


def subtitle_service_root() -> Path:
    path = get_settings().data_dir / 'subtitle-services'
    path.mkdir(parents=True, exist_ok=True)
    return path


def _setting_key(service: SubtitleService) -> str:
    return f'subtitle_service.{service.key}.enabled'


def subtitle_service_enabled(service: SubtitleService) -> bool:
    """Carry forward the old job's switch until the service is explicitly managed."""
    from backend.db import engine

    with Session(engine) as session:
        row = session.get(AppSetting, _setting_key(service))
        if row is not None:
            return bool(row.value.get('enabled'))
        deleted = session.get(AppSetting, f'background_task.{service.key}.deleted')
        if deleted and deleted.value.get('deleted'):
            return False
        legacy = session.get(AppSetting, f'background_task.{service.key}.enabled')
        return bool(legacy.value.get('enabled')) if legacy else service.default_enabled


def _set_enabled(service: SubtitleService, enabled: bool) -> None:
    from backend.db import engine

    with Session(engine) as session:
        key = _setting_key(service)
        row = session.get(AppSetting, key) or AppSetting(key=key)
        row.value = {'enabled': enabled}
        row.updated_at = time.time()
        session.add(row)
        session.commit()


def subtitle_service_status(service: SubtitleService) -> dict:
    pids = [row['pid'] for row in read_independent_services() if row['service_key'] == service.key]
    enabled = subtitle_service_enabled(service)
    running = bool(pids)
    state, label = ('running', '运行中') if running else ('stopped', '已停止')
    if running and not enabled:
        state, label = 'stopping', '正在停止'
    return {
        'enabled': enabled, 'running': running, 'state': state, 'state_label': label,
        'pids': pids, 'log_path': str(service.log_path), 'controllable': True,
        'interval_seconds': service.interval_seconds,
    }


def start_subtitle_service(service: SubtitleService, *, enable: bool = True) -> dict:
    """Enable and launch once, or recover an already enabled service."""
    with FileLock(str(subtitle_service_root() / f'{service.key}.control.lock'), timeout=5):
        if enable:
            _set_enabled(service, True)
        status = subtitle_service_status(service)
        if not status['enabled']:
            return {'status': 'disabled', 'service': status}
        if status['running']:
            return {'status': 'already_running', 'service': status}
        env = dict(os.environ, PYTHONUTF8='1')
        command = python_module_service_command(DAEMON_MODULE, service.key, preferred_root=ROOT_DIR)
        process = popen_independent_service(command, service_key=service.key, cwd=ROOT_DIR, env=env)
        return {'status': 'started', 'pid': process.pid, 'service': subtitle_service_status(service)}


def stop_subtitle_service(service: SubtitleService) -> dict:
    """Persist the stop request. The daemon exits after its current checkpoint."""
    with FileLock(str(subtitle_service_root() / f'{service.key}.control.lock'), timeout=5):
        _set_enabled(service, False)
        status = subtitle_service_status(service)
        return {'status': status['state'], 'service': status}


def ensure_subtitle_services() -> dict:
    results = {}
    for service in SUBTITLE_SERVICES.values():
        try:
            results[service.key] = start_subtitle_service(service, enable=False)
        except Exception as exc:
            logger.exception('Subtitle service recovery failed for %s', service.key)
            results[service.key] = {'status': 'error', 'error': str(exc)}
    return results


def subtitle_service_log_lines(service: SubtitleService, limit: int = 200) -> list[str]:
    path = service.log_path
    try:
        with path.open('rb') as log:
            size = log.seek(0, os.SEEK_END)
            if size > 64 * 1024:
                log.seek(-64 * 1024, os.SEEK_END)
                log.readline()
            else:
                log.seek(0)
            return log.read().decode('utf-8', errors='replace').splitlines()[-limit:]
    except FileNotFoundError:
        return []
