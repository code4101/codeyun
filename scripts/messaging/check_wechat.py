"""Run WeChat regressions in a fresh data environment and verify the live registry stayed unchanged.

Usage: uv run python scripts/messaging/check_wechat.py
Test account/GUI adapters remain injected by pytest fixtures. The child process
receives temporary data/machine-state paths before importing any application
module, so cached settings cannot point its default writers at the live bots.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main() -> int:
    from backend.core.messaging.wechat_agent import agent_root
    from backend.core.temp_paths import codeyun_temp_root

    registry = agent_root()
    names = ('direct.json', 'config.json', 'wechat-bots-page.json')
    def fingerprints():
        return {name: hashlib.sha256((registry / name).read_bytes()).hexdigest()
                if (registry / name).exists() else None for name in names}
    before = fingerprints()
    files = [*sorted((ROOT / 'backend/tests').glob('test_wechat*.py')),
             *sorted((ROOT / 'tests/backend').glob('test_wechat*.py')),
             ROOT / 'backend/tests/test_desktop_input.py']
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='run-', dir=codeyun_temp_root('wechat-tests')) as temp:
        env = {**os.environ, 'CODEYUN_ENV': 'test', 'CODEYUN_LOAD_DOTENV': '0',
               'CODEYUN_DATA_DIR': str(Path(temp) / 'data'),
               'CODEYUN_MACHINE_STATE_DIR': str(Path(temp) / 'machine-state'),
               'KQ_DATABASE_PATH': str(Path(temp) / 'attendance.sqlite3'),
               'KQ_RESOURCE_CACHE_ROOT': str(Path(temp) / 'attendance-resource-cache')}
        completed = subprocess.run(['uv', 'run', 'pytest', *map(str, files), '-q'], cwd=ROOT,
            env=env, capture_output=True, text=True, encoding='utf-8', errors='replace',
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    after = fingerprints()
    changed = [name for name in names if before[name] != after[name]]
    if completed.returncode:
        print(completed.stdout)
        print(completed.stderr, file=sys.stderr)
    summary = next((line for line in reversed(completed.stdout.splitlines()) if ' passed' in line or ' failed' in line), '')
    print(json.dumps({'pytest_exit_code': completed.returncode, 'summary': summary,
        'seconds': round(time.monotonic() - started, 2), 'isolated_data': True,
        'live_registry_unchanged': not changed, 'changed_files': changed}, ensure_ascii=False))
    # Never overwrite a registry that changed during verification: it may be a
    # legitimate user edit. Report it for review instead of guessing a restore.
    return completed.returncode or (2 if changed else 0)


if __name__ == '__main__':
    raise SystemExit(main())
