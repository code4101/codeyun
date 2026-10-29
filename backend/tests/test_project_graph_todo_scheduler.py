"""Graph todo scheduler: decisions with an injected now (pure)."""
from datetime import datetime, timedelta, timezone

from backend.core.project_graph import todo_scheduler as sched
from backend.core.project_graph.ops import compile_ops
from backend.core.project_graph import agent_view as view

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 10, 29, 22, 5, tzinfo=TZ)


def item(ready=True, in_window=True, device='mf', window=None):
    todo = {'status': 'todo', 'device': device, 'nextTime': '2026-10-29T22:00:00+08:00', 'window': window, 'priority': 0}
    return {'id': 'n1', 'title': '朋友圈', 'todo': todo, 'ready': ready, 'inWindow': in_window,
            'prerequisites': [{'id': 'p', 'title': '核心收发', 'status': 'done' if ready else 'doing', 'done': ready}]}


def test_postpone_dispatch_remind():
    d = sched.decide(item(ready=False), NOW)
    assert d['action'] == 'postpone' and d['patch'] == {'nextTime': '2026-10-29T23:00:00+08:00'} and '核心收发' in d['log']
    d = sched.decide(item(in_window=False, window={'start': '22:00', 'end': '02:00'}), NOW.replace(hour=12))
    assert d['patch']['nextTime'] == '2026-10-29T22:00:00+08:00'
    d = sched.decide(item(in_window=False, window={'start': '09:00', 'end': '18:00'}), NOW)
    assert d['patch']['nextTime'] == '2026-10-30T09:00:00+08:00'
    assert sched.decide(item(), NOW)['action'] == 'dispatch'
    assert sched.decide(item(), NOW)['patch'] == {'status': 'doing', 'nextTime': None}
    assert sched.decide(item(device='human'), NOW)['action'] == 'remind'
    assert sched.decide(item(device=None), NOW)['action'] == 'postpone'


def test_dry_run_withholds_only_dispatch_and_logs_are_deduplicated():
    postponed = sched.plan([item(ready=False)], NOW, dry_run=True)[0]
    assert [op['op'] for op in postponed['ops']] == ['update_todo', 'append_todo_log'], 'postponing still writes nextTime'
    withheld = sched.plan([item()], NOW, dry_run=True)[0]
    assert [op['op'] for op in withheld['ops']] == ['append_todo_log'] and '[dry-run] 派发给 mf' in withheld['line']
    live = sched.plan([item()], NOW, dry_run=False)[0]
    assert [op['op'] for op in live['ops']] == ['update_todo', 'append_todo_log'] and '[dry-run]' not in live['line']
    log = sched.append_log([], '10-29 22:05 [dry-run] 派发给 mf')
    log = sched.append_log(log, '10-29 22:10 [dry-run] 派发给 mf')
    assert log == ['10-29 22:10 [dry-run] 派发给 mf'], 'same action and reason only refreshes the time'
    log = []
    for index in range(25):
        log = sched.append_log(log, f'10-29 22:{index:02d} line {index}')
    assert len(log) == 20 and log[0].endswith('line 5')
    assert '完成后请用 pgraph 接口写回' in sched.delegation(1, item(), '正文', 'https://x')


def test_append_todo_log_op_keeps_twenty_lines_outside_the_body():
    node = view.new_node('n1', '待办', [], 0, 0, 1)
    objects = {'n1': node, '@order': {'value': ['n1']}}
    for index in range(22):
        changes, _ = compile_ops(objects, [{'op': 'append_todo_log', 'id': 'n1', 'line': f'10-29 22:{index:02d} line {index}'}], 5)
        objects['n1'] = changes['n1']
    assert objects['n1']['todoLog'][0].endswith('line 2') and len(objects['n1']['todoLog']) == 20
    assert objects['n1']['details'] == [], 'the body is untouched'


def test_live_mode_sends_one_delegation_and_postpones_on_failure():
    from backend.core.project_graph.todo_loop import resolve_live
    sent = []
    decision = {**sched.plan([item(device='imac')], NOW, dry_run=False)[0], 'device': 'imac', 'body': '正文'}
    assert resolve_live(1, decision, NOW, send=lambda g, d: sent.append((g, d['id'], d['device']))) == decision
    assert sent == [(1, 'n1', 'imac')]
    def offline(graph_id, decision):
        raise RuntimeError('远端灵网节点 HTTP 502')
    failed = resolve_live(1, {**decision, 'device': 'mf'}, NOW, send=offline)
    assert failed['action'] == 'postpone' and '派发失败：远端灵网节点 HTTP 502' in failed['line']
    assert failed['ops'][0] == {'op': 'update_todo', 'id': 'n1', 'todo': {'nextTime': '2026-10-29T23:00:00+08:00'}}
    assert resolve_live(1, {**sched.plan([item(ready=False)], NOW, dry_run=False)[0], 'device': 'mf'}, NOW, send=offline)['action'] == 'postpone'
