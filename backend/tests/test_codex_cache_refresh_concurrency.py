"""Owned temporary source/cache SQLite files exercise the real public refresh."""
import json
import sqlite3
import subprocess
import sys
import time

import pytest
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine, select
from backend.core.codex import sessions
from backend.models import CodexTextCacheRoot, CodexTextCacheThread, CodexTextCacheMessage, CodexTextCacheTurn


@pytest.fixture
def refresh(tmp_path, monkeypatch):
    root = tmp_path / 'owned-source'
    root.mkdir()
    rollout = root / 'thread.jsonl'
    events = [
        {'type':'response_item','timestamp':'2026-10-10T01:00:00Z','payload':
         {'type':'message','role':'user','content':[{'type':'input_text','text':'question'}]}},
        {'type':'response_item','timestamp':'2026-10-10T01:00:01Z','payload':
         {'type':'message','role':'assistant','phase':'final','content':[{'type':'output_text','text':'answer'}]}},
        {'type':'event_msg','timestamp':'2026-10-10T01:00:02Z','payload':
         {'type':'task_complete','turn_id':'turn-native','last_agent_message':'answer'}},
    ]
    rollout.write_text('\n'.join(map(json.dumps,events)),encoding='utf-8')
    with sqlite3.connect(root/'state_5.sqlite') as db:
        db.execute('CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT, created_at REAL, updated_at REAL, cwd TEXT, title TEXT, archived INTEGER, first_user_message TEXT)')
        db.execute('INSERT INTO threads VALUES (?,?,?,?,?,?,?,?)',
                   ('thread',str(rollout),100.,200.,str(tmp_path),'Original',0,'question'))
    bind=create_engine('sqlite:///'+str(tmp_path/'owned-cache.sqlite'),connect_args={'timeout':30})
    with bind.connect() as c:c.exec_driver_sql('PRAGMA journal_mode=WAL')
    SQLModel.metadata.create_all(bind,tables=[m.__table__ for m in
        (CodexTextCacheRoot,CodexTextCacheThread,CodexTextCacheMessage,CodexTextCacheTurn)])
    monkeypatch.setattr(sessions,'engine',bind)
    monkeypatch.setattr(sessions,'_CODEX_REFRESH_WAIT_SECONDS',.1)
    yield bind,root,rollout
    bind.dispose()


def change_source(root,title='Refreshed'):
    # A global-state signature deterministically invalidates metadata, even on
    # filesystems whose native SQLite mtime update resolution differs.
    (root/'.codex-global-state.json').write_text(json.dumps({'version':title}))
    with sqlite3.connect(root/'state_5.sqlite') as db:
        db.execute('UPDATE threads SET title=?',(title,))


def test_compressed_archive_preserves_messages_and_native_completion(refresh):
    import zstandard

    _, root, rollout = refresh
    compressed = rollout.with_suffix('.jsonl.zst')
    # Concatenated frames exercise streaming archives, including non-ASCII text.
    raw = rollout.read_bytes().replace(b'question', '归档问题'.encode('utf-8'))
    lines = raw.splitlines(keepends=True)
    compressor = zstandard.ZstdCompressor()
    compressed.write_bytes(b''.join(compressor.compress(line) for line in lines))
    with sqlite3.connect(root / 'state_5.sqlite') as db:
        db.execute('UPDATE threads SET rollout_path=?', (str(compressed),))
    detail = sessions.build_codex_thread_detail(str(root), 'thread')
    assert detail['message_count'] == 2
    assert detail['messages'][0]['text'] == '归档问题'
    completed = sessions.read_codex_completed_turns('thread', root_dir=str(root))
    assert completed[0]['turn_id'] == 'turn-native'


def test_daily_source_reads_resumed_threads_without_opening_older_archives(refresh):
    from datetime import datetime, timezone

    _, root, _ = refresh
    updated = datetime(2026, 10, 10, 2, tzinfo=timezone.utc).timestamp()
    missing = root / 'unrelated-old.jsonl.zst'
    # An old archive must not be decoded during today's daily refresh.
    missing.write_bytes(b'not a zstd stream')
    with sqlite3.connect(root / 'state_5.sqlite') as db:
        db.execute('UPDATE threads SET updated_at=?', (updated,))
        db.execute('INSERT INTO threads VALUES (?,?,?,?,?,?,?,?)',
                   ('old', str(missing), 50., 99., str(root), 'old', 1, 'old'))
        db.execute('INSERT INTO threads VALUES (?,?,?,?,?,?,?,?)',
                   ('future', str(missing), updated + 86400, updated + 86401,
                    str(root), 'future', 0, 'future'))
    result = sessions.collect_codex_daily_summary_source(str(root), '2026-10-10')
    assert result['thread_count'] == 1
    assert result['turn_count'] == 1


@pytest.mark.parametrize('changes', [1, 3])
def test_daily_source_retries_source_changes_with_a_bound(refresh, monkeypatch, changes):
    _, root, _ = refresh
    original = sessions._ensure_codex_text_cache
    attempts = []

    def refresh_changing_source(*args, **kwargs):
        attempts.append(None)
        if len(attempts) <= changes:
            raise sessions.CodexCacheSourceChangedError('source appended')
        return original(*args, **kwargs)

    monkeypatch.setattr(sessions, '_ensure_codex_text_cache', refresh_changing_source)
    if changes == 3:
        with pytest.raises(sessions.CodexCacheSourceChangedError):
            sessions.collect_codex_daily_summary_source(str(root), '2026-10-10')
    else:
        assert sessions.collect_codex_daily_summary_source(str(root), '2026-10-10')['turn_count'] == 0
    assert len(attempts) == min(changes + 1, 3)


def test_original_public_detail_keeps_dirty_caller_and_returns_fresh_cache(refresh):
    bind,root,_=refresh
    first=sessions.build_codex_thread_detail(str(root),'thread')
    assert first['thread']['title']=='Original' and first['message_count']==2
    with Session(bind) as caller:
        thread=caller.exec(select(CodexTextCacheThread)).one()
        cached_root=caller.exec(select(CodexTextCacheRoot)).one()
        thread.title='caller pending'
        cached_root.refreshed_at=999.
        caller.add(CodexTextCacheMessage(root_key=thread.root_key,thread_id='thread',seq=99,role='user',text='pending'))
        transaction=caller.get_transaction()
        tracked=[]
        def changed(session,*args):
            if session is caller:tracked.append(session)
        for name in ('before_flush','after_commit','after_rollback'):event.listen(Session,name,changed)
        try:
            change_source(root)
            result=sessions.build_codex_thread_detail(str(root),'thread',session=caller)
        finally:
            for name in ('before_flush','after_commit','after_rollback'):event.remove(Session,name,changed)
        assert not tracked and caller.get_transaction() is transaction
        assert thread.title=='caller pending' and thread in caller.dirty
        assert cached_root.refreshed_at==999. and len(caller.new)==1
        assert result['thread']['title']=='Refreshed' and result['message_count']==2


def test_original_completed_turns_refreshes_and_requires_native_completion(refresh):
    _,root,rollout=refresh
    assert sessions.read_codex_completed_turns('thread',root_dir=str(root))[0]['turn_id']=='turn-native'
    rollout.write_text(rollout.read_text().split('"type": "event_msg"')[0].rsplit('\n',1)[0],encoding='utf-8')
    assert sessions.read_codex_completed_turns('thread',root_dir=str(root))==[]


def test_default_root_image_query_keeps_complete_shared_context(refresh, monkeypatch):
    from backend.core.codex import app_server
    _, root, rollout = refresh
    lines = rollout.read_text(encoding='utf-8').splitlines()
    event = json.loads(lines[0])
    url = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jVJkAAAAASUVORK5CYII='
    event['payload']['content'].append({'type': 'input_image', 'image_url': url})
    lines[0] = json.dumps(event)
    rollout.write_text('\n'.join(lines), encoding='utf-8')
    monkeypatch.setattr(sessions, '_resolve_codex_root_dir', lambda _: (root, root))
    def forbidden(*a, **k):
        raise AssertionError('image queries must retain the shared context resolver')
    monkeypatch.setattr(app_server, 'read_codex_thread_metadata', forbidden)
    result = sessions.build_codex_thread_message_images(None, 'thread', 1)
    assert result['root_dir'] == str(root)
    assert result['thread_id'] == 'thread' and result['message_seq'] == 1
    assert any(url in str(image) for image in result['images'])


def test_parsing_has_no_write_lock_and_source_change_aborts_publication(refresh,monkeypatch):
    bind,root,_=refresh
    sessions.build_codex_thread_detail(str(root),'thread')
    change_source(root)
    original=sessions._load_rollout_messages
    def parse(path):
        with bind.connect() as c:
            c.exec_driver_sql('BEGIN IMMEDIATE')
            c.rollback()
        result=original(path)
        (root/'.codex-global-state.json').write_text('{"changed":true}')
        return result
    # Force a changed rollout while metadata and all cached rows are staged.
    rollout=root/'thread.jsonl';rollout.write_text(rollout.read_text()+'\n')
    monkeypatch.setattr(sessions,'_load_rollout_messages',parse)
    with pytest.raises(sessions.CodexCacheSourceChangedError):sessions.build_codex_thread_detail(str(root),'thread')
    with Session(bind) as reader:
        assert reader.exec(select(CodexTextCacheThread)).one().title=='Original'
        assert len(reader.exec(select(CodexTextCacheMessage)).all())==2


@pytest.mark.parametrize('caller_writer',[False,True])
def test_writer_conflict_is_bounded_explicit_and_does_not_rollback_writer(refresh,caller_writer):
    bind,root,_=refresh
    sessions.build_codex_thread_detail(str(root),'thread')
    change_source(root)
    with Session(bind) as writer:
        writer.connection().exec_driver_sql('BEGIN IMMEDIATE')
        row=writer.exec(select(CodexTextCacheThread)).one();row.title='pending';writer.flush()
        transaction=writer.get_transaction()
        start=time.monotonic()
        with pytest.raises(sessions.CodexCacheRefreshBusyError,match='refresh_busy'):
            sessions.build_codex_thread_detail(str(root),'thread',session=writer if caller_writer else None)
        assert time.monotonic()-start<2.
        assert writer.get_transaction() is transaction and writer.is_active
        assert writer.exec(select(CodexTextCacheThread)).one().title=='pending'
        writer.rollback()
    assert sessions.build_codex_thread_detail(str(root),'thread')['thread']['title']=='Refreshed'


def test_mid_publication_failure_rolls_back_all_cache_tables(refresh,monkeypatch):
    bind,root,_=refresh
    sessions.build_codex_thread_detail(str(root),'thread')
    change_source(root)
    original=sessions._replace_thread_text_cache
    def fail(*args,**kwargs):
        original(*args,**kwargs)
        args[0].flush()
        raise RuntimeError('publication fault')
    monkeypatch.setattr(sessions,'_replace_thread_text_cache',fail)
    with pytest.raises(RuntimeError,match='publication fault'):sessions.build_codex_thread_detail(str(root),'thread')
    with Session(bind) as reader:
        assert reader.exec(select(CodexTextCacheThread)).one().title=='Original'
        assert len(reader.exec(select(CodexTextCacheMessage)).all())==2
        assert len(reader.exec(select(CodexTextCacheTurn)).all())==1


def test_separate_process_lock_uses_same_engine_root_identity(refresh,tmp_path):
    bind,root,_=refresh
    ready=tmp_path/'ready';release=tmp_path/'release'
    script='''import sys,time
from pathlib import Path
from sqlmodel import create_engine
from backend.core.codex import sessions
bind=create_engine(sys.argv[1]);root=Path(sys.argv[2]).resolve()
with sessions._cache_refresh_lock(bind,sessions._path_match_key(str(root))):
 Path(sys.argv[3]).touch()
 deadline=time.monotonic()+10
 while not Path(sys.argv[4]).exists() and time.monotonic()<deadline:time.sleep(.02)
'''
    process=subprocess.Popen([sys.executable,'-c',script,str(bind.url),str(root),str(ready),str(release)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        deadline=time.monotonic()+8
        while not ready.exists() and process.poll() is None and time.monotonic()<deadline:time.sleep(.02)
        assert ready.exists()
        start=time.monotonic()
        with pytest.raises(sessions.CodexCacheRefreshBusyError):sessions.build_codex_thread_detail(str(root),'thread')
        assert time.monotonic()-start<2
    finally:
        release.touch()
        out,err=process.communicate(timeout=12)
    assert process.returncode==0,err.decode()
    assert sessions.build_codex_thread_detail(str(root),'thread')['message_count']==2

def test_removed_thread_publishes_deletion_across_all_tables(refresh):
    bind,root,_=refresh
    sessions.build_codex_thread_detail(str(root),'thread')
    with sqlite3.connect(root/'state_5.sqlite') as db:db.execute('DELETE FROM threads')
    (root/'.codex-global-state.json').write_text('{"deleted":true}')
    with pytest.raises(KeyError):sessions.build_codex_thread_detail(str(root),'thread')
    with Session(bind) as reader:
        for model in (CodexTextCacheThread,CodexTextCacheMessage,CodexTextCacheTurn):
            assert reader.exec(select(model)).all()==[]
        assert reader.exec(select(CodexTextCacheRoot)).one().global_state_size is not None


def test_original_completed_turns_reports_busy_instead_of_stale_completion(refresh):
    bind,root,_=refresh
    sessions.read_codex_completed_turns('thread',root_dir=str(root))
    change_source(root)
    with bind.connect() as writer:
        writer.exec_driver_sql('BEGIN IMMEDIATE')
        with pytest.raises(sessions.CodexCacheRefreshBusyError):
            sessions.read_codex_completed_turns('thread',root_dir=str(root))
        writer.rollback()


def test_source_changed_during_publication_rolls_back(refresh,monkeypatch):
    bind,root,_=refresh
    sessions.build_codex_thread_detail(str(root),'thread')
    change_source(root)
    original=sessions._replace_thread_text_cache
    def change(*args,**kwargs):
        original(*args,**kwargs)
        (root/'.codex-global-state.json').write_text('{"changed_again":true}')
    monkeypatch.setattr(sessions,'_replace_thread_text_cache',change)
    with pytest.raises(sessions.CodexCacheSourceChangedError):sessions.build_codex_thread_detail(str(root),'thread')
    with Session(bind) as reader:
        assert reader.exec(select(CodexTextCacheThread)).one().title=='Original'
        assert len(reader.exec(select(CodexTextCacheMessage)).all())==2

def test_exclusive_sqlite_lock_bounds_staging_reader_and_restores_timeout(refresh):
    bind,root,_=refresh
    sessions.build_codex_thread_detail(str(root),'thread')
    with bind.connect() as writer:
        writer.exec_driver_sql('PRAGMA journal_mode=DELETE');writer.commit()
        writer.exec_driver_sql('BEGIN EXCLUSIVE')
        start=time.monotonic()
        with pytest.raises(sessions.CodexCacheRefreshBusyError,match='cache reader'):
            sessions.build_codex_thread_detail(str(root),'thread')
        assert time.monotonic()-start<2
        writer.rollback()
    with bind.connect() as connection:
        assert connection.exec_driver_sql('PRAGMA busy_timeout').scalar_one()==30000


@pytest.mark.parametrize('kind',['overview','workload','compact'])
def test_other_refreshing_queries_do_not_autoflush_caller(refresh,kind):
    bind,root,_=refresh
    sessions.build_codex_thread_detail(str(root),'thread')
    with Session(bind) as caller:
        thread=caller.exec(select(CodexTextCacheThread)).one()
        thread.title='pending'
        transaction=caller.get_transaction()
        change_source(root)
        if kind=='overview':
            result=sessions.build_codex_overview(str(root),session=caller)
            assert result['groups'][0]['threads'][0]['title']=='Refreshed'
        else:
            result=sessions.build_codex_workload(str(root),session=caller,
                compact=kind=='compact',include_segments=kind!='compact')
            assert result['total_threads']==1
        assert thread in caller.dirty and thread.title=='pending'
        assert caller.get_transaction() is transaction
