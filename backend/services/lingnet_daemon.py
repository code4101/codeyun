"""独立运行核心与轻量托管者。宿主退出不结束本进程；核心升级仅在空闲后重启。"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time


def run_worker():
    import uvicorn
    from backend.core.runtime.lingnet_cutover import LEGACY_DISPATCH_RESOURCE, allow_shared_lingnet_write, hold_marker
    from backend.core.runtime.lingnet_service import PORT, runtime_identity
    from backend.core.runtime.resource_leases import ResourceLeaseStore
    from backend.plugins.modules.lingnet import CodeYunHost
    from lingnet.server import Service
    host = CodeYunHost()
    leases = ResourceLeaseStore()
    service = Service(host.lingnet_dir(), host_adapter=host, migration_hold=hold_marker('legacy'),
                      allow_held_write=allow_shared_lingnet_write,
                      dispatch_lease_status=lambda: leases.status(LEGACY_DISPATCH_RESOURCE))
    service.lingnet.startup()

    @service.app.get('/_runtime/health')
    def health():
        return {'identity': runtime_identity(), 'pid': os.getpid(), 'mode': 'independent'}

    # 浏览器 SSE 可以永久保持连接；重启只等待有限时间，随后关闭观察者，独立 worker 仍运行。
    server = uvicorn.Server(uvicorn.Config(service.app, host='127.0.0.1', port=PORT,
                                         loop='asyncio', access_log=False, timeout_graceful_shutdown=5))
    service.on_idle_exit = lambda: setattr(server, 'should_exit', True)
    threading.Thread(target=service.watch_restart, daemon=True).start()
    server.run()


def main():
    # Guard before loadenv: shared .env loading must never convert a pytest
    # child into a production daemon or let it claim the fixed service port.
    if os.environ.get('PYTEST_CURRENT_TEST') or os.environ.get('CODEYUN_ENV', '').lower() == 'test':
        raise RuntimeError('测试环境禁止启动持久灵网服务；请注入隔离运行服务')
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'xlproject' / 'src'))
    import xlproject.loadenv  # shared configuration must precede settings imports
    if '--worker' in sys.argv:
        run_worker()
        return
    from filelock import FileLock, Timeout
    from backend.core.settings import get_settings, ROOT_DIR
    from backend.core.services.launcher import no_window_subprocess_kwargs
    directory = get_settings().data_dir / 'lingnet'
    directory.mkdir(parents=True, exist_ok=True)
    try:
        with FileLock(str(directory / 'runtime-supervisor.lock'), timeout=0):
            while True:
                subprocess.run([sys.executable, '-m', 'backend.services.lingnet_daemon', '--worker'], cwd=ROOT_DIR,
                               check=False, **no_window_subprocess_kwargs())
                time.sleep(2)
    except Timeout:
        return


if __name__ == '__main__':
    main()
