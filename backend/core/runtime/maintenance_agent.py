"""Route engineering incidents to its bound LingNet conversation, without launching another AI."""
from __future__ import annotations

import httpx


def maintenance_binding(name: str) -> dict | None:
    from backend.core.settings import get_settings
    from lingnet.store import Store
    store = Store(get_settings().data_dir / 'lingnet' / 'lingnet.db')
    binding = next((row for row in store.maintenance_agents() if row['name'] == name), None)
    if binding:
        from types import SimpleNamespace
        from lingnet.maintainers import Maintainers
        binding = {**binding, 'session_id': Maintainers(SimpleNamespace(store=store)).current(binding)}
    return binding


def notify_maintenance_agent(name: str, reason: str) -> dict:
    from backend.core.access.auth import create_local_owner_session
    from backend.core.runtime.lingnet_service import ensure_runtime, BASE
    ensure_runtime()
    session = create_local_owner_session(username='code4101', expires_minutes=10)
    with httpx.Client(trust_env=False, timeout=15) as client:
        response = client.post(BASE + f'/api/lingnet/admin/maintainers/{name}/wake',
            headers={'Authorization': 'Bearer ' + session['access_token']}, json={'reason': reason})
        response.raise_for_status()
        return response.json()


def maintenance_caller_identity(name: str) -> dict | None:
    import psutil
    from backend.core.settings import get_settings
    from lingnet.store import Store
    store = Store(get_settings().data_dir / 'lingnet' / 'lingnet.db')
    binding = maintenance_binding(name)
    if not binding:
        return None
    session_id = binding['session_id']
    owner = store.chat_execution_owner('codex', session_id)
    if not owner:
        return None
    try:
        process = next((process for process in psutil.Process().parents() if process.pid == owner['pid']), None)
        if process is None or process.create_time() > owner['started_at'] + 60:
            return None
        return {'maintenance_agent': name, 'session_id': session_id, 'run_id': owner['run_id'],
                'child': {'pid': process.pid, 'created': process.create_time()}}
    except psutil.Error:
        return None
