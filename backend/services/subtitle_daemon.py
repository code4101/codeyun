"""Each process owns its timer. A busy media slot skips the current slice."""
from __future__ import annotations

import argparse
import logging
import time
from logging.handlers import RotatingFileHandler

import psutil
from filelock import FileLock, Timeout

from backend.core.jobs.local_runtime import find_active_local_job_run
from backend.core.video.bilibili_import import queue_readable_subtitles
from backend.core.video.chan_transcription import run_chan_transcription_slice
from backend.core.video.ocr_jobs import run_video_study_ocr_slice
from backend.core.video.subtitle_services import (
    CHAN_TRANSCRIPTION,
    SUBTITLE_SERVICES,
    SubtitleService,
    subtitle_service_enabled,
    subtitle_service_root,
    subtitle_worker_code_signature,
)

logger = logging.getLogger(__name__)
WORKER_CODE_CHECK_SECONDS = 30.0


def run_slice(service: SubtitleService, *, should_stop) -> dict:
    media_lock = FileLock(str(subtitle_service_root() / 'idle-media.lock'))
    try:
        slot = media_lock.acquire(timeout=0)
    except Timeout:
        return {'status': 'deferred', 'reason': 'other-subtitle-service', 'next_delay': 5.0}
    with slot:
        # An already launched Worker from before migration can finish its slice.
        if find_active_local_job_run(*SUBTITLE_SERVICES) is not None:
            return {'status': 'deferred', 'reason': 'previous-job-finishing', 'next_delay': 5.0}
        if service == CHAN_TRANSCRIPTION:
            return run_chan_transcription_slice(should_stop=should_stop)
        result = run_video_study_ocr_slice(should_stop=should_stop)
    if result['status'] == 'corrected':
        queue_readable_subtitles(result['video_id'])
    return result


def run_service(service: SubtitleService) -> None:
    code_signature = subtitle_worker_code_signature()
    next_code_check = time.monotonic() + WORKER_CODE_CHECK_SECONDS
    code_changed = False

    def should_stop() -> bool:
        nonlocal next_code_check, code_changed
        if code_changed:
            return True
        if not subtitle_service_enabled(service):
            return True
        now = time.monotonic()
        if now < next_code_check:
            return False
        next_code_check = now + WORKER_CODE_CHECK_SECONDS
        if subtitle_worker_code_signature() == code_signature:
            return False
        code_changed = True
        logger.info('Worker source changed; restarting from updated code')
        return True

    last_result = None
    while not should_stop():
        result = None
        try:
            result = run_slice(service, should_stop=should_stop)
            if result != last_result:
                logger.info('%s', result)
                last_result = result
        except Exception:
            logger.exception('Subtitle slice failed')
        next_delay = service.interval_seconds
        if isinstance(result, dict) and result.get('next_delay') is not None:
            try:
                next_delay = min(service.interval_seconds, max(1.0, float(result['next_delay'])))
            except (TypeError, ValueError):
                next_delay = service.interval_seconds
        next_slice = time.monotonic() + next_delay
        while not should_stop():
            remaining = next_slice - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(remaining, 5))
    logger.info('Stopped')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('service', choices=SUBTITLE_SERVICES)
    service = SUBTITLE_SERVICES[parser.parse_args().service]
    instance = FileLock(str(subtitle_service_root() / f'{service.key}.instance.lock'))
    try:
        instance.acquire(timeout=0)
    except Timeout:
        return
    try:
        handler = RotatingFileHandler(service.log_path, maxBytes=1024 * 1024, backupCount=2, encoding='utf-8')
        logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', handlers=[handler])
        try:
            psutil.Process().nice(getattr(psutil, 'BELOW_NORMAL_PRIORITY_CLASS', 10))
        except (OSError, psutil.Error):
            logger.warning('Could not lower process priority')
        logger.info('Started; interval=%s seconds', service.interval_seconds)
        run_service(service)
    finally:
        instance.release()


if __name__ == '__main__':
    main()
