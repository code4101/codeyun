import pytest

from scripts.runtime.lingnet_supplier import KINDS, Bindings, plan, resolve, restore_plan


def test_resolve_uses_actual_label_not_order_or_slug():
    item = dict(id='custom-legacy', label='OpenCode Go3 qq.com', provider='opencode-go')
    assert resolve({'custom-legacy': item}, 'GO3') == 'custom-legacy'
    with pytest.raises(ValueError):
        resolve({'a': item, 'b': item}, 'go3')


def test_mixed_route_roundtrip_preserves_unrelated_channels_and_new_edits():
    route = dict(kind='route', id='@DeepSeek', value={'codex': ['b', 'a', 'c'], 'api': ['other']})
    session = dict(kind='session', ai='codex', id='one', value='a', model='flash')
    existing = dict(session, id='two', value='c')
    queue = dict(session, kind='queue', item='queued')
    journal = plan([route, session, existing, queue], {'a', 'b'}, 'c', KINDS)
    assert len(journal) == 3
    assert journal[0]['after'] == {'codex': ['c'], 'api': ['other']}
    live = [dict(route, value=journal[0]['after']), dict(session, value='c'), existing]
    assert not plan(live, {'a', 'b'}, 'c', KINDS)
    reverse, skipped = restore_plan(live, journal)
    assert [x['after'] for x in reverse] == [route['value'], 'a']
    assert sum(skipped.values()) == 1
    live[1]['model'] = 'pro'
    assert len(restore_plan(live, journal)[0]) == 1
    assert not restore_plan([route, session, existing, queue], journal)[0]


def test_queue_switch_requires_compatible_session_and_quota():
    store = Bindings.__new__(Bindings)
    store.catalog = {('codex', 'b'): {'models': ['flash']}}
    store.resources = {'b': {'models': ['flash']}}
    store.quota = {'b': 'available'}
    session = dict(kind='session', ai='codex', id='one', value='a', model='flash')
    rows = [session, dict(session, kind='queue', item='queued')]
    assert store.validate(rows, plan(rows, {'a'}, 'b', ['queue']))
    changes = plan(rows, {'a'}, 'b', KINDS)
    assert not store.validate(rows, changes)
    store.quota['b'] = 'exhausted'
    assert store.validate(rows, changes)
    store.quota.clear()
    store.catalog.clear()
    assert store.validate(rows, changes)


def test_bench_preserves_explicit_resource_and_rejects_stale_switch(tmp_path, monkeypatch):
    from backend.standard.bench import store
    monkeypatch.setattr(store, 'agents_file', lambda: tmp_path / 'agents.json')
    store.save_agents([dict(id='one', harness='codex', resource='go3', model='flash')])
    store.switch_agent_resource('one', 'go3', 'custom-opencode-go', 'flash')
    resources = [dict(id=rid, models=['flash']) for rid in ('custom-opencode-go-go2', 'custom-opencode-go')]
    assert store.reconcile_agents({'harnesses': [dict(id='codex', resources=resources)]})[0]['resource'] == 'custom-opencode-go'
    with pytest.raises(ValueError):
        store.switch_agent_resource('one', 'go3', 'other', 'flash')


def test_apply_and_restore_use_the_same_receipt_without_overwriting_later_edits(tmp_path):
    from collections import Counter
    from contextlib import nullcontext
    from types import SimpleNamespace
    from scripts.runtime.lingnet_supplier import execute

    class Store(Bindings):
        def __init__(self):
            self.resources = {rid: dict(id=rid, label=rid, models=['flash']) for rid in 'abc'}
            self.held = Counter()
            self.live = {'one': 'a', 'two': 'b', 'keep': 'c'}

        def snapshot(self):
            return [dict(kind='bench', id=k, ai='codex', value=v, model='flash') for k, v in self.live.items()]

        def write(self, change):
            self.live[change['id']] = change['after']

    store = Store()
    tmp_path = tmp_path / 'receipts'
    lease = SimpleNamespace(fence=nullcontext, progress=lambda: None)
    args = SimpleNamespace(action='switch', sources=['a', 'b'], to='c', only=KINDS, apply=False, details=False)
    assert execute(store, args, tmp_path, lease) == 0
    assert not tmp_path.exists()
    args.apply = True
    assert execute(store, args, tmp_path, lease) == 0
    assert set(store.live.values()) == {'c'}
    store.live['two'] = 'a'
    args.action = 'restore'
    args.receipt = next(tmp_path.glob('*.jsonl')).stem
    assert execute(store, args, tmp_path, lease) == 0
    assert store.live == {'one': 'a', 'two': 'a', 'keep': 'c'}
