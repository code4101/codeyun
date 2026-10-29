"""Graph todo scheduler ("接力"): decide, per due todo, postpone or dispatch.

Rules (fanxiu next_time semantics, no recurrence field):
- prerequisites (incoming 前置 edges) not all done → nextTime = next full hour;
- ready but outside its daily window → nextTime = the next window start;
- ready and inside the window → device agent: status=doing, nextTime=None and a
  delegation; device=human: a reminder only (logged), status=doing;
  no device → postponed one hour with a log line.
Every action appends a short line to the node's `todoLog` (last 20 kept).
Dry run (default) logs what would happen and changes nothing else.
"""
from __future__ import annotations

from datetime import datetime, timedelta, time

LOG_LIMIT = 20


def next_full_hour(now: datetime) -> datetime:
    return now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


def next_window_start(window: dict, now: datetime) -> datetime:
    start = time.fromisoformat(window['start'])
    candidate = now.replace(hour=start.hour, minute=start.minute, second=0, microsecond=0)
    return candidate if candidate > now else candidate + timedelta(days=1)


def decide(item: dict, now: datetime) -> dict:
    """One due item (todos.due) → {action, todo patch | None, log}."""
    todo = item['todo']
    local = now.astimezone(datetime.fromisoformat(todo['nextTime'].replace('Z', '+00:00')).tzinfo)
    stamp = local.strftime('%m-%d %H:%M')
    if not item['ready']:
        waiting = '、'.join(p['title'] or p['id'][:8] for p in item['prerequisites'] if not p['done'])
        at = next_full_hour(local)
        return {'action': 'postpone', 'patch': {'nextTime': at.isoformat()}, 'log': f'{stamp} 顺延到 {at:%H:%M}：前置未完成（{waiting}）'}
    if not item['inWindow']:
        at = next_window_start(todo['window'], local)
        return {'action': 'postpone', 'patch': {'nextTime': at.isoformat()}, 'log': f'{stamp} 顺延到 {at:%m-%d %H:%M}：不在时间窗'}
    device = todo.get('device')
    if device is None:
        at = next_full_hour(local)
        return {'action': 'postpone', 'patch': {'nextTime': at.isoformat()}, 'log': f'{stamp} 顺延到 {at:%H:%M}：未指定执行设备'}
    if device == 'human':
        return {'action': 'remind', 'patch': {'status': 'doing', 'nextTime': None}, 'log': f'{stamp} 提醒用户处理'}
    return {'action': 'dispatch', 'patch': {'status': 'doing', 'nextTime': None}, 'log': f'{stamp} 派发给 {device}'}


def append_log(log: list | None, line: str) -> list:
    """Last LOG_LIMIT lines; a line repeating the previous action and reason
    (text after the leading 'MM-DD HH:MM ' stamp) only refreshes that line's time."""
    log = list(log or [])
    if log and log[-1][12:] == line[12:]:
        log[-1] = line
        return log[-LOG_LIMIT:]
    return [*log, line][-LOG_LIMIT:]


def delegation(graph_id: int, item: dict, body: str, link: str) -> str:
    """The instruction sent to the device agent."""
    return (f'【图上待办】{item["title"]}\n节点：{link}\n\n{body.strip()}\n\n'
            f'完成后请用 pgraph 接口写回：PATCH /api/project-graph/files/{graph_id}/agent/nodes/{item["id"]} '
            '{"todo": {"status": "done"}}；若需下次再做，写 {"todo": {"status": "todo", "nextTime": "<ISO 时间>"}}。'
            '会改数据、花钱或对外发消息的步骤请先停下请示。')


def plan(items: list[dict], now: datetime, dry_run: bool = True) -> list[dict]:
    """Ops for one tick. Dry run only withholds dispatch and reminders (the
    scheduler's own postponing still writes nextTime, so a waiting todo is not
    re-evaluated and re-logged every tick); withheld lines are marked [dry-run]."""
    result = []
    for item in items:
        decision = decide(item, now)
        withheld = dry_run and decision['action'] in ('dispatch', 'remind')
        line = decision['log'][:12] + ('[dry-run] ' if withheld else '') + decision['log'][12:]
        ops = [{'op': 'append_todo_log', 'id': item['id'], 'line': line}]
        if not withheld:
            ops.insert(0, {'op': 'update_todo', 'id': item['id'], 'todo': decision['patch']})
        result.append({**decision, 'id': item['id'], 'title': item['title'], 'ops': ops, 'line': line, 'withheld': withheld})
    return result
