"""Route engineering incidents to its bound LingNet trigger, without launching another AI."""
from __future__ import annotations

import httpx

from backend.core.runtime.lingnet_service import MOUNT, ORIGIN


def _client() -> httpx.Client:
    return httpx.Client(trust_env=False, timeout=15)


def _token() -> str:
    from backend.core.access.auth import create_local_owner_session
    return create_local_owner_session(username='code4101', expires_minutes=10)['access_token']


def maintenance_binding(name: str) -> dict | None:
    """A named trigger is the one binding between an engineering role and its session."""
    try:
        with _client() as client:
            response = client.get(ORIGIN + MOUNT + '/api/session-triggers',
                                  headers={'Authorization': 'Bearer ' + _token()})
            response.raise_for_status()
            rules = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(rules, list):
        return None
    rule = next((row for row in rules if isinstance(row, dict) and row.get('name') == name), None)
    if rule is None or not isinstance(rule.get('ai'), str) or not isinstance(rule.get('session_id'), str):
        return None
    return {**rule, 'session_id': rule['session_id']}


def notify_maintenance_agent(name: str, reason: str) -> dict:
    binding = maintenance_binding(name)
    if binding is None:
        raise LookupError(f'灵网没有绑定维护会话：{name}')
    with _client() as client:
        response = client.post(
            ORIGIN + MOUNT + f"/api/sessions/{binding['ai']}/{binding['session_id']}/triggers/{name}/wake",
            headers={'Authorization': 'Bearer ' + _token()}, json={'reason': reason})
        response.raise_for_status()
        return response.json()


def maintenance_running(name: str) -> bool:
    binding = maintenance_binding(name)
    if binding is None:
        return False
    try:
        with _client() as client:
            response = client.get(
                ORIGIN + MOUNT + f"/api/sessions/{binding['ai']}/{binding['session_id']}/execution-owner",
                headers={'Authorization': 'Bearer ' + _token()})
            return response.status_code == 200
    except httpx.HTTPError:
        return False


def maintenance_caller_identity(name: str) -> dict | None:
    """Only the bound session's live native child may claim engineering ownership."""
    import psutil

    binding = maintenance_binding(name)
    if not binding:
        return None
    try:
        with _client() as client:
            response = client.get(
                ORIGIN + MOUNT + f"/api/sessions/{binding['ai']}/{binding['session_id']}/execution-owner",
                headers={'Authorization': 'Bearer ' + _token()})
            if response.status_code == 404:
                return None
            response.raise_for_status()
            pid = response.json().get('pid')
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        owner = psutil.Process(pid)
        process = next((process for process in psutil.Process().parents() if process.pid == pid), None)
        if process is None or process.create_time() > owner.create_time() + 60:
            return None
        return {'maintenance_agent': name, 'session_id': binding['session_id'],
                'run_id': f"{binding['ai']}/{binding['session_id']}",
                'child': {'pid': process.pid, 'created': process.create_time()}}
    except psutil.Error:
        return None
