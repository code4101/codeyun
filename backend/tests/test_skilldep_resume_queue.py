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
