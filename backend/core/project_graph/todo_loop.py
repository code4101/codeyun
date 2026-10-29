"""Resident graph todo scheduler (every 5 minutes, follows the backend lifespan).

Graphs: CODEYUN_TODO_GRAPHS (comma separated; default the shared todo graph).
Dry run unless CODEYUN_TODO_SCHEDULER_LIVE=1: only `[dry-run]` log lines.
Live dispatch supports device=mf only once a local delegation entry is wired
(`dispatch_local`); until then a live dispatch is postponed one hour and logged.
Last run: GET /api/project-graph/files/todos/scheduler.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)
INTERVAL_SECONDS = 300
STATUS: dict = {'lastRunAt': None, 'dryRun': True, 'ok': None, 'error': '', 'counts': {}, 'graphs': {}}


def graph_ids() -> list[int]:
    return [int(v) for v in os.environ.get('CODEYUN_TODO_GRAPHS', '823759660277147').split(',') if v.strip()]


def dry_run() -> bool:
    return os.environ.get('CODEYUN_TODO_SCHEDULER_LIVE', '').strip() != '1'


def lingnet_client(device: str):
    """LingNet device-agent client for a todo device. mf is this machine's own
    LingNet node (separate process, local port, its own token); other devices are
    configured peers: CODEYUN_TODO_DEVICE_PEERS='{"mac": "<peer id>", "imac": "<peer id>"}'.
    Tokens are read from the LingNet config and never logged."""
    import json
    from lingnet.config import ConfigStore
    from backend.core.devices.agent_client import RemoteDeviceAgentClient
    from backend.core.settings import get_settings
    store = ConfigStore(get_settings().data_dir / 'lingnet')
    if device == 'mf':
        node = store.node()
        url, token = f"http://127.0.0.1:{int(node.get('port') or 8790)}", node['token']
    else:
        peer_id = json.loads(os.environ.get('CODEYUN_TODO_DEVICE_PEERS', '{}') or '{}').get(device)
        if not peer_id:
            raise ValueError(f'未配置 {device} 对应的灵网对端')
        peer = store.peer(peer_id)
        url, token = peer['url'], peer['token']
    client = RemoteDeviceAgentClient(device)
    client.connection = lambda: (url, {'Authorization': 'Bearer ' + token, 'X-Device-Token': token}, None)
    return client


def dispatch(graph_id: int, decision: dict) -> None:
    """One delegation per due todo: title, body and node link, plus how to report back."""
    from backend.core.project_graph.todo_scheduler import delegation
    link = f'https://code4101.com/notes/project-graph?doc={graph_id}'
    payload = {'requester': {'kind': 'device', 'id': 'codeyun-todo-scheduler', 'display_name': '图上待办调度'},
               'request_type': 'delegate', 'title': f'图上待办：{decision["title"]}',
               'instruction': delegation(graph_id, decision, decision.get('body') or '', link),
               'context': {'graphId': graph_id, 'nodeId': decision['id']}}
    lingnet_client(decision['device']).request('POST', '/sessions', json=payload)


def resolve_live(graph_id: int, decision: dict, now: datetime, send=None) -> dict:
    """Live mode: send the delegation; a failure postpones one hour and is logged."""
    from backend.core.project_graph.todo_scheduler import next_full_hour
    if decision['action'] != 'dispatch':
        return decision
    reason = None
    try:
        (send or dispatch)(graph_id, decision)
    except Exception as exc:  # noqa: BLE001 - recorded on the node; retried next hour.
        reason = f'派发失败：{exc}'
    if reason is None:
        return decision
    at = next_full_hour(now)
    line = f'{now:%m-%d %H:%M} 顺延到 {at:%H:%M}：{reason}'
    return {**decision, 'action': 'postpone', 'line': line, 'ops': [
        {'op': 'update_todo', 'id': decision['id'], 'todo': {'nextTime': at.isoformat()}},
        {'op': 'append_todo_log', 'id': decision['id'], 'line': line}]}


async def tick(now: datetime | None = None) -> dict:
    from sqlmodel import Session
    from backend.api.project_graph_agent_view import commit_objects, load, ops_build
    from backend.core.project_graph import agent_view as view, todos, todo_scheduler
    from backend.db import engine
    from backend.models import GraphResource, User
    now = now or datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8)))
    live = not dry_run()
    counts: dict[str, int] = {}
    STATUS.update(lastRunAt=now.isoformat(), dryRun=not live, error='', ok=None)
    for graph_id in graph_ids():
        with Session(engine) as session:
            entry = session.get(GraphResource, graph_id)
            if entry is None or entry.deleted:
                STATUS['graphs'][str(graph_id)] = {'error': '导图不存在'}
                continue
            user = session.get(User, entry.owner_id)
            _, objects, _, created = await load(session, user, graph_id)
            nodes, edges = view.split(objects, created)
            decisions = todo_scheduler.plan(todos.due(nodes, edges, now), now, not live)
            for decision in decisions:
                decision['device'] = nodes[decision['id']].get('todo', {}).get('device')
                decision['body'] = view.to_markdown(nodes[decision['id']].get('details') or [])
                if live:
                    decision = resolve_live(graph_id, decision, now)
                await commit_objects(session, user, graph_id, ops_build(decision['ops']), None,
                                     f'todo-scheduler:{time.time_ns()}')
                counts[decision['action']] = counts.get(decision['action'], 0) + 1
            STATUS['graphs'][str(graph_id)] = {'due': len(decisions), 'actions': [d['line'] for d in decisions]}
    STATUS.update(counts=counts, ok=True)
    return STATUS


async def scheduler_loop():
    while True:
        try:
            await tick()
        except Exception as exc:  # noqa: BLE001 - a failed tick never stops the loop.
            STATUS.update(ok=False, error=f'{type(exc).__name__}: {exc}')
            logger.exception('graph todo scheduler tick failed')
        await asyncio.sleep(INTERVAL_SECONDS)
