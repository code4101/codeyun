from backend.core.skilldep_materials import auto_finalize_queue as q


def _m(mid, **kw):
    return {'id': mid, 'name': mid, 'priority': kw.pop('priority', 1), **kw}


def test_candidates_use_codehub_organize_stage_and_local_dir(tmp_path):
    archive_dir = tmp_path / 'a'
    archive_dir.mkdir()
    (archive_dir / 'data.zip').write_bytes(b'PK')
    pages_dir = tmp_path / 'b'
    pages_dir.mkdir()
    (pages_dir / 'index.html').write_text('x', encoding='utf-8')
    progress = {
        'sd-87bb50b0166b': {'stage': 'organize'},   # nmpa finalizer
        'sd-aaaaaaaaaaaa': {'stage': 'organize'},   # archive on disk -> ds
        'sd-bbbbbbbbbbbb': {'stage': 'organize'},   # html pages -> sonnet, failed 3x
        'sd-cccccccccccc': {'stage': 'downloading'},
        'sd-dddddddddddd': {'stage': 'organize'},   # running elsewhere
        'sd-eeeeeeeeeeee': {'stage': 'organize'},   # accepted
    }
    materials = {mid: _m(mid) for mid in progress}
    state = {'materials': {'sd-bbbbbbbbbbbb': {'failures': 3}}}
    items = q.candidates(progress, materials, {'sd-eeeeeeeeeeee'}, state,
                         {'sd-aaaaaaaaaaaa': str(archive_dir), 'sd-bbbbbbbbbbbb': str(pages_dir)},
                         {'sd-dddddddddddd'})
    tiers = {i['material_id']: (i['tier'], i['needs_attention']) for i in items}
    assert tiers == {
        'sd-87bb50b0166b': ('script', False),
        'sd-aaaaaaaaaaaa': ('openai', False),
        'sd-bbbbbbbbbbbb': ('openai', True),
    }
    assert items[-1]['material_id'] == 'sd-bbbbbbbbbbbb'


class Hub:
    def __init__(self, local_dir):
        self.local_dir, self.puts = local_dir, []

    def progress(self):
        return {'sd-87bb50b0166b': {'stage': 'organize'}}

    def materials(self):
        return [_m('sd-87bb50b0166b')]

    def storage_layout(self):
        return {'items': [{'material_id': 'sd-87bb50b0166b', 'desired_local_dir': str(self.local_dir)}]}

    def accepted(self):
        return []

    def put_finalization(self, mid, root, record):
        self.puts.append((mid, root, record))
        return record


def test_dry_run_does_not_execute(monkeypatch, tmp_path):
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path)
    monkeypatch.setattr(q, 'busy_processes', lambda: [])
    monkeypatch.setattr(q.subprocess, 'run', lambda *a, **k: (_ for _ in ()).throw(AssertionError('ran')))
    out = q.run_one(dry_run=True, hub=Hub(tmp_path))
    assert out['next']['tier'] == 'script' and not (tmp_path / 'queue.jsonl').exists()


def test_failures_note_and_needs_attention_on_codehub(monkeypatch, tmp_path):
    pkg = tmp_path / 'pkg'
    pkg.mkdir()
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path)
    monkeypatch.setattr(q, 'busy_processes', lambda: [])

    class Proc:
        returncode, stdout, stderr = 1, '', 'boom'

    monkeypatch.setattr(q.subprocess, 'run', lambda *a, **k: Proc())
    hub = Hub(pkg)
    for _ in range(3):
        q.run_one(hub=hub)
    rec = q.load_state(tmp_path)['materials']['sd-87bb50b0166b']
    assert rec['failures'] == 3 and rec['needs_attention']
    assert len(hub.puts) == 1
    mid, root, record = hub.puts[0]
    assert root == 'local' and record['status'] == 'failed' and record['error'].startswith('needs_attention：')
    assert (pkg / '说明.md').read_text(encoding='utf-8').count('档位 script') == 3
    assert q.run_one(hub=hub)['processed'] is None


def test_note_never_touches_packaged_dir(monkeypatch, tmp_path):
    pkg = tmp_path / 'pkg'
    pkg.mkdir()
    (pkg / 'manifest.json').write_text('{}', encoding='utf-8')
    (pkg / '说明.md').write_text('原文', encoding='utf-8')
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path)
    monkeypatch.setattr(q, 'busy_processes', lambda: [])

    class Proc:
        returncode, stdout, stderr = 1, '', 'boom'

    monkeypatch.setattr(q.subprocess, 'run', lambda *a, **k: Proc())
    out = q.run_one(hub=Hub(pkg))
    assert out['processed']['note_appended'] is False
    assert (pkg / '说明.md').read_text(encoding='utf-8') == '原文'
    assert (tmp_path / 'queue.jsonl').exists()


def test_missing_executable_stops_retrying_after_three_attempts(monkeypatch, tmp_path):
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path)
    monkeypatch.setattr(q, 'busy_processes', lambda: [])
    def missing(*args, **kwargs):
        raise FileNotFoundError('missing CLI')
    monkeypatch.setattr(q.subprocess, 'run', missing)
    hub = Hub(tmp_path)
    for _ in range(3):
        assert q.run_one(hub=hub)['processed']['ok'] is False
    assert q.run_one(hub=hub)['processed'] is None
    assert len(hub.puts) == 1


def test_md_v3_chain_skips_whole_round(monkeypatch, tmp_path):
    import psutil

    class P:
        def __init__(self, pid, cmd):
            self.info = {'pid': pid, 'cmdline': cmd}

    procs = [P(49048, ['powershell.exe', '-File', r'C:\t\md-v3-20261029\chain.ps1']),
             P(7, ['pwsh.exe', '-File', r'C:\x\chain.ps1']),
             P(8, ['python.exe', 'unrelated.py'])]
    monkeypatch.setattr(psutil, 'process_iter', lambda attrs: procs)
    assert [b.split(':')[0] for b in q.busy_processes()] == ['49048', '7']
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path)
    monkeypatch.setattr(q.subprocess, 'run', lambda *a, **k: (_ for _ in ()).throw(AssertionError('ran')))
    assert q.run_one(hub=Hub(tmp_path))['skipped'] == 'busy'


class _OkProc:
    returncode, stdout, stderr = 0, '{"ok": true}', ''


def test_exit_ok_without_codehub_registration_counts_as_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path)
    monkeypatch.setattr(q, 'busy_processes', lambda: [])
    monkeypatch.setattr(q.subprocess, 'run', lambda *a, **k: _OkProc())

    class Unregistered(Hub):
        def finalizations(self):
            return {'items': [{'material_id': 'sd-87bb50b0166b', 'status': 'cleaning'}]}

    out = q.run_one(hub=Unregistered(tmp_path))
    assert out['processed']['ok'] is False and out['processed']['registered'] is False
    assert '未登记' in out['processed']['error']
    assert q.load_state(tmp_path)['materials']['sd-87bb50b0166b']['failures'] == 1


def test_exit_ok_with_organized_progress_is_success(monkeypatch, tmp_path):
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path)
    monkeypatch.setattr(q, 'busy_processes', lambda: [])
    monkeypatch.setattr(q.subprocess, 'run', lambda *a, **k: _OkProc())
    calls = []

    class Registered(Hub):
        def progress(self):
            calls.append(1)
            # first call = scan (still organize), second = read-back after the run
            return {'sd-87bb50b0166b': {'stage': 'organize', 'organized': len(calls) > 1}}

    out = q.run_one(hub=Registered(tmp_path))
    assert out['processed']['ok'] is True and out['processed']['registered'] is True
    assert q.load_state(tmp_path)['materials']['sd-87bb50b0166b']['failures'] == 0


def test_prompt_requires_put_finalization_readback():
    text = q._prompt({'material_id': 'sd-x', 'name': 'n', 'tier': 'ds', 'reason': 'r'})
    assert 'put_finalization' in text and '读回' in text
