"""Graph todos ("接力"): an ordinary node plus a `todo` field; prerequisites are
edges labelled 前置 (upstream → downstream).

todo = {status: todo|doing|done|paused, device: mf|imac|mac|human|None,
        nextTime: ISO-8601 absolute time | None, window: {start: "HH:MM", end: "HH:MM"} | None,
        priority: int}

No recurrence field: whoever executes a todo writes back `done` or the next
`nextTime` (the fanxiu next_time convention). Pure functions; no I/O.
"""
from __future__ import annotations

import re
from datetime import datetime, time
from typing import Any

# 待办 / 进行中 / 搁置 / 并入 / 不做 / 完成 (gallery group order). Only `todo` is ever scheduled.
STATUSES = ('todo', 'doing', 'shelved', 'merged', 'dropped', 'done')
LEGACY_STATUSES = {'paused': 'shelved'}
DEVICES = ('mf', 'imac', 'mac', 'human')
PREREQUISITE_LABEL = '前置'
DEFAULT = {'status': 'todo', 'device': None, 'nextTime': None, 'window': None, 'priority': 0}
_CLOCK = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')


def parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('nextTime 必须是带时区的绝对时间')
    return parsed


def validate_todo(value: Any) -> dict:
    """A complete, normalized todo; ValueError names the offending field."""
    if not isinstance(value, dict) or set(value) - set(DEFAULT):
        raise ValueError(f'todo 只允许字段：{"、".join(DEFAULT)}')
    todo = {**DEFAULT, **value}
    todo['status'] = LEGACY_STATUSES.get(todo['status'], todo['status'])
    if todo['status'] not in STATUSES:
        raise ValueError(f'todo.status 只能是 {"/".join(STATUSES)}')
    if todo['device'] is not None and todo['device'] not in DEVICES:
        raise ValueError(f'todo.device 只能是 {"/".join(DEVICES)} 或 null')
    if todo['nextTime'] is not None:
        if not isinstance(todo['nextTime'], str):
            raise ValueError('todo.nextTime 必须是 ISO 时间字符串或 null')
        try:
            parse_time(todo['nextTime'])
        except ValueError as exc:
            raise ValueError(f'todo.nextTime 无效：{exc}') from exc
    window = todo['window']
    if window is not None and (not isinstance(window, dict) or set(window) != {'start', 'end'}
                               or not all(isinstance(window[k], str) and _CLOCK.match(window[k]) for k in ('start', 'end'))):
        raise ValueError('todo.window 必须是 {start: "HH:MM", end: "HH:MM"} 或 null')
    if isinstance(todo['priority'], bool) or not isinstance(todo['priority'], int):
        raise ValueError('todo.priority 必须是整数')
    return todo


def patch_todo(current: dict | None, patch: dict | None) -> dict | None:
    """Partial update; `None` removes the todo from the node."""
    if patch is None:
        return None
    if not isinstance(patch, dict):
        raise ValueError('todo 补丁必须是对象或 null')
    return validate_todo({**(current or {}), **patch})


def in_window(window: dict | None, moment: datetime) -> bool:
    """Whether `moment` (local clock of its timezone) is inside the daily window;
    a window may cross midnight (22:00–02:00)."""
    if not window:
        return True
    start, end = (time.fromisoformat(window[key]) for key in ('start', 'end'))
    clock = moment.timetz().replace(tzinfo=None)
    return start <= clock < end if start <= end else clock >= start or clock < end


def due(nodes: dict[str, dict], edges: list[dict], now: datetime) -> list[dict]:
    """Todos with status=todo and nextTime <= now, each with its prerequisites
    (incoming 前置 edges) and whether all are done and the window is open."""
    upstream: dict[str, list[str]] = {}
    for edge in edges:
        if (edge.get('label') or '').strip() == PREREQUISITE_LABEL:
            upstream.setdefault(edge['target'], []).append(edge['source'])
    result = []
    for node_id, node in nodes.items():
        todo = node.get('todo')
        if not isinstance(todo, dict) or todo.get('status') != 'todo' or not todo.get('nextTime'):
            continue
        try:
            when = parse_time(todo['nextTime'])
        except ValueError:
            continue
        if when > now:
            continue
        prerequisites = []
        for source in upstream.get(node_id, []):
            source_todo = (nodes.get(source) or {}).get('todo') or {}
            prerequisites.append({'id': source, 'title': str((nodes.get(source) or {}).get('text') or ''),
                                  'status': source_todo.get('status'), 'done': source_todo.get('status') == 'done'})
        result.append({'id': node_id, 'title': str(node.get('text') or ''), 'todo': todo,
                       'prerequisites': prerequisites, 'ready': all(item['done'] for item in prerequisites),
                       'inWindow': in_window(todo.get('window'), now.astimezone(when.tzinfo))})
    result.sort(key=lambda item: (-int(item['todo'].get('priority') or 0), item['todo']['nextTime'], item['id']))
    return result
