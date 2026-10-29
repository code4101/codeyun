"""Graph todos ("接力"): field validation, partial updates, due query (pure)."""
from datetime import datetime, timedelta, timezone

import pytest

from backend.core.project_graph import agent_view as view
from backend.core.project_graph import todos
from backend.core.project_graph.ops import compile_ops

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 10, 29, 23, 30, tzinfo=TZ)


def node(node_id, text, todo=None):
    value = view.new_node(node_id, text, [], 0, 0, 1)
    return value | ({'todo': todo} if todo is not None else {})


def test_validate_and_patch():
    full = todos.validate_todo({'status': 'doing', 'device': 'mf'})
    assert full == {'status': 'doing', 'device': 'mf', 'nextTime': None, 'window': None, 'priority': 0}
    patched = todos.patch_todo(full, {'status': 'done', 'window': {'start': '22:00', 'end': '02:00'}})
    assert patched['status'] == 'done' and patched['device'] == 'mf' and patched['window'] == {'start': '22:00', 'end': '02:00'}
    assert todos.patch_todo(full, None) is None
    for bad in ({'status': 'later'}, {'device': 'pc'}, {'nextTime': '2026-10-29T22:00:00'}, {'nextTime': 'tomorrow'},
                {'window': {'start': '25:00', 'end': '02:00'}}, {'priority': '1'}, {'color': 'red'}):
        with pytest.raises(ValueError):
            todos.validate_todo(bad)


def test_window_crosses_midnight():
    window = {'start': '22:00', 'end': '02:00'}
    assert todos.in_window(window, NOW) and todos.in_window(window, NOW.replace(hour=1))
    assert not todos.in_window(window, NOW.replace(hour=12)) and todos.in_window(None, NOW)


def test_due_lists_prerequisites_and_readiness():
    past = (NOW - timedelta(minutes=5)).isoformat()
    nodes = {
        'core': node('core', '核心收发', {'status': 'doing', 'device': 'mf'}),
        'moments': node('moments', '朋友圈', todos.validate_todo({'status': 'todo', 'device': 'mf', 'nextTime': past, 'priority': 2})),
        'official': node('official', '公众号', todos.validate_todo({'status': 'todo', 'nextTime': past,
                                                                   'window': {'start': '09:00', 'end': '18:00'}})),
        'later': node('later', '以后', todos.validate_todo({'status': 'todo', 'nextTime': (NOW + timedelta(hours=1)).isoformat()})),
        'paused': node('paused', '暂停', todos.validate_todo({'status': 'paused', 'nextTime': past})),
    }
    edges = [{'id': 'e1', 'source': 'core', 'target': 'moments', 'label': '前置'},
             {'id': 'e2', 'source': 'core', 'target': 'official', 'label': '前置'},
             {'id': 'e3', 'source': 'moments', 'target': 'official', 'label': '相关'}]
    items = todos.due(nodes, edges, NOW)
    assert [item['id'] for item in items] == ['moments', 'official'], 'priority first; future and paused excluded'
    assert items[0]['prerequisites'] == [{'id': 'core', 'title': '核心收发', 'status': 'doing', 'done': False}]
    assert items[0]['ready'] is False and items[0]['inWindow'] is True
    assert items[1]['inWindow'] is False, 'outside 09:00–18:00'
    nodes['core']['todo'] = {**nodes['core']['todo'], 'status': 'done'}
    assert todos.due(nodes, edges, NOW)[0]['ready'] is True


def test_update_todo_op_patches_and_removes():
    objects = {'n': node('n', '待办'), '@order': {'value': ['n']}}
    changes, results = compile_ops(objects, [{'op': 'update_todo', 'id': 'n', 'todo': {'status': 'todo', 'device': 'mac'}}], 5)
    assert changes['n']['todo']['device'] == 'mac' and results[0]['changed'] is True
    objects['n'] = changes['n']
    changes, _ = compile_ops(objects, [{'op': 'update_todo', 'id': 'n', 'todo': {'status': 'done'}}], 6)
    assert changes['n']['todo'] == {**objects['n']['todo'], 'status': 'done'}
    objects['n'] = changes['n']
    changes, _ = compile_ops(objects, [{'op': 'update_todo', 'id': 'n', 'todo': None}], 7)
    assert 'todo' not in changes['n']
    with pytest.raises(ValueError):
        compile_ops(objects, [{'op': 'update_todo', 'id': 'n', 'todo': {'status': 'x'}}], 8)
    listed = view.node_list({**objects, 'm': node('m', '普通')}, lambda i, n: [], todo_only=True)
    assert [item['id'] for item in listed['items']] == ['n'] and listed['items'][0]['todo']['status'] == 'done'
