"""Smoke-test the current production build in an isolated background Chrome tab.

Uses the shared DP browser and a bounded local owner session. Preview process,
child processes, temporary logs and the new tab are released even on failure.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main():
    import xlproject.loadenv  # noqa: F401
    import psutil
    import requests
    from DrissionPage import Chromium, ChromiumOptions
    from backend.core.access.auth import create_local_owner_session
    from backend.core.devices.dp_browser import resolve_dp_browser_debug_address
    from backend.core.services.launcher import node_script_command, apply_background_node_env
    from backend.core.temp_paths import codeyun_temp_root

    browser = Chromium(ChromiumOptions(read_file=False).set_address(resolve_dp_browser_debug_address()).existing_only())
    session = create_local_owner_session(username='code4101', expires_minutes=15)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    origin = f'http://127.0.0.1:{port}'
    env = os.environ.copy()
    apply_background_node_env(env, root_dir=ROOT)
    tab = None
    with tempfile.TemporaryDirectory(dir=codeyun_temp_root('frontend-preview')) as temporary:
        with (Path(temporary) / 'preview.log').open('wb') as log:
            process = subprocess.Popen(node_script_command(ROOT / 'frontend/node_modules/vite/bin/vite.js',
                                       'preview', '--host', '127.0.0.1', '--port', str(port), '--strictPort'),
                                       cwd=ROOT / 'frontend', env=env, stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            try:
                http = requests.Session()
                http.trust_env = False
                for _ in range(50):
                    if process.poll() is not None:
                        raise RuntimeError('Preview process exited before becoming ready')
                    try:
                        if http.get(origin, timeout=1).status_code == 200:
                            break
                    except requests.RequestException:
                        pass
                    time.sleep(.2)
                else:
                    raise TimeoutError('Preview server did not become ready')
                tab = browser.new_tab(background=True)
                source = 'localStorage.setItem("token", ' + json.dumps(session['access_token']) + ');'
                source += '''window.__buildErrors=[];
                    addEventListener('error',e=>window.__buildErrors.push(e.message));
                    addEventListener('unhandledrejection',e=>window.__buildErrors.push(String(e.reason)));'''
                tab.run_cdp('Page.addScriptToEvaluateOnNewDocument', source=source)
                for path in ('/', '/tools/color-tools', '/notes/library'):
                    tab.get(origin + path, timeout=25)
                    mounted = False
                    for _ in range(100):
                        mounted = tab.run_js('return !!document.querySelector(".common-layout")')
                        if mounted:
                            break
                        time.sleep(.1)
                    time.sleep(1)
                    errors = tab.run_js('return window.__buildErrors || []')
                    text = tab.run_js('return document.body.innerText')
                    result = {'path': path, 'mounted': mounted, 'errors': errors}
                    print(json.dumps(result, ensure_ascii=False), flush=True)
                    if not mounted or errors or '页面启动失败' in text or 'ReferenceError' in text:
                        raise RuntimeError(f'Production browser smoke failed: {path}')
            finally:
                if tab is not None:
                    try:
                        tab.run_js('localStorage.removeItem("token"); localStorage.removeItem("refresh_token")')
                    finally:
                        tab.close()
                if process.poll() is None:
                    try:
                        children = psutil.Process(process.pid).children(recursive=True)
                        for child in children:
                            try:
                                child.terminate()
                            except psutil.NoSuchProcess:
                                pass
                    finally:
                        process.terminate()
                        process.wait(timeout=5)


if __name__ == '__main__':
    main()
