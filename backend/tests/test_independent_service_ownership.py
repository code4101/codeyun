"""Real process regression: writer timeout must preserve a registered service."""
import json
import sys
import time

import psutil

from backend.core.services.launcher import popen_service
from backend.core.services.ownership import stop_writer_process_tree


def test_writer_timeout_preserves_service_and_service_child(tmp_path):
    registry = tmp_path / 'registry.json'
    report = tmp_path / 'report.json'
    grandchild = tmp_path / 'grandchild.json'
    service_code = (
        'import json,time,sys; from pathlib import Path; '
        'from backend.core.services.launcher import popen_service; '
        'p=popen_service([sys.executable,"-c","import time;time.sleep(120)"]); '
        f'Path({str(grandchild)!r}).write_text(json.dumps(p.pid)); time.sleep(120)'
    )
    writer_code = (
        'import json,time,sys; from pathlib import Path; '
        'from backend.core.services.launcher import popen_service; '
        'from backend.core.services.ownership import popen_independent_service; '
        f's=popen_independent_service([sys.executable,"-c",{service_code!r}],'
        f'service_key="regression-service",registry_path=Path({str(registry)!r})); '
        'p=popen_service([sys.executable,"-c","import time;time.sleep(120)"]); '
        f'Path({str(report)!r}).write_text(json.dumps({{"service":s.pid,"ordinary":p.pid}})); '
        'time.sleep(120)'
    )
    writer = popen_service([sys.executable, '-c', writer_code])
    identity = {'pid': writer.pid, 'created': psutil.Process(writer.pid).create_time()}
    pids = []
    try:
        deadline = time.monotonic() + 20
        while not (report.exists() and grandchild.exists()):
            assert writer.poll() is None
            assert time.monotonic() < deadline
            time.sleep(.05)
        data = json.loads(report.read_text())
        child = json.loads(grandchild.read_text())
        pids = [data['service'], data['ordinary'], child]
        assert stop_writer_process_tree(
            {**identity, 'created': identity['created'] - 1}, registry_path=registry) == []
        assert writer.poll() is None
        stopped = stop_writer_process_tree(identity, registry_path=registry)
        # Windows venv launchers have real Python children and exit when the
        # child is stopped, so the cleanup receipt can name those children.
        assert not psutil.pid_exists(data['ordinary'])
        assert writer.wait(timeout=10) is not None
        assert not {data['service'], child} & {x['pid'] for x in stopped}
        assert psutil.Process(data['service']).is_running()
        assert psutil.Process(child).is_running()
        # A stale PID registration must not exempt the current writer.
        assert stop_writer_process_tree(identity, registry_path=registry) == []
    finally:
        for pid in [*reversed(pids), writer.pid]:
            try:
                process = psutil.Process(pid)
                for descendant in reversed(process.children(recursive=True)):
                    descendant.kill()
                    descendant.wait(timeout=10)
                process.kill()
                process.wait(timeout=10)
            except psutil.NoSuchProcess:
                pass
