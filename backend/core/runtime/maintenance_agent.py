"""Route engineering incidents to its bound LingNet conversation, without launching another AI."""
from __future__ import annotations

import httpx


def maintenance_binding(name: str) -> dict | None:
    from backend.core.settings import get_settings
    from lingnet.store import Store
    store = Store(get_settings().data_dir / 'lingnet' / 'lingnet.db')
    return next((row for row in store.maintenance_agents() if row['name'] == name and row.get('enabled')), None)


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
