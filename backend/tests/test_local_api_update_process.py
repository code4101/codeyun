"""Exercise the update boundary across a real Python process and fresh imports.

The fixture is an isolated Web host, not a second production backend. No real
robots, databases or schedulers are started. Production runtime ownership is
covered separately by test_lingnet_service and test_local_job_runtime.
"""
import json
import os
from pathlib import Path
import subprocess
import sys

import dev


HOST = '''
import json, os, sys
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LocalApi
root = Path(sys.argv[1])
sys.path.insert(0, str(root / 'backend/core'))
events = []
@asynccontextmanager
async def lifespan(app):
    events.append('start')
    yield
    events.append('stop')
app = FastAPI(lifespan=lifespan)
@app.get('/stable')
def stable(): return 'stable'
module = LocalApiReload(app, root, LocalApi('backend/api/routes/pokemon_tcg/pokemon_tcg.py', '/example', 'example'))
app.add_middleware(LocalApiReloadMiddleware, modules=[module])
with TestClient(app) as client:
    print(json.dumps({'ready': os.getpid()}), flush=True)
    for line in sys.stdin:
        response = client.get(line.strip())
        print(json.dumps({'pid': os.getpid(), 'body': response.json(),
                          'events': events, 'reload': module.describe()}), flush=True)
'''


class Host:
    def __init__(self, root, log):
        self.log = log.open('w+', encoding='utf-8')
        self.process = subprocess.Popen(
            [sys.executable, '-B', '-c', HOST, str(root)],
            cwd=Path(__file__).resolve().parents[2],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
            text=True, encoding='utf-8',
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        try:
            self.pid = self.read()['ready']
        except BaseException:
            self.close()
            raise

    def read(self):
        # Timeout protects the test from a host import/request deadlock.
        from concurrent.futures import ThreadPoolExecutor
        pool = ThreadPoolExecutor(max_workers=1)
        try:
            line = pool.submit(self.process.stdout.readline).result(timeout=30)
            if not line:
                self.log.seek(0)
                raise AssertionError(self.log.read()[-6000:])
            return json.loads(line)
        except BaseException:
            self.process.kill()
            self.process.wait(timeout=10)
            raise
        finally:
            pool.shutdown(wait=True)

    def get(self, path='/example/value'):
        self.process.stdin.write(path + '\n')
        self.process.stdin.flush()
        return self.read()

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=10)
        finally:
            self.process.stdout.close()
            self.log.close()


def test_api_update_uses_same_host_but_shared_change_requires_fresh_host(tmp_path):
    api = tmp_path / 'backend/api/routes/pokemon_tcg/pokemon_tcg.py'
    dependency = tmp_path / 'backend/core/shared_dependency.py'
    api.parent.mkdir(parents=True)
    dependency.parent.mkdir(parents=True)
    template = '''from fastapi import APIRouter
from shared_dependency import VALUE
router = APIRouter()
@router.get('/value')
def value(): return {'api': VERSION, 'dependency': VALUE}
VERSION = %r
'''
    api.write_text(template % 'old', encoding='utf-8')
    dependency.write_text("VALUE = 'shared-old'", encoding='utf-8')
    baseline = dev.build_backend_snapshot(str(tmp_path))
    host = Host(tmp_path, tmp_path / 'host.log')
    try:
        first_pid = host.pid
        assert host.get()['body'] == {'api': 'old', 'dependency': 'shared-old'}
        api.write_text(template % 'new', encoding='utf-8')
        assert dev.build_backend_snapshot(str(tmp_path)) == baseline
        assert dev.describe_backend_watchfiles_change(str(tmp_path), [('modified', str(api))]) is None
        updated = host.get()
        assert updated['pid'] == first_pid and updated['events'] == ['start']
        assert updated['body'] == {'api': 'new', 'dependency': 'shared-old'}
        assert updated['reload']['state'] == 'active'
        api.write_text('invalid syntax!', encoding='utf-8')
        rejected = host.get()
        assert rejected['body'] == updated['body'] and rejected['pid'] == first_pid
        assert rejected['reload']['state'] == 'rejected'
        assert host.get('/stable')['body'] == 'stable'
        api.write_text(template % 'recovered', encoding='utf-8')
        assert host.get()['body']['api'] == 'recovered'

        dependency.write_text("VALUE = 'shared-new'", encoding='utf-8')
        os.utime(dependency, ns=(dependency.stat().st_atime_ns, dependency.stat().st_mtime_ns + 1000000))
        assert dev.build_backend_snapshot(str(tmp_path)) != baseline
        assert dev.describe_backend_watchfiles_change(str(tmp_path), [('modified', str(dependency))])
        # Shared imports are deliberately not recursively reloaded in the live host.
        assert host.get()['body']['dependency'] == 'shared-old'
    finally:
        host.close()
    replacement = Host(tmp_path, tmp_path / 'replacement.log')
    try:
        result = replacement.get()
        assert result['body'] == {'api': 'recovered', 'dependency': 'shared-new'}
        assert result['events'] == ['start']
        assert result['reload']['state'] == 'active'
    finally:
        replacement.close()
