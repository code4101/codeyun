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
        'sd-aaaaaaaaaaaa': ('api', False),
        'sd-bbbbbbbbbbbb': ('api', True),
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


def test_api_migration_preserves_history_and_is_idempotent(monkeypatch, tmp_path):
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path)
    q.save_state(tmp_path, {'materials': {
        'old': {'last_tier': 'openai', 'failures': 3, 'attention_reported': True},
        'script': {'last_tier': 'script', 'failures': 3}}})
    assert q.migrate_to_api()['migrated'] == ['old']
    assert q.migrate_to_api()['migrated'] == []
    items = q.load_state(tmp_path)['materials']
    assert items['old']['failures'] == 0 and items['old']['legacy_agent_result']['failures'] == 3
    assert items['script']['failures'] == 3


def test_api_budget_deferral_does_not_consume_failures(monkeypatch, tmp_path):
    import subprocess
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path)
    monkeypatch.setattr(q, 'busy_processes', lambda: [])
    monkeypatch.setattr(q.subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess([], 75, 'budget', ''))
    out = q.run_one(hub=ModelHub(tmp_path / 'pkg'))
    assert out['processed']['event'] == 'deferred'
    assert q.load_state(tmp_path)['materials'][ModelHub.MID]['failures'] == 0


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


class ModelHub(Hub):
    """An openai-tier material; finalizations persist PUTs so the read-back sees them."""
    MID = 'sd-aaaaaaaaaaaa'

    def progress(self):
        return {self.MID: {'stage': 'organize'}}

    def materials(self):
        return [_m(self.MID)]

    def storage_layout(self):
        return {'items': [{'material_id': self.MID, 'desired_local_dir': str(self.local_dir)}]}

    def finalizations(self):
        return {'items': [{'material_id': m, 'root': r, **rec} for m, r, rec in self.puts]}


def _package(target, status='finalized', extra_files=None):
    from backend.core.skilldep_materials import finalize
    files = {'provenance.json': b'{}', 'schema.json': b'{}', 'data/x.jsonl': b'{"a":1}\n', **(extra_files or {})}
    finalize.write_package(target, ModelHub.MID, files, records={'data/x.jsonl': 1}, scope={'kind': 'full'},
                           status=status, source={})


def test_model_run_is_registered_mechanically_by_queue(monkeypatch, tmp_path):
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path / 'q')
    (tmp_path / 'q').mkdir()
    monkeypatch.setattr(q, 'busy_processes', lambda: [])
    pkg = tmp_path / 'pkg'
    monkeypatch.setattr(q.subprocess, 'run', lambda *a, **k: (_package(pkg), _OkProc())[1])
    hub = ModelHub(pkg)
    out = q.run_one(hub=hub)
    assert out['processed']['ok'] is True and out['processed']['register_step'] == 'read_back'
    assert hub.puts[0][:2] == (ModelHub.MID, 'local') and hub.puts[0][2]['status'] == 'finalized'
    assert out['success_rate'] == {'hours': 24, 'total': 1, 'ok': 1, 'rate': 1.0}
    assert not list((tmp_path / 'q').glob('prompt-*.md'))


def test_model_run_without_package_or_with_password_note_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(q, 'queue_dir', lambda: tmp_path / 'q')
    (tmp_path / 'q').mkdir()
    monkeypatch.setattr(q, 'busy_processes', lambda: [])
    monkeypatch.setattr(q.subprocess, 'run', lambda *a, **k: _OkProc())
    hub = ModelHub(tmp_path / 'missing')
    out = q.run_one(hub=hub)
    assert out['processed']['ok'] is False and out['processed']['register_step'] == 'package' and not hub.puts
    pkg = tmp_path / 'pkg'
    _package(pkg)
    (pkg / '解压密码.txt').write_bytes(b'1234')  # stray note left after packaging
    res = q.mechanical_register(ModelHub(pkg), {'material_id': ModelHub.MID, 'local_dir': str(pkg), 'tier': 'openai'})
    assert res['ok'] is False and res['step'] == 'password_problems'
    assert q.success_rate(tmp_path / 'q')['rate'] == 0.0
