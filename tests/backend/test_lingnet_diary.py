from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import select

from backend.api import notes
from backend.core.notes.lingnet_diary import SOURCE_FIELD, build_blocks
from backend.models import NoteNode, User


@pytest.fixture(autouse=True)
def isolated_runtime(monkeypatch):
    monkeypatch.setattr(notes, 'resolve_ai_app_runtime_config', lambda **kw: {'provider': 'test', 'model': 'test'})


def source():
    start = datetime(2026, 11, 13, 9, tzinfo=ZoneInfo('Asia/Shanghai')).timestamp()
    series = [{'id': f'mf:codex:{key}', 'session_id': key, 'ai': 'codex', 'title': title,
               'folder_id': 'f', 'folder_name': '文档', 'source_session_ids': [key]}
              for key, title in [('s1', '星图日记'), ('s2', 'pgraph')]]
    records = [{'logical_session_id': s['id'], 'thread_id': s['session_id'], 'thread_title': s['title'],
                'folder_id': 'f', 'folder_name': '文档', 'record_key': s['id'], 'source_device_name': 'mf',
                'source_message_ids': [s['id']], 'start_at': start, 'end_at': start+120,
                'user_request': '修复正文', 'assistant_result': '六条正文已验证', 'completed': True} for s in series]
    return {'date': '2026-11-13', 'timezone': ZoneInfo('Asia/Shanghai'), 'source_kind': 'lingnet',
            'series': series, 'turn_records': records, 'thread_count': 2, 'turn_count': 2,
            'user_message_count': 2, 'assistant_message_count': 2}


def test_same_folder_keeps_distinct_tasks_and_counts_overlaps_once():
    data = source()
    duplicate_span = {**data['turn_records'][0], 'record_key': 'extra', 'start_at': data['turn_records'][0]['start_at']+30}
    data['turn_records'].append(duplicate_span)
    blocks = build_blocks(data, {'f': 'docs'})
    assert len(blocks) == 2
    assert [b['title'] for b in blocks] == ['星图日记', 'pgraph']
    assert blocks[0]['duration_seconds'] == 120
    assert blocks[0]['note_categories'][0]['weight'] == 100
    assert blocks[0]['block_key'] == build_blocks(data, {'f': 'renamed-category'})[0]['block_key']


def test_model_input_retains_failed_turn_status_and_process_evidence():
    from backend.core.notes.diary_summary import batch_diary_records
    record = {**source()['turn_records'][0], 'completed': False, 'assistant_result': '', 'assistant_process': '测试中断，尚未验收'}
    packed = batch_diary_records([record])[0][0]
    assert packed['completed'] is False
    assert packed['assistant_process'] == '测试中断，尚未验收'


def test_new_api_defaults_to_lingnet_without_device_selection(client, auth_user, monkeypatch):
    from types import SimpleNamespace
    submitted = []
    monkeypatch.setattr('backend.core.settings.get_settings', lambda: SimpleNamespace(is_test=False))
    monkeypatch.setattr('backend.core.devices.device.get_device_id', lambda: 'mf')
    monkeypatch.setattr(notes, 'submit_local_job', lambda **kw: submitted.append(kw) or SimpleNamespace(id='local-job'))
    response = client.post('/api/notes/diary/import-runs', json={'date': '2026-11-13'})
    assert response.status_code == 200, response.text
    assert submitted[0]['payload']['root_identity']['source_kind'] == 'lingnet'
    assert submitted[0]['payload']['entry_specs'] == []


def setup_user_and_reports(session):
    user = User(username='diary-owner', hashed_password='unused', is_active=True)
    session.add(user)
    session.commit()
    session.refresh(user)
    at = source()['turn_records'][0]['start_at']
    manual = NoteNode(id='manual', numeric_id=1001, user_id=user.id, title='手写日记', content='保留手写正文', start_at=at)
    old = NoteNode(id='old', numeric_id=1002, user_id=user.id, title='旧自动报告', content='原有报告正文', start_at=at,
                   custom_fields=[[notes.CODEX_DIARY_DATE_FIELD, 'string', '2026-11-13']])
    session.add_all([manual, old])
    session.commit()
    return user, manual, old


def draft(_source, blocks, **kwargs):
    for block in blocks:
        block['summary_items'] = ['完成：六条正文加载及显示已核验']
        block['lifecycle_stage'] = 'done'
    return blocks


def test_rebuild_is_reversible_idempotent_and_preserves_manual_notes(session, monkeypatch):
    user, manual, old = setup_user_and_reports(session)
    monkeypatch.setattr('backend.core.notes.lingnet_diary.collect_source', lambda *a, **kw: source())
    monkeypatch.setattr(notes, '_draft_codex_diary_blocks_in_batches', draft)
    result = notes.rebuild_lingnet_diary_day(session.get_bind(), user_id=user.id, date='2026-11-13')
    assert result['status'] == 'completed', result.get('error_message')
    assert len(result['created_note_ids']) == 2
    session.expire_all()
    assert session.get(NoteNode, 'manual').deleted_at is None
    assert session.get(NoteNode, 'manual').content == '保留手写正文'
    assert session.get(NoteNode, 'old').deleted_at is not None
    assert result['result']['previous_reports'][0]['content'] == '原有报告正文'
    repeated = notes.rebuild_lingnet_diary_day(session.get_bind(), user_id=user.id, date='2026-11-13')
    assert repeated['status'] == 'completed', repeated.get('error_message')
    assert repeated['created_note_ids'] == result['created_note_ids']
    session.expire_all()
    active = session.exec(select(NoteNode).where(NoteNode.user_id == user.id, NoteNode.deleted_at.is_(None))).all()
    assert len(active) == 3
    assert sum(any(f[0] == SOURCE_FIELD for f in n.custom_fields or []) for n in active) == 2


def test_generation_failure_keeps_old_day_intact(session, monkeypatch):
    user, _, _ = setup_user_and_reports(session)
    monkeypatch.setattr('backend.core.notes.lingnet_diary.collect_source', lambda *a, **kw: source())
    def fail(*args, **kwargs):
        raise RuntimeError('temporary upstream failure')
    monkeypatch.setattr(notes, '_draft_codex_diary_blocks_in_batches', fail)
    result = notes.rebuild_lingnet_diary_day(session.get_bind(), user_id=user.id, date='2026-11-13')
    assert result['status'] == 'failed'
    session.expire_all()
    assert session.get(NoteNode, 'old').deleted_at is None
    assert len(session.exec(select(NoteNode).where(NoteNode.user_id == user.id)).all()) == 2


def test_moving_task_to_another_folder_preserves_id_and_syncs_taxonomy(session, monkeypatch):
    user, _, _ = setup_user_and_reports(session)
    state = {'folder': 'f'}
    def read(*a, **kw):
        data = source()
        for item in [*data['series'], *data['turn_records']]:
            item['folder_id'] = state['folder']
            item['folder_name'] = state['folder']
        return data
    monkeypatch.setattr('backend.core.notes.lingnet_diary.collect_source', read)
    monkeypatch.setattr(notes, '_draft_codex_diary_blocks_in_batches', draft)
    first = notes.rebuild_lingnet_diary_day(session.get_bind(), user_id=user.id, date='2026-11-13')
    state['folder'] = 'g'
    second = notes.rebuild_lingnet_diary_day(session.get_bind(), user_id=user.id, date='2026-11-13')
    assert second['status'] == 'completed', second.get('error_message')
    assert second['created_note_ids'] == first['created_note_ids']
    for note in second['created_notes']:
        assert note['note_categories'][0]['key'] == 'lingnet-folder-g'
        assert note['note_types'] == note['note_categories']


def test_scheduler_refreshes_partial_day_then_skips_completed_day(session, monkeypatch):
    user, _, _ = setup_user_and_reports(session)
    state = {'partial': True}
    monkeypatch.setattr('lingnet.diary.diary_owners', lambda *a, **kw: {str(user.id)})
    monkeypatch.setattr('backend.core.notes.lingnet_diary.collect_source',
                        lambda *a, **kw: {**source(), 'partial_day': state['partial'], 'snapshot_at': 1794530000})
    monkeypatch.setattr(notes, '_draft_codex_diary_blocks_in_batches', draft)
    first = notes.rebuild_lingnet_diary_day(session.get_bind(), user_id=user.id, date='2026-11-13')
    assert first['status'] == 'completed'
    state['partial'] = False
    second = notes.run_codex_diary_auto_import_job(session.get_bind(), '2026-11-13')
    assert second['queued_run_count'] == 1
    assert second['results'][0]['status'] == 'completed'
    third = notes.run_codex_diary_auto_import_job(session.get_bind(), '2026-11-13')
    assert third['queued_run_count'] == 0
