from datetime import datetime
from zoneinfo import ZoneInfo
from lingnet.store import Store
from lingnet.workload import workload_days, export_workload


def stamp(text):
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo('Asia/Shanghai')).timestamp()


def test_lingnet_workload_splits_midnight_and_deduplicates_runs():
    start, end = stamp('2026-11-17T23:50:00'), stamp('2026-11-18T00:10:00')
    span = {'id': 'one', 'start_at': start, 'end_at': end}
    assert workload_days([span, span], now=end) == {'2026-11-17': 600, '2026-11-18': 600}
    assert workload_days([span, {**span, 'id': 'parallel'}], now=end)['2026-11-18'] == 1200


def test_lingnet_workload_uses_only_owned_registered_execution_metadata(tmp_path, monkeypatch):
    from lingnet.chat.codex import CodexChat
    monkeypatch.setattr(CodexChat, "index", lambda self: [])
    store = Store(tmp_path / 'lingnet.db')
    folder = store.add_web_folder('owner', owner='7')
    other = store.add_web_folder('other', owner='8')
    for sid, group in [('s1', folder), ('s2', other)]:
        store.add_web_session('codex', sid, group)
    start, end = stamp('2026-11-18T10:00:00'), stamp('2026-11-18T10:10:00')
    for rid, sid in [('r1', 's1'), ('r2', 's2'), ('outside', 'native-only')]:
        store.save_chat_submission(rid, 'codex', rid, {'run_id': rid, 'session_id': sid,
            'started_at': start * 1000, 'finished_at': end, 'done': True})
    spans = store.diary_work_spans('7', now=end)
    assert [s['id'] for s in spans] == ['r1']
    assert export_workload(tmp_path, owner_id='7')['day_seconds'] == {'2026-11-18': 600}
    assert store.diary_work_spans('9', now=end) == []


def test_legacy_lingnet_receipts_use_persisted_reply_time_without_native_files(tmp_path):
    store = Store(tmp_path / 'lingnet.db')
    folder = store.add_web_folder('owner', owner='7')
    store.add_web_session('codex', 's', folder)
    start = stamp('2026-11-18T10:00:00')
    store.save_chat_submission('request', 'codex', 'hash', {'run_id': 'run', 'session_id': 's', 'started_at': start*1000, 'done': True})
    store.record_reply_executions('codex', 's', 'run', [{'kind':'text','text':'answer','mid':'1','executions':[{'model':'m'}]}], start*1000, (start+300)*1000)
    spans = store.diary_work_spans('7', now=start+600)
    assert spans == [{'id':'run','ai':'codex','session_id':'s','start_at':start,'end_at':start+300}]


def test_missing_lingnet_database_is_empty_not_codex_fallback(tmp_path):
    assert export_workload(tmp_path, owner_id='7')['day_seconds'] == {}


def test_workload_follows_registered_handoffs_without_double_counting_prefixes(tmp_path):
    import json
    from types import SimpleNamespace
    from lingnet.sessions import Sessions
    store = Store(tmp_path / 'lingnet.db')
    folder = store.add_web_folder('own', owner='7')
    for sid in ['old', 'new']:
        store.add_web_session('codex', sid, folder)
    store.record_session_replacement('codex', 'old', 'new')
    def events(hour):
        return [{"type":"event_msg","payload":{"type":kind},"timestamp":f"2026-11-18T{h:02d}:00:00Z"} for kind,h in [('task_started',hour),('task_complete',hour+1)]]
    paths = {}
    for sid, records in [('old',events(1)),('new',events(1)+events(3)),('outside',events(6))]:
        path = tmp_path / (sid+'.jsonl')
        path.write_text(''.join(json.dumps(r)+'\n' for r in records),encoding='utf-8')
        paths[sid] = path
    chat = SimpleNamespace(index=lambda: [{'id':sid,'path':path} for sid,path in paths.items()])
    spans = Sessions(None, {'codex':chat}, store).workload_spans('7',now=stamp('2026-11-19T00:00:00'))
    assert sum(workload_days(spans,now=stamp('2026-11-19T00:00:00')).values()) == 7200


def test_workload_activity_keeps_exact_turns_instead_of_merging_idle_gaps(tmp_path):
    import json
    from datetime import timedelta
    from lingnet.activity import Activity
    start = datetime.fromisoformat('2026-11-01T00:00:00+00:00')
    rows=[]
    for i in range(405):
        for kind, offset in [('task_started',0),('task_complete',60)]:
            rows.append({'type':'event_msg','payload':{'type':kind},'timestamp':(start+timedelta(seconds=i*600+offset)).isoformat()})
    path=tmp_path/'exact.jsonl';path.write_text(''.join(json.dumps(r)+'\n' for r in rows),encoding='utf-8')
    spans=Activity(max_spans=None).spans(path)
    assert len(spans)==405
    assert sum(end-start for start,end in spans)==405*60000


def test_workload_snapshot_cache_is_owner_scoped_expires_and_cannot_be_mutated(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from lingnet import workload as module
    Store(tmp_path/'lingnet.db')
    calls=[]; clock=[100.0]
    monkeypatch.setattr(module, '_workload_snapshots', {})
    monkeypatch.setattr(module.time, 'monotonic', lambda: clock[0])
    def spans(owner, now=None):
        calls.append(owner)
        return [{'id':owner,'start_at':stamp('2026-11-01T10:00:00'),'end_at':stamp('2026-11-01T10:10:00')}]
    monkeypatch.setattr(module, 'workload_provider', lambda path: SimpleNamespace(workload_spans=spans))
    first=module.export_workload(tmp_path,owner_id='7')
    first['day_seconds']['2026-11-01']=-1
    assert module.export_workload(tmp_path,owner_id='7')['day_seconds']['2026-11-01']==600
    assert calls==['7']
    module.export_workload(tmp_path,owner_id='8');assert calls==['7','8']
    clock[0]=161.0;module.export_workload(tmp_path,owner_id='7');assert calls==['7','8','7']
