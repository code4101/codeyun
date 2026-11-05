from pathlib import Path

from backend.core.skilldep_materials.resume_queue import LOGIN_NOTE, mark_login_partial


class Hub:
    device_id, device_name = 'dev', 'Dev'

    def __init__(self):
        self.recs = {}

    def register(self, mid, rec):
        self.recs[mid] = rec

    def acquisitions(self, mid):
        return [self.recs[mid]] if mid in self.recs else []


def test_login_hit_stays_partial_with_note_once():
    hub = Hub()
    rec = {'device_id': 'dev', 'status': 'partial', 'path': 'F:/x', 'size_bytes': 5, 'manifest_path': 'F:/m.json',
           'manifest_sha256': 'ab', 'availability': 'windows_local', 'scope': {'items': 3, 'note': '停止：验证码页'}}
    item = {'material_id': 'sd-1', 'record': rec}
    res = mark_login_partial(hub, item)
    got = hub.recs['sd-1']
    assert res['registered'] and got['status'] == 'partial' and got['path'] == 'F:/x'
    assert got['scope'] == {'items': 3, 'note': f'停止：验证码页；{LOGIN_NOTE}'}
    again = mark_login_partial(hub, {'material_id': 'sd-1', 'record': got})
    assert again['skipped']


def test_load_adapter_repairs_unescaped_windows_paths(tmp_path):
    from backend.core.skilldep_materials.resume_queue import adapter_ready, load_adapter
    bad = tmp_path / 'sd-1.json'
    bad.write_text(r'{"argv": ["C:\home\x\.venv\Scripts\python.exe", "-m", "m"]}', encoding='utf-8')
    assert load_adapter(bad) == ['C:/home/x/.venv/Scripts/python.exe', '-m', 'm']
    assert load_adapter(bad) == ['C:/home/x/.venv/Scripts/python.exe', '-m', 'm']  # rewritten as valid JSON
    (tmp_path / 'adapters').mkdir()
    junk = tmp_path / 'adapters' / 'sd-2.json'
    junk.write_text('{"argv": []}', encoding='utf-8')
    assert not adapter_ready(tmp_path, 'sd-2') and (tmp_path / 'adapters' / 'sd-2.invalid.json').is_file()


def test_alive_rejects_reused_pid():
    import os, time
    from backend.core.skilldep_materials.resume_queue import _alive, _create_time
    me = os.getpid()
    assert _alive(me, _create_time(me)) and not _alive(me, _create_time(me) - 100)
    assert not _alive(me, None, '2000-01-01T00:00:00+08:00') and not _alive(None)


def test_tick_dispatch_error_is_isolated_and_logged(tmp_path, monkeypatch):
    from backend.core.skilldep_materials import resume_queue as rq
    monkeypatch.setattr(rq, 'queue_dir', lambda: tmp_path)
    items = [{'material_id': f'sd-{i}', 'name': n, 'site': n, 'url': f'https://{n}.com', 'tier': 'config', 'reason': '',
              'status': 'partial', 'have_bytes': 1, 'size_mb_est': 1, 'over_cap': False, 'priority': 1,
              'blocked': None, 'scope_note': '', 'live_pids': [], 'queue': {}, 'record': {}}
             for i, n in enumerate(['bad', 'good'])]
    monkeypatch.setattr(rq, 'scan', lambda hub, root: {'scanned_at': 'x', 'items': items})
    monkeypatch.setattr(rq, 'reconcile', lambda hub, report, dry_run=False: [])
    monkeypatch.setattr(rq, 'adapter_ready', lambda root, mid: False)
    monkeypatch.setattr(rq, 'config_for', lambda mid: tmp_path / 'c.json')

    def argv(it, root, cap):
        if it['site'] == 'bad':
            raise ValueError('broken adapter')
        return ['x']
    monkeypatch.setattr(rq, '_resume_argv', argv)
    monkeypatch.setattr(rq, '_spawn', lambda argv, log, stdin=None: 4242)  # detached: tick never waits on it
    out = rq.tick(hub=object())
    assert [s['material_id'] for s in out['started']] == ['sd-1'] and out['errors'][0]['material_id'] == 'sd-0'
    state = rq._rj(tmp_path / 'state.json', {})
    assert state['materials']['sd-0']['failures'] == 1 and state['materials']['sd-1']['running']
    assert (tmp_path / 'queue.jsonl').read_text(encoding='utf-8').count('"event": "tick"') == 1


def _item(mid, site, tier):
    return {'material_id': mid, 'name': site, 'site': site, 'url': f'https://{site}.com', 'tier': tier, 'reason': '',
            'status': 'partial', 'have_bytes': 1, 'size_mb_est': 1, 'over_cap': False, 'priority': 1,
            'blocked': None, 'scope_note': '', 'live_pids': [], 'queue': {}, 'record': {}}


def test_missing_adapter_waits_for_development_without_agent(tmp_path, monkeypatch):
    from backend.core.skilldep_materials import resume_queue as rq
    monkeypatch.setattr(rq, '_spawn', lambda *a, **k: (_ for _ in ()).throw(AssertionError('agent started')))
    st = {'failures': 1}
    for _ in range(3):
        assert rq.dispatch(_item('sd-1', 'a', 'adapter'), st, tmp_path, rq.DEFAULTS,
                           busy_sites=set(), crawls=0, writers=0) is None
    assert st['needs_development'] and st['failures'] == 1


def test_auto_finalize_model_tier_chain(tmp_path):
    import pytest
    from backend.core.skilldep_materials.auto_finalize_queue import build_command, model_tier
    assert [model_tier(n) for n in range(4)] == ['api'] * 4
    prompt = tmp_path / 'p.md'
    prompt.write_text('x', encoding='utf-8')
    assert 'backend.core.skilldep_materials.api_finalize' in build_command({'tier': 'api', 'material_id': 'sd-one', 'local_dir': str(tmp_path)}, prompt)
    for stale in ('ds', 'sonnet'):
        with pytest.raises(ValueError, match='API'):
            build_command({'tier': stale}, prompt)


def test_passed_trial_goes_to_crawl(tmp_path, monkeypatch):
    import json
    from backend.core.skilldep_materials import resume_queue as rq
    (tmp_path / 'adapters').mkdir()
    (tmp_path / 'adapters' / 'sd-1.json').write_text(json.dumps({'argv': ['py', '-m', 'x']}), encoding='utf-8')
    monkeypatch.setattr(rq, '_spawn', lambda argv, log, stdin=None, header=True: 7)
    monkeypatch.setattr(rq, '_create_time', lambda pid: None)
    st = {'verify': 'passed', 'writer': 'ds'}
    out = rq.dispatch(_item('sd-1', 'a', 'config'), st, tmp_path, rq.DEFAULTS, busy_sites=set(), crawls=0, writers=0)
    assert out['kind'] == 'crawl'


def test_judge_trial_output(tmp_path):
    from backend.core.skilldep_materials.resume_queue import judge_trial_output
    good = tmp_path / 'a.json'
    good.write_text('{"items": [1, 2]}', encoding='utf-8')
    page = tmp_path / 'b.html'
    page.write_text('<html><body>' + ' '.join(f'正文{i}' for i in range(40)) + '</body></html>', encoding='utf-8')
    assert judge_trial_output([good, page])[0]
    bad = tmp_path / 'c.json'
    bad.write_text('{broken', encoding='utf-8')
    login = tmp_path / 'd.html'
    login.write_text('<html><body>请先登录 ' + 'x ' * 30 + '</body></html>', encoding='utf-8')
    empty = tmp_path / 'e.html'
    empty.write_text('<html><body></body></html>', encoding='utf-8')
    ok, reason = judge_trial_output([bad, login, empty])
    assert not ok and 'JSON 非法' in reason and '登录' in reason and '空 HTML' in reason
    assert judge_trial_output([]) == (False, '试跑无产出文件')


def test_legacy_writer_flags_cannot_switch_provider_or_bypass_retry_limit(tmp_path):
    import pytest
    from backend.core.skilldep_materials import resume_queue as rq
    cfg = {**rq.DEFAULTS}
    st = {'failures': 3, 'openai_failed': True}
    assert rq.stopped(st, cfg) and rq.next_writer(st) == 'openai'
    st['ds_failed'] = True
    assert rq.stopped(st, cfg) and rq.next_writer(st) == 'openai'
    st['sonnet_failed'] = True
    assert rq.stopped(st, cfg)
    assert rq.stopped({'failures': 3}, cfg) and not rq.stopped({'failures': 2}, cfg)
    with pytest.raises(ValueError, match='API'):
        rq.writer_command('openai', tmp_path / 'p.md')
    assert rq.next_writer({'failures': 1, 'openai_failed': True}) == 'openai'
    for stale in ('ds', 'sonnet'):
        with pytest.raises(ValueError, match='API'):
            rq.writer_command(stale, tmp_path / 'p.md')


def test_openai_writer_profile_uses_stronger_model():
    from backend.core.agents.cli import openai_profile
    from backend.core.agents.policy import load_config
    res = load_config()['resources']['openai']
    writer = openai_profile(res, 'writer')
    assert writer['primary']['model'] == 'gpt-6.1-sol' and writer['reasoning_effort'] == 'medium'
    assert openai_profile(res, '') is res and res['reasoning_effort'] == 'low'


def test_maintenance_retry_is_targeted_and_rejects_live_or_ineligible_sources(tmp_path, monkeypatch):
    import json
    import pytest
    from backend.core.skilldep_materials import resume_queue as rq
    monkeypatch.setattr(rq, 'queue_dir', lambda: tmp_path)
    item = _item('sd-1', 'a', 'config')
    monkeypatch.setattr(rq, 'scan', lambda *a: {'items': [item]})
    old = {'adapter_done': True, 'failures': 3, 'crawl_exits': 1}
    (tmp_path / 'state.json').write_text(json.dumps({'materials': {'sd-1': old, 'other': old}}))
    assert rq.retry_material('sd-1', reason='connection recovered', hub=object())['rearmed']
    state = json.loads((tmp_path / 'state.json').read_text())['materials']
    assert not state['sd-1']['adapter_done'] and state['sd-1']['failures'] == 0
    assert state['other'] == old
    assert json.loads((tmp_path / 'queue.jsonl').read_text())['previous'] == old
    item['live_pids'] = [123]
    with pytest.raises(ValueError, match='live'):
        rq.retry_material('sd-1', reason='retry', hub=object())
    item['live_pids'] = []
    item['tier'] = 'login'
    with pytest.raises(ValueError, match='eligible'):
        rq.retry_material('sd-1', reason='retry', hub=object())


def test_only_fresh_network_stop_is_automatically_retryable():
    from backend.core.skilldep_materials import resume_queue as rq
    record = {'status': 'partial', 'finished_at': '2026-11-05T10:01:00+08:00',
              'scope': {'note': '已取一部分；停止原因：SSLError: TLS EOF'}}
    assert rq.retryable_network_stop(record, '2026-11-05T10:00:00+08:00')
    assert not rq.retryable_network_stop(record, '2026-11-05T11:00:00+08:00')
    assert not rq.retryable_network_stop(record, None)
    for reason in ('达到单素材 20GB 上限', '站点限流，已熔断停止：HTTP 403', '需要登录'):
        record['scope']['note'] = '停止原因：' + reason
        assert not rq.retryable_network_stop(record, '2026-11-05T10:00:00+08:00')
