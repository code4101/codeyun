"""Stage a loopback Node Web release in one Windows task slot without routing traffic."""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
import mimetypes
import os
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess
import sys
import tempfile
from threading import Thread
import time
from typing import Any
from xml.etree import ElementTree as ET

from filelock import FileLock, Timeout

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.core.services.launcher import (  # noqa: E402
    node_script_command,
    no_window_subprocess_kwargs,
    python_script_service_command,
    run_quiet,
)
from backend.core.temp_paths import codeyun_temp_root  # noqa: E402
from scripts.deploy.node_web_release import (  # noqa: E402
    ACCESS_CONTEXT_URL, ACCESS_EVENTS_URL, ACCESS_EVENT_UPGRADE_HEADERS, ACCESS_REVISION_URL,
    GUIDE_FILE, PYTHON_PORT, RELEASE_FILES, SERVER_FILE,
    HttpProbe, MUSIC_JOB_PROBE_URLS, VIDEO_FILE_PROBES, VIDEO_GROUP_PROBE_URL,
    VIDEO_PERSONAL_SUBTITLE_PROBE_URL, VIDEO_VTT_PROBE_URL,
    admin_download_baselines, author_resume_baselines, common_site_logo_baselines,
    default_api_baselines,
    expected_responses, local_http_baseline, release_content,
)

PORTS = (18081, 18082)
TASK_NS = 'http://schemas.microsoft.com/windows/2004/02/mit/task'
RUNNER_PROTOCOL = 20  # Includes the notes SQLite database path.


@dataclass(frozen=True)
class SlotRelease:
    revision: str
    node: str
    cors: dict[str, Any]
    mystia: dict[str, Any] | None = None
    theater: dict[str, Any] | None = None
    audio: dict[str, Any] | None = None
    exchange: dict[str, Any] | None = None
    music_instruments: dict[str, Any] | None = None
    python_port: int | None = None
    default_api: bool | None = None
    zaohua_furnaces: dict[str, Any] | None = None
    open_score_cache: dict[str, Any] | None = None
    admin_download_root: str | None = None
    author_resume: dict[str, str] | None = None
    music_media: dict[str, str] | None = None
    common_site_logo_cache: str | None = None
    codex_weekly_quota_history: str | None = None
    paper_discovery_root: str | None = None
    hosted_pdf_root: str | None = None
    tcg_image_root: str | None = None
    ebook_resource_root: str | None = None
    video_study_root: str | None = None
    notes_sqlite: str | None = None

    @property
    def identity(self) -> str:
        # Missing optional configuration leaves older supervisor identities valid.
        state = {key: value for key, value in asdict(self).items() if value is not None}
        return sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(5):
            try:
                temporary.replace(path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05)
    finally:
        temporary.unlink(missing_ok=True)


def write_state(path: Path, state: dict) -> None:
    atomic_write(path, json.dumps(state, ensure_ascii=False).encode())


def read_state(path: Path) -> dict:
    try:
        state = json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}
    if not isinstance(state, dict):
        raise ValueError(f'Invalid slot state: {path.name}')
    return state


def read_release(path: Path) -> SlotRelease | None:
    state = read_state(path)
    if not state:
        return None
    release = SlotRelease(**state)
    if not re.fullmatch(r'[0-9a-f]{64}', release.revision):
        raise ValueError('Invalid release revision')
    return release


def install_release(root: Path, source: Path) -> tuple[str, Path]:
    revision, files = release_content(source)
    directory = root / 'releases' / revision
    for relative, content in files.items():
        target = directory / relative
        if not target.exists():
            atomic_write(target, content)
        elif target.read_bytes() != content:
            raise RuntimeError(f'Immutable release file differs: {target}')
    return revision, directory


def expected_guide(directory: Path, revision: str) -> Any:
    actual, files = release_content(directory, legacy=not (directory / RELEASE_FILES).exists())
    if actual != revision:
        raise ValueError('Release content does not match its revision')
    return json.loads(files[GUIDE_FILE])


def verify_http(port: int, revision: str, probes: dict[str, HttpProbe]) -> None:
    for path, expected in probes.items():
        connection = HTTPConnection('127.0.0.1', port, timeout=4)
        try:
            connection.request('GET', path)
            response = connection.getresponse()
            if not expected.matches_authenticate(response.getheader('WWW-Authenticate', '')):
                raise RuntimeError(f'Node Web authentication challenge differs from Python for {path} on port {port}')
            if (
                response.status != expected.status
                or response.getheader('X-CodeYun-Web-Runtime') != 'nodejs'
                or response.getheader('X-CodeYun-Web-Revision') != revision
                or (expected.native_header and response.getheader(expected.native_header) != 'typescript')
                or not expected.matches_body(response.read(), response.getheader('Content-Type'))
            ):
                raise RuntimeError(f'Node Web verification failed for {path} on port {port}')
        finally:
            connection.close()


def verify_python_gateway(port: int, python_port: int, revision: str) -> None:
    def probe(target: int, path: str, headers: dict[str, str]) -> tuple[int, bytes, str | None, str | None, str | None]:
        connection = HTTPConnection('127.0.0.1', target, timeout=4)
        try:
            connection.request('GET', path, headers=headers)
            response = connection.getresponse()
            return (response.status, response.read(), response.getheader('WWW-Authenticate'), response.getheader('Cache-Control'),
                    response.getheader('X-CodeYun-Web-Revision'))
        finally:
            connection.close()

    cases = ((ACCESS_CONTEXT_URL, {}, 200), (ACCESS_REVISION_URL, {}, 401),
             (ACCESS_EVENTS_URL, dict(ACCESS_EVENT_UPGRADE_HEADERS), 403))
    for path, headers, status in cases:
        original = probe(python_port, path, headers)
        relayed = probe(port, path, headers)
        if original[0] != status or relayed[:4] != original[:4] or relayed[4] != revision:
            raise RuntimeError(f'Node Web failed the Python authorization probe for {path}')


def stop_worker(process: subprocess.Popen) -> None:
    try:
        if process.stdin is not None:
            process.stdin.close()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
    finally:
        if process.stdout is not None:
            process.stdout.close()


def start_worker(release: SlotRelease, directory: Path, port: int, *, preflight: bool = False) -> subprocess.Popen:
    guide = expected_guide(directory, release.revision)
    probes = expected_responses(guide, mystia=preflight and release.mystia is not None,
                                theater=preflight and release.theater is not None,
                                theater_images=preflight and bool(release.theater and release.theater.get('mediaRoot')),
                                audio=preflight and release.audio is not None,
                                exchange=preflight and release.exchange is not None,
                                music_instruments=preflight and release.music_instruments is not None,
                                zaohua_furnaces=preflight and release.zaohua_furnaces is not None,
                                open_score_details=preflight and release.open_score_cache is not None,
                                mystia_assets=preflight and bool(release.mystia and release.mystia.get('assets')))
    env = {**os.environ, 'CODEYUN_WEB_CORS': json.dumps(release.cors),
           'CODEYUN_WEB_MYSTIA': json.dumps(release.mystia) if release.mystia else '',
           'CODEYUN_WEB_THEATER': json.dumps(release.theater) if release.theater else '',
           'CODEYUN_WEB_AUDIO': json.dumps(release.audio) if release.audio else '',
           'CODEYUN_WEB_EXCHANGE': json.dumps(release.exchange) if release.exchange else '',
           'CODEYUN_WEB_MUSIC_INSTRUMENTS': json.dumps(release.music_instruments) if release.music_instruments else '',
           'CODEYUN_WEB_ZAOHUA_FURNACES': json.dumps(release.zaohua_furnaces) if release.zaohua_furnaces else '',
           'CODEYUN_WEB_OPEN_SCORE_CACHE': json.dumps(release.open_score_cache) if release.open_score_cache else '',
           'CODEYUN_WEB_ADMIN_DOWNLOADS_ROOT': release.admin_download_root or '',
           'CODEYUN_WEB_AUTHOR_RESUME': json.dumps(release.author_resume) if release.author_resume else '',
           'CODEYUN_WEB_MUSIC_MEDIA': json.dumps(release.music_media) if release.music_media else '',
           'CODEYUN_WEB_COMMON_SITE_LOGO_CACHE': release.common_site_logo_cache or '',
           'CODEYUN_WEB_CODEX_WEEKLY_QUOTA_HISTORY': release.codex_weekly_quota_history or '',
           'CODEYUN_WEB_PAPER_DISCOVERY_ROOT': release.paper_discovery_root or '',
           'CODEYUN_WEB_HOSTED_PDF_ROOT': release.hosted_pdf_root or '',
           'CODEYUN_WEB_TCG_IMAGE_ROOT': release.tcg_image_root or '',
           'CODEYUN_WEB_EBOOK_RESOURCE_ROOT': release.ebook_resource_root or '',
           'CODEYUN_WEB_VIDEO_STUDY_ROOT': release.video_study_root or '',
           'CODEYUN_WEB_NOTES_SQLITE': release.notes_sqlite or '',
           'CODEYUN_WEB_PYTHON_PORT': str(release.python_port or ''),
           'CODEYUN_WEB_DEFAULT_API': '1' if release.default_api else ''}
    with tempfile.TemporaryFile(dir=codeyun_temp_root('node-web')) as errors:
        process = subprocess.Popen(
            [release.node, str(directory / SERVER_FILE), str(port), '--owned'],
            cwd=directory,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=errors,
            **no_window_subprocess_kwargs(),
        )
        ready: Queue[bytes] = Queue(maxsize=1)
        assert process.stdout is not None
        Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
        try:
            actual_port = json.loads(ready.get(timeout=8))['port']
            if type(actual_port) is not int or not 1 <= actual_port <= 65535 or (port and actual_port != port):
                raise ValueError('Unexpected Node Web port')
            if preflight and release.admin_download_root and release.python_port:
                probes.update(admin_download_baselines(release.python_port))
            if preflight and release.author_resume and release.python_port:
                probes.update(author_resume_baselines(release.python_port))
            if preflight and release.common_site_logo_cache and release.python_port:
                probes.update(common_site_logo_baselines(release.python_port))
            if preflight and release.hosted_pdf_root and release.python_port:
                path = '/api/pdf-documents/1/content?token=invalid'
                probes[path] = local_http_baseline(path, {401}, port=release.python_port)
            if preflight and release.video_study_root and release.python_port:
                probes.update((path, local_http_baseline(path, {status}, port=release.python_port))
                              for path, status in VIDEO_FILE_PROBES.items())
                probes.update((path, local_http_baseline(path, {401}, port=release.python_port))
                              for path in (VIDEO_VTT_PROBE_URL, VIDEO_GROUP_PROBE_URL, VIDEO_PERSONAL_SUBTITLE_PROBE_URL))
            if preflight and release.music_media and release.python_port:
                probes.update((path, local_http_baseline(path, {404}, port=release.python_port))
                              for path in MUSIC_JOB_PROBE_URLS)
            verify_http(actual_port, release.revision, probes)
            if preflight and release.python_port:
                verify_python_gateway(actual_port, release.python_port, release.revision)
                if release.default_api:
                    verify_http(actual_port, release.revision, default_api_baselines(release.python_port))
            return process
        except (OSError, ValueError, TypeError, KeyError, Empty, HTTPException, RuntimeError) as error:
            stop_worker(process)
            errors.seek(0)
            diagnostic = errors.read(2048).decode('utf-8', errors='replace').strip()
            raise RuntimeError(f'Node Web did not become ready on port {port}: {diagnostic or error}') from error


def task_name(port: int) -> str:
    return f'CodeYun Node Web {port}'


def schtasks(*arguments: str) -> subprocess.CompletedProcess[str]:
    return run_quiet(
        ['schtasks.exe', *arguments], capture_output=True, text=True,
        encoding='oem', errors='replace', timeout=10,
    )


def require_task_success(result: subprocess.CompletedProcess[str]) -> None:
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip() or 'Windows Task Scheduler failed')


def task_definition(port: int) -> ET.Element | None:
    result = schtasks('/Query', '/TN', task_name(port), '/XML')
    return None if result.returncode else ET.fromstring(result.stdout)


def task_enabled(task: ET.Element | None) -> bool:
    return task is not None and task.findtext('.//{*}Settings/{*}Enabled', 'true').lower() == 'true'


def ensure_task(root: Path, port: int) -> None:
    command, *args = python_script_service_command(
        Path(__file__).resolve(), 'run-slot', '--port', str(port), '--root', str(root), preferred_root=ROOT,
    )
    if Path(command).name.lower() != 'pythonw.exe':
        raise RuntimeError('A windowless pythonw.exe is required for the persistent slot')
    arguments = subprocess.list2cmdline(args)
    existing = task_definition(port)
    action = existing.find('.//{*}Actions/{*}Exec') if existing is not None else None
    if (
        task_enabled(existing)
        and action is not None
        and action.findtext('{*}Command') == command
        and action.findtext('{*}Arguments') == arguments
    ):
        return

    user = run_quiet(
        ['whoami.exe', '/USER', '/FO', 'CSV', '/NH'], capture_output=True,
        text=True, encoding='oem', errors='replace', timeout=5, check=True,
    )
    _, sid = next(csv.reader(user.stdout.splitlines()))
    task = ET.Element('Task', {'version': '1.2', 'xmlns': TASK_NS})
    trigger = ET.SubElement(ET.SubElement(task, 'Triggers'), 'LogonTrigger')
    ET.SubElement(trigger, 'UserId').text = sid
    principal = ET.SubElement(ET.SubElement(task, 'Principals'), 'Principal', {'id': 'Owner'})
    ET.SubElement(principal, 'UserId').text = sid
    ET.SubElement(principal, 'LogonType').text = 'InteractiveToken'
    ET.SubElement(principal, 'RunLevel').text = 'LeastPrivilege'
    settings = ET.SubElement(task, 'Settings')
    for key, value in (
        ('MultipleInstancesPolicy', 'IgnoreNew'),
        ('DisallowStartIfOnBatteries', 'false'),
        ('StopIfGoingOnBatteries', 'false'),
        ('AllowStartOnDemand', 'true'),
        ('Enabled', 'true'),
        ('ExecutionTimeLimit', 'PT0S'),
    ):
        ET.SubElement(settings, key).text = value
    restart = ET.SubElement(settings, 'RestartOnFailure')
    ET.SubElement(restart, 'Interval').text = 'PT1M'
    ET.SubElement(restart, 'Count').text = '3'
    action = ET.SubElement(ET.SubElement(task, 'Actions', {'Context': 'Owner'}), 'Exec')
    ET.SubElement(action, 'Command').text = command
    ET.SubElement(action, 'Arguments').text = arguments
    ET.SubElement(action, 'WorkingDirectory').text = str(ROOT)

    descriptor, name = tempfile.mkstemp(suffix='.xml', dir=codeyun_temp_root('node-web'))
    path = Path(name)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(ET.tostring(task, encoding='utf-16', xml_declaration=True))
        require_task_success(schtasks('/Create', '/TN', task_name(port), '/XML', str(path), '/F'))
    finally:
        path.unlink(missing_ok=True)


def slot_status(root: Path, port: int) -> dict:
    task = task_definition(port)
    result = {
        'ok': False, 'port': port, 'task_name': task_name(port), 'task_enabled': task_enabled(task),
    }
    try:
        release = read_release(root / f'slot-{port}.json')
        if release is None:
            return {**result, 'error': 'No staged release'}
        result['revision'] = release.revision
        runtime = read_state(root / f'runtime-{port}.json')
        if runtime.get('release') != release.identity or not runtime.get('pid'):
            raise RuntimeError(runtime.get('error') or 'Slot supervisor has not confirmed this release')
        guide = expected_guide(root / 'releases' / release.revision, release.revision)
        verify_http(port, release.revision, expected_responses(guide, mystia=False))
        if release.python_port:
            verify_python_gateway(port, release.python_port, release.revision)
            if release.default_api:
                verify_http(port, release.revision, default_api_baselines(release.python_port))
        result.update(ok=result['task_enabled'], pid=runtime['pid'])
        if not result['ok']:
            result['error'] = 'Slot scheduled task is disabled'
    except (OSError, ValueError, TypeError, HTTPException, RuntimeError) as error:
        result['error'] = str(error)
    return result


def wait_for_slot(root: Path, port: int, timeout: float = 20) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        status = slot_status(root, port)
        if status['ok']:
            return status
        if time.monotonic() >= deadline:
            raise RuntimeError(f'Port {port}: {status.get("error", "Slot did not become ready")}')
        time.sleep(0.25)


def recycle_incompatible_runner(root: Path, port: int) -> None:
    """Upgrade the inactive supervisor before writing state its predecessor cannot load."""
    lock = FileLock(str(root / f'runner-{port}.lock'))
    try:
        with lock.acquire(timeout=0):
            return
    except Timeout:
        pass
    runtime = read_state(root / f'runtime-{port}.json')
    if runtime.get('runner_protocol') == RUNNER_PROTOCOL:
        return
    require_task_success(schtasks('/End', '/TN', task_name(port)))
    with lock.acquire(timeout=8):
        pass


def stage(root: Path, port: int, cors: dict[str, Any], *, mystia: dict[str, Any] | None = None,
          theater: dict[str, Any] | None = None, audio: dict[str, Any] | None = None,
          exchange: dict[str, Any] | None = None, music_instruments: dict[str, Any] | None = None,
          python_port: int | None = None, default_api: bool | None = None,
          zaohua_furnaces: dict[str, Any] | None = None, open_score_cache: dict[str, Any] | None = None,
          admin_download_root: str | None = None, author_resume: dict[str, str] | None = None,
          music_media: dict[str, str] | None = None, common_site_logo_cache: str | None = None,
          codex_weekly_quota_history: str | None = None, paper_discovery_root: str | None = None,
          hosted_pdf_root: str | None = None, tcg_image_root: str | None = None,
          ebook_resource_root: str | None = None, video_study_root: str | None = None,
          notes_sqlite: str | None = None) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    with FileLock(str(root / 'stage.lock'), timeout=45):
        target = root / f'slot-{port}.json'
        previous = read_release(target)
        revision, directory = install_release(root, ROOT)
        release = SlotRelease(revision, node_script_command(directory / SERVER_FILE)[0], cors,
                              mystia=mystia, theater=theater, audio=audio, exchange=exchange,
                              music_instruments=music_instruments, python_port=python_port, default_api=default_api,
                              zaohua_furnaces=zaohua_furnaces, open_score_cache=open_score_cache,
                              admin_download_root=admin_download_root, author_resume=author_resume, music_media=music_media,
                              common_site_logo_cache=common_site_logo_cache,
                              codex_weekly_quota_history=codex_weekly_quota_history, paper_discovery_root=paper_discovery_root,
                              hosted_pdf_root=hosted_pdf_root, tcg_image_root=tcg_image_root,
                              ebook_resource_root=ebook_resource_root, video_study_root=video_study_root,
                              notes_sqlite=notes_sqlite)
        if previous == release:
            status = slot_status(root, port)
            if status['ok']:
                return status

        stop_worker(start_worker(release, directory, 0, preflight=True))
        ensure_task(root, port)
        try:
            recycle_incompatible_runner(root, port)
            write_state(target, asdict(release))
            require_task_success(schtasks('/Run', '/TN', task_name(port)))
            return wait_for_slot(root, port)
        except (OSError, ValueError, RuntimeError, Timeout, subprocess.SubprocessError, ET.ParseError) as error:
            try:
                if previous is None:
                    target.unlink(missing_ok=True)
                elif previous != release:
                    write_state(target, asdict(previous))
                    require_task_success(schtasks('/Run', '/TN', task_name(port)))
                    wait_for_slot(root, port)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, ET.ParseError) as rollback:
                raise RuntimeError(f'{error}. Port {port} rollback also failed: {rollback}') from rollback
            raise


def run_slot(root: Path, port: int) -> None:
    """Own stdin for one slot. Closing it also stops Node if the supervisor dies."""
    target = root / f'slot-{port}.json'
    runtime = root / f'runtime-{port}.json'
    active: SlotRelease | None = None
    process: subprocess.Popen | None = None
    with FileLock(str(root / f'runner-{port}.lock'), timeout=0):
        try:
            while release := read_release(target):
                if active == release and process is not None and process.poll() is None:
                    time.sleep(0.25)
                    continue
                if process is not None:
                    stop_worker(process)
                    process = None
                try:
                    process = start_worker(release, root / 'releases' / release.revision, port)
                except (OSError, ValueError, RuntimeError) as error:
                    write_state(runtime, {'runner_protocol': RUNNER_PROTOCOL, 'release': release.identity, 'error': str(error)})
                    time.sleep(1)
                    continue
                write_state(runtime, {'runner_protocol': RUNNER_PROTOCOL, 'release': release.identity, 'pid': process.pid})
                active = release
        finally:
            if process is not None:
                stop_worker(process)
            runtime.unlink(missing_ok=True)


def preflight(**options: Any) -> dict:
    """Verify an immutable worktree release in a temporary worker without modifying slot state."""
    with tempfile.TemporaryDirectory(prefix='preflight-', dir=codeyun_temp_root('node-web')) as temporary:
        revision, directory = install_release(Path(temporary), ROOT)
        release = SlotRelease(revision, node_script_command(directory / SERVER_FILE)[0], **options)
        stop_worker(start_worker(release, directory, 0, preflight=True))
    return {'ok': True, 'revision': revision}


def release_options(settings, *, python_gateway: bool, default_api: bool) -> dict[str, Any]:
    from sqlalchemy.engine import make_url
    from backend.core.codex.weekly_quota import get_codex_weekly_quota_history_path
    from backend.core.music.service import INSTRUMENT_REGISTRY_PATH, TRANSCRIPTION_ROOT, music_storage_path
    from backend.core.mystia.catalog import CATALOG_VERSION, DEFAULT_ANALYSIS_ROOT, get_mystia_catalog_path
    from backend.core.reference_data.exchange_rates import RETRY, WEEK, exchange_rate_store
    from backend.core.paper_research.settings import get_settings as get_paper_settings
    from backend.core.library.storage import library_books_root
    from backend.core.volcano_princess.catalog import (
        get_audio_catalog_path, get_theater_catalog_path, get_volcano_princess_reverse_root,
    )
    from backend.core.zaohua.catalog import get_zaohua_catalog_path
    from backend.core.freebill.open_score_library import OPEN_SCORE_PARSER_VERSION, open_score_cache_directory
    from backend.core.resources.admin_downloads import download_root
    from backend.api.routes.personal_data.author_resume import (
        RESUME_SEED_DIR, latex_archive_root, resume_document_path, resume_images_root,
    )
    from backend.api.routes.reference_data.common_sites import logo_cache_directory
    from backend.api.routes.pokemon_tcg.pokemon_tcg import pokemon_tcg_image_root

    cors = {'origins': list(settings.cors_origins),
            'originRegex': '.*' if settings.allow_all_cors else settings.cors_origin_regex}
    media_types = {extension: mimetypes.guess_type('asset' + extension)[0]
                   for extension in ('.png', '.jpg', '.jpeg', '.webp', '.gif', '.wav', '.ogg', '.mp3')}
    mystia = {'path': str(get_mystia_catalog_path().resolve()), 'version': CATALOG_VERSION,
              'assets': {'root': str(DEFAULT_ANALYSIS_ROOT.resolve()), 'mediaTypes': media_types}}
    theater = {'path': str(get_theater_catalog_path().resolve()), 'decisionPort': PYTHON_PORT,
               'mediaRoot': str(get_volcano_princess_reverse_root().resolve())}
    audio = {'path': str(get_audio_catalog_path().resolve()), 'decisionPort': PYTHON_PORT}
    exchange = {'path': str(exchange_rate_store().path.resolve()), 'refreshSeconds': WEEK, 'retrySeconds': RETRY}
    music_instruments = {'path': str(INSTRUMENT_REGISTRY_PATH.resolve())}
    furnaces = {'path': str(get_zaohua_catalog_path().resolve())} if default_api else None
    score_cache = {'path': str(open_score_cache_directory().resolve()),
                   'parserVersion': OPEN_SCORE_PARSER_VERSION} if default_api else None
    author_resume = {
        'document': str(resume_document_path().resolve()),
        'seed': str(RESUME_SEED_DIR.resolve()),
        'latex': str(latex_archive_root().resolve()),
        'images': str(resume_images_root().resolve()),
    } if default_api else None
    database = make_url(settings.database_url)
    sqlite = Path(database.database).resolve() if (default_api and database.get_backend_name() == 'sqlite'
                                                    and database.database and not database.query) else None
    return dict(
        cors=cors, mystia=mystia, theater=theater, audio=audio, exchange=exchange,
        music_instruments=music_instruments, zaohua_furnaces=furnaces, open_score_cache=score_cache,
        admin_download_root=str(download_root().resolve()) if default_api else None,
        author_resume=author_resume,
        music_media={'audio': str((music_storage_path() / 'jobs').resolve()),
                     'score': str(TRANSCRIPTION_ROOT.resolve())} if default_api else None,
        common_site_logo_cache=str(logo_cache_directory().resolve()) if default_api else None,
        codex_weekly_quota_history=str(get_codex_weekly_quota_history_path().resolve()) if default_api else None,
        paper_discovery_root=str(get_paper_settings().data_dir.resolve()) if default_api else None,
        hosted_pdf_root=str((settings.data_dir / 'pdf-documents').resolve()) if default_api else None,
        tcg_image_root=str(pokemon_tcg_image_root().absolute()) if default_api else None,
        ebook_resource_root=str(library_books_root().absolute()) if default_api else None,
        video_study_root=str((settings.data_dir / 'video-study').absolute()) if default_api else None,
        notes_sqlite=str(sqlite) if sqlite is not None and sqlite.is_file() else None,
        python_port=PYTHON_PORT if python_gateway or default_api else None,
        default_api=True if default_api else None,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    staging = commands.add_parser('stage', help='Verify a release and stage it on the selected inactive slot')
    checking = commands.add_parser('preflight', help='Verify the current release in a temporary loopback worker')
    for command in (staging, checking):
        command.add_argument('--python-gateway', action='store_true', help='Enable and verify access-context forwarding')
        command.add_argument('--default-api', action='store_true', help='Enable the default API forwarder and verify it locally')
    status = commands.add_parser('status', help='Check the task and HTTP revision for a slot')
    run = commands.add_parser('run-slot', help='Task Scheduler entry point')
    run.add_argument('--root', type=Path, required=True)
    for command in (staging, status, run):
        command.add_argument('--port', type=int, required=True, choices=PORTS)
    args = parser.parse_args()
    try:
        if os.name != 'nt':
            raise RuntimeError('Node Web slot management requires Windows')
        if args.command == 'run-slot':
            run_slot(args.root, args.port)
            return 0
        sys.path.insert(0, str(ROOT.parent / 'xlproject' / 'src'))
        import xlproject.loadenv  # noqa: F401

        from backend.core.settings import get_settings

        settings = get_settings()
        root = settings.data_dir / 'deploy' / 'node-web'
        if args.command in ('preflight', 'stage'):
            options = release_options(settings, python_gateway=args.python_gateway, default_api=args.default_api)
            result = preflight(**options) if args.command == 'preflight' else stage(root, args.port, **options)
        else:
            result = slot_status(root, args.port)
    except (OSError, ValueError, TypeError, RuntimeError, Timeout, subprocess.SubprocessError, ET.ParseError) as error:
        result = {'ok': False, 'error': str(error)}
        if hasattr(args, 'port'):
            result['port'] = args.port
    if sys.stdout is not None:
        print(json.dumps(result))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
