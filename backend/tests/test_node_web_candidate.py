from __future__ import annotations

from http.client import HTTPConnection
import json
from pathlib import Path
import socket
import subprocess
from threading import Thread
from xml.etree import ElementTree as ET

import pytest
from filelock import FileLock

from scripts.deploy import node_web_candidate as candidate
from scripts.deploy.node_web_release import GUIDE_URL, release_content


def test_preflight_copies_release_and_cleans_up_without_slot_changes(tmp_path, monkeypatch):
    scratch = tmp_path / 'candidate-scratch'
    scratch.mkdir()
    monkeypatch.setattr(candidate, 'codeyun_temp_root', lambda _: scratch)
    monkeypatch.setattr(candidate, 'node_script_command', lambda _: ['node'])
    revision, _ = release_content(candidate.ROOT)
    stopped = []

    def start(release, directory, port, *, preflight):
        assert preflight and port == 0
        assert directory.is_relative_to(scratch)
        assert release.revision == release_content(directory)[0] == revision
        return 'worker'

    monkeypatch.setattr(candidate, 'start_worker', start)
    monkeypatch.setattr(candidate, 'stop_worker', stopped.append)
    assert candidate.preflight(cors={}) == {'ok': True, 'revision': revision}
    assert stopped == ['worker']
    assert list(scratch.iterdir()) == []

    def reject(*args, **kwargs):
        raise RuntimeError('fixture rejected release')

    monkeypatch.setattr(candidate, 'start_worker', reject)
    with pytest.raises(RuntimeError, match='fixture rejected release'):
        candidate.preflight(cors={})
    assert list(scratch.iterdir()) == []
    assert stopped == ['worker']


def test_staging_can_replace_a_running_older_supervisor(tmp_path, monkeypatch):
    port = 18081
    lock = FileLock(str(tmp_path / f'runner-{port}.lock'))
    commands = []

    def schtasks(*args):
        commands.append(args)
        lock.release()
        return subprocess.CompletedProcess('', 0, '', '')

    monkeypatch.setattr(candidate, 'schtasks', schtasks)
    runtime = tmp_path / f'runtime-{port}.json'
    candidate.write_state(runtime, {'pid': 123})
    with lock:
        candidate.recycle_incompatible_runner(tmp_path, port)
    assert commands == [('/End', '/TN', candidate.task_name(port))]

    candidate.write_state(runtime, {'pid': 456, 'runner_protocol': candidate.RUNNER_PROTOCOL})
    commands.clear()
    with lock:
        candidate.recycle_incompatible_runner(tmp_path, port)
    assert commands == []


def test_slot_persistence_health_and_rollback(tmp_path, monkeypatch):
    node = candidate.node_script_command(candidate.ROOT / candidate.SERVER_FILE)[0]
    try:
        version = candidate.run_quiet([node, '--version'], capture_output=True, text=True, check=True).stdout
    except FileNotFoundError:
        pytest.skip('Node.js 22.18+ is required')
    if tuple(map(int, version.strip().removeprefix('v').split('.')[:2])) < (22, 18):
        pytest.skip('Node.js 22.18+ is required')

    with socket.socket() as first, socket.socket() as second:
        first.bind(('127.0.0.1', 0))
        second.bind(('127.0.0.1', 0))
        active, standby = first.getsockname()[1], second.getsockname()[1]

    source = tmp_path / 'source'
    root = tmp_path / 'deployment files'
    _, files = release_content(candidate.ROOT)
    for path, content in files.items():
        (source / path).parent.mkdir(parents=True, exist_ok=True)
        (source / path).write_bytes(content)
    guide_file = source / candidate.GUIDE_FILE
    initial_guide = b'{"example":"first release"}'
    guide_file.write_bytes(initial_guide)
    initial_revision, _ = release_content(source)
    monkeypatch.setattr(candidate, 'ROOT', source)
    monkeypatch.setattr(candidate, 'python_script_service_command', lambda *args, **kw: ['C:/Path with space/pythonw.exe', *map(str, args)])
    monkeypatch.setattr(candidate, 'codeyun_temp_root', lambda _: tmp_path)

    calls = []
    definitions = {}
    workers = {}

    def schedule(action, _, name, *args):
        port = int(name.split()[-1])
        calls.append((action, port))
        if action == '/Query':
            return subprocess.CompletedProcess('', port not in definitions, definitions.get(port, ''), '')
        if action == '/Create':
            definition = ET.fromstring(Path(args[1]).read_bytes())
            assert definition.findtext('.//{*}Settings/{*}ExecutionTimeLimit') == 'PT0S'
            assert definition.find('.//{*}Triggers/{*}LogonTrigger') is not None
            assert definition.findtext('.//{*}Actions/{*}Exec/{*}Command').endswith('pythonw.exe')
            assert f'--port {port}' in definition.findtext('.//{*}Actions/{*}Exec/{*}Arguments')
            definitions[port] = ET.tostring(definition, encoding='unicode')
        elif action == '/Run' and port not in workers:
            workers[port] = Thread(target=candidate.run_slot, args=(root, port), daemon=True)
            workers[port].start()
        return subprocess.CompletedProcess('', 0, '', '')

    monkeypatch.setattr(candidate, 'schtasks', schedule)
    monkeypatch.setattr(candidate, 'run_quiet', lambda *args, **kw: subprocess.CompletedProcess('', 0, '"fixture","S-1-5-21-1"\n', ''))

    cors = {'origins': ['https://example.test'], 'originRegex': ''}
    try:
        current = candidate.stage(root, active, cors)
        prior_standby = candidate.stage(root, standby, cors)
        assert current['revision'] == prior_standby['revision'] == initial_revision
        assert (root / 'releases' / current['revision'] / candidate.GUIDE_FILE).read_bytes() == initial_guide
        assert candidate.stage(root, standby, cors) == prior_standby

        next_guide = b'{"example":"candidate release"}'
        guide_file.write_bytes(next_guide)
        next_revision, _ = release_content(source)
        got_expected_release = candidate.wait_for_slot

        def reject_after_start(directory, port):
            result = got_expected_release(directory, port)
            if result['revision'] == next_revision:
                raise RuntimeError('reject candidate after it binds')
            return result

        calls.clear()
        monkeypatch.setattr(candidate, 'wait_for_slot', reject_after_start)
        with pytest.raises(RuntimeError, match='reject candidate after it binds'):
            candidate.stage(root, standby, cors)
        assert calls and all(port == standby for _, port in calls)
        assert candidate.slot_status(root, active) == current
        assert candidate.slot_status(root, standby)['revision'] == prior_standby['revision']

        monkeypatch.setattr(candidate, 'wait_for_slot', got_expected_release)
        result = candidate.stage(root, standby, cors)
        assert result['revision'] == next_revision
        connection = HTTPConnection('127.0.0.1', standby, timeout=2)
        try:
            connection.request('GET', GUIDE_URL, headers={'Origin': 'https://example.test'})
            response = connection.getresponse()
            assert response.getheader('Access-Control-Allow-Origin') == 'https://example.test'
            assert json.loads(response.read()) == json.loads(next_guide)
        finally:
            connection.close()
    finally:
        for port, worker in workers.items():
            (root / f'slot-{port}.json').unlink(missing_ok=True)
            worker.join(timeout=8)
            assert not worker.is_alive()
