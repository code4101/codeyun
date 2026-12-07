from datetime import datetime
from zoneinfo import ZoneInfo
import json

import pytest
from sqlmodel import select

from backend.core.notes import diary_management as notes
from backend.core.notes.lingnet_diary import SOURCE_FIELD, build_blocks, apply_grouping_plan, source_metadata, normalize_summary_item, normalize_report_labels
from backend.models import NoteNode, User


@pytest.fixture(autouse=True)
def isolated_runtime(monkeypatch):
    monkeypatch.setattr(notes, 'resolve_ai_app_runtime_config', lambda **kw: {'provider': 'test', 'model': 'test',
        'base_url': 'https://example.invalid', 'api_key': 'test', 'extra_providers': []})
    monkeypatch.setattr(notes, 'chat_with_provider', lambda **kw: {'content': json.dumps({'groups': [
        {'members': [b['key']], 'keep_separate': True, 'reason': '独立的修改已经验收'}
        for b in json.loads(kw['messages'][0]['content'])]})})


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
    blocks = build_blocks(data)
    assert len(blocks) == 2
    assert [b['title'] for b in blocks] == ['星图日记', 'pgraph']
    assert blocks[0]['duration_seconds'] == 120
    assert blocks[0]['source_folder'] == '文档'
    assert 'note_categories' not in blocks[0]
    data['series'][0]['folder_name'] = '新文件夹'
    assert blocks[0]['block_key'] == build_blocks(data)[0]['block_key']


def test_model_input_retains_failed_turn_status_and_process_evidence():
    from backend.core.notes.diary_summary import batch_diary_records
    record = {**source()['turn_records'][0], 'completed': False, 'assistant_result': '', 'assistant_process': '测试中断，尚未验收'}
    packed = batch_diary_records([record])[0][0]
    assert packed['completed'] is False
    assert packed['assistant_process'] == '测试中断，尚未验收'


def drafted_blocks():
    blocks = build_blocks(source())
    for b in blocks:
        b['summary_items'] = ['完成：正文工具的小幅交互调整已核验']
    return blocks


def merged_plan(blocks):
    return [{'members': [b['block_key'] for b in blocks], 'title': '正文工具交互细节优化', 'reason': '两个小事项都在改同一正文工具的交互细节'}]


def test_semantic_merge_preserves_all_provenance_and_unions_runtime():
    blocks = drafted_blocks()
    merged = apply_grouping_plan(blocks, merged_plan(blocks))
    assert len(merged) == 1
    assert merged[0]['title'] == '正文工具交互细节优化'
    assert merged[0]['duration_seconds'] == 120
    metadata = source_metadata(merged[0], date='2026-11-13')
    assert len(metadata['members']) == len(metadata['record_keys']) == len(metadata['source_message_ids']) == 2
    assert metadata['source_session_ids'] == ['s1', 's2']


@pytest.mark.parametrize('plan', [[], [{'members': ['missing']}], [{'members': ['duplicate', 'duplicate']}]])
def test_invalid_grouping_cannot_drop_or_duplicate_records(plan):
    with pytest.raises(ValueError):
        apply_grouping_plan(drafted_blocks(), plan)


def test_separate_major_tasks_cannot_be_forced_into_one_bucket():
    blocks = drafted_blocks()
    for b in blocks:
        b['summary_items'] *= 3
    with pytest.raises(ValueError, match='多个独立大任务'):
        apply_grouping_plan(blocks, merged_plan(blocks))


def test_shared_folder_does_not_force_aggregation():
    blocks = drafted_blocks()
    separate = [{'members': [b['block_key']], 'keep_separate': True, 'reason': '各自有独立的验收结果'} for b in blocks]
    assert len(apply_grouping_plan(blocks, separate)) == 2


def test_default_state_labels_are_omitted_but_exceptions_and_facts_remain():
    assert normalize_summary_item('完成：正文显示已核验') == '正文显示已核验'
    assert normalize_summary_item('结论：按实际事项归并') == '按实际事项归并'
    for text in ['待续：缺少截图证据', '受阻：连接中断', '待核验：线上效果', '完成率：80%']:
        assert normalize_summary_item(text) == text
    html = '<ol><li>完成：正文已核验</li><li><span>结论：保留原会话</span></li><li>待续：截图验收</li></ol>'
    expected = '<ol><li>正文已核验</li><li><span>保留原会话</span></li><li>待续：截图验收</li></ol>'
    assert normalize_report_labels(html) == expected
    assert normalize_report_labels(expected) == expected


@pytest.mark.parametrize(('minutes', 'display'), [(0, '0分钟'), (59, '59分钟'), (60, '1小时'),
    (61, '1小时1分钟'), (120, '2小时'), (474, '7小时54分钟')])
def test_diary_duration_switches_units_at_one_hour(minutes, display):
    from backend.core.notes.diary_summary import format_diary_duration
    assert format_diary_duration(minutes) == display


def test_duration_repair_preserves_prose_links_and_is_idempotent():
    from backend.core.notes.diary_summary import normalize_report_durations
    original = '<ol><li>474 分钟的性能样本</li></ol><p>灵网 · <a href="/source">60分钟观察</a> · 22 轮 · 运行 474 分钟 · 10:33–20:35</p>'
    expected = original.replace('运行 474 分钟', '运行 7小时54分钟')
    assert normalize_report_durations(original) == expected
    assert normalize_report_durations(expected) == expected
    assert normalize_report_durations('<p><strong>来源</strong>：mf；2 轮；约 120 分钟；10:00 - 12:00</p>') == '<p><strong>来源</strong>：mf；2 轮；约 2小时；10:00 - 12:00</p>'


def test_generated_title_can_describe_work_instead_of_copying_session(session, monkeypatch):
    from types import SimpleNamespace
    block = drafted_blocks()[0]
    monkeypatch.setattr(notes, 'chat_with_provider', lambda **kw: {'content': json.dumps({'blocks': [{
        'block_key': block['block_key'], 'title': '正文加载性能优化',
        'summary_items': ['完成：正文加载和实际显示已核验']}]})})
    result = notes._draft_codex_diary_blocks_once(source(), [block], current_user=SimpleNamespace(id=2), session=session)
    assert result[0]['title'] == '正文加载性能优化'
    assert result[0]['series']['title'] == '星图日记'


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


def test_regroup_stored_reports_previews_and_archives_within_requested_day(session, monkeypatch):
    user, manual, _ = setup_user_and_reports(session)
    monkeypatch.setattr('backend.core.notes.lingnet_diary.collect_source', lambda *a, **kw: source())
    monkeypatch.setattr(notes, '_draft_codex_diary_blocks_in_batches', draft)
    bind = session.get_bind()
    run = notes.rebuild_lingnet_diary_day(bind, user_id=user.id, date='2026-11-13')
    versions = {str(n['id']): n['version'] for n in run['created_notes']}
    group = notes.StoredDiaryRegroup(date='2026-11-13', target_id=next(iter(versions)), versions=versions)
    with pytest.raises(ValueError, match='范围|日期'):
        notes.regroup_stored_diary_reports(bind, user_id=user.id, start_date='2026-12-01', end_date='2027-01-01', groups=[group], apply=True)
    inputs = dict(user_id=user.id, start_date='2026-11-01', end_date='2026-12-01', groups=[group])
    preview = notes.regroup_stored_diary_reports(bind, **inputs)
    assert preview == notes.regroup_stored_diary_reports(bind, **inputs, apply=True)
    session.expire_all()
    active = session.exec(select(NoteNode).where(NoteNode.user_id == user.id, NoteNode.deleted_at.is_(None))).all()
    assert {n.title for n in active} == {manual.title, '零散事项'}
    recap = next(n for n in active if n.title == '零散事项')
    assert '/codex/s1' in recap.content and '/codex/s2' in recap.content
    assert session.get(NoteNode, manual.id).content == '保留手写正文'


def test_daily_import_collects_short_unrelated_items_and_keeps_independent_results(session, monkeypatch):
    user, _, _ = setup_user_and_reports(session)
    data = source()
    source_series, source_turn = data['series'][0], data['turn_records'][0]
    data['series'][1]['folder_name'] = '运维'
    data['turn_records'][0]['end_at'] = source_turn['start_at'] + 11 * 60
    for key, title, duration in [('s3', '线上故障止损', 7 * 60), ('s4', '长耗时验收', 31 * 60)]:
        series_id = f'mf:codex:{key}'
        data['series'].append({**source_series, 'id': series_id, 'session_id': key, 'title': title, 'source_session_ids': [key]})
        data['turn_records'].append({**source_turn, 'logical_session_id': series_id, 'thread_id': key, 'thread_title': title,
                                     'record_key': series_id, 'source_message_ids': [series_id],
                                     'end_at': source_turn['start_at'] + duration})
    monkeypatch.setattr('backend.core.notes.lingnet_diary.collect_source', lambda *a, **kw: data.copy())
    monkeypatch.setattr(notes, '_draft_codex_diary_blocks_in_batches', draft)
    seen_group_titles = []
    protect_short_result = True

    def model(**kwargs):
        payload = json.loads(kwargs['messages'][0]['content'])
        if isinstance(payload, dict):
            assert all(item['title'] != '零散事项' for item in payload['entries'])
            return {'content': json.dumps({'matches': {item['key']: None for item in payload['entries']}})}
        seen_group_titles.append({item['title'] for item in payload})
        return {'content': json.dumps({'groups': [
            {'members': [item['key']], 'keep_separate': protect_short_result and item['title'] == '线上故障止损',
             'reason': '独立处理了线上故障'} for item in payload
        ]})}

    monkeypatch.setattr(notes, 'chat_with_provider', model)
    result = notes.rebuild_lingnet_diary_day(session.get_bind(), user_id=user.id, date=data['date'])
    assert result['status'] == 'completed', result.get('error_message')
    assert result['result']['grouping']['short_item_count'] == 2
    by_title = {item['title']: item for item in result['created_notes']}
    assert set(by_title) == {'零散事项', '线上故障止损', '长耗时验收'}
    recap = by_title['零散事项']
    assert recap['primary_category'] == 'uncategorized'
    for title, source_suffix in [('星图日记', '/codex/s1'), ('pgraph', '/codex/s2')]:
        assert f'<li>{title}：六条正文加载及显示已核验</li>' in recap['content']
        assert source_suffix in recap['content']
    fields = {field[0]: field[2] for field in recap['custom_fields']}
    assert fields[SOURCE_FIELD]['source_session_ids'] == ['s1', 's2']

    elevated = session.exec(select(NoteNode).where(NoteNode.numeric_id == by_title['线上故障止损']['id'])).one()
    elevated.weight = 2
    session.commit()
    protect_short_result = False
    again = notes.rebuild_lingnet_diary_day(session.get_bind(), user_id=user.id, date=data['date'])
    assert again['status'] == 'completed', again.get('error_message')
    assert set(again['created_note_ids']) == set(result['created_note_ids'])
    assert '线上故障止损' not in seen_group_titles[-1]


def test_label_repair_changes_only_generated_reports_in_requested_dates(session):
    user, manual, _ = setup_user_and_reports(session)
    original = '<ol><li>完成：正文已核验</li><li>待续：截图验收</li></ol>'
    manual.content = original
    generated = NoteNode(id='generated', numeric_id=1003, user_id=user.id, title='日记', content=original,
        start_at=manual.start_at, custom_fields=[[SOURCE_FIELD, 'json', {'id': 'mf:s1'}]])
    outside = NoteNode(id='outside', numeric_id=1004, user_id=user.id, title='范围外', content=original,
        start_at=manual.start_at-86400, custom_fields=[[SOURCE_FIELD, 'json', {'id': 'mf:s2'}]])
    session.add_all([manual, generated, outside]);session.commit()
    result = notes.normalize_lingnet_diary_labels(session.get_bind(), user_id=user.id, start_date='2026-11-13', end_date='2026-11-13')
    assert result['changed_count'] == 1
    session.expire_all()
    assert session.get(NoteNode, 'manual').content == original
    assert session.get(NoteNode, 'outside').content == original
    repaired = session.get(NoteNode, 'generated')
    assert '<li>正文已核验</li>' in repaired.content
    assert '<li>待续：截图验收</li>' in repaired.content
    assert repaired.history
    assert notes.normalize_lingnet_diary_labels(session.get_bind(), user_id=user.id, start_date='2026-11-13', end_date='2026-11-13')['changed_count'] == 0


def test_merge_then_split_reuses_anchor_without_duplicate_active_notes(session, monkeypatch):
    user, _, _ = setup_user_and_reports(session)
    monkeypatch.setattr('backend.core.notes.lingnet_diary.collect_source', lambda *a, **kw: source())
    monkeypatch.setattr(notes, '_draft_codex_diary_blocks_in_batches', draft)
    first = notes.rebuild_lingnet_diary_day(session.get_bind(), user_id=user.id, date='2026-11-13')
    monkeypatch.setattr(notes, 'aggregate_lingnet_diary_fragments',
        lambda _s, blocks, **kw: apply_grouping_plan(blocks, merged_plan(blocks)))
    second = notes.rebuild_lingnet_diary_day(session.get_bind(), user_id=user.id, date='2026-11-13')
    assert second['status'] == 'completed', second.get('error_message')
    assert len(second['created_note_ids']) == 1
    assert second['created_note_ids'][0] in first['created_note_ids']
    fields = {f[0]: f[2] for f in second['created_notes'][0]['custom_fields']}
    assert len(fields[SOURCE_FIELD]['members']) == 2
    monkeypatch.setattr(notes, 'aggregate_lingnet_diary_fragments', lambda _s, blocks, **kw: blocks)
    third = notes.rebuild_lingnet_diary_day(session.get_bind(), user_id=user.id, date='2026-11-13')
    assert third['status'] == 'completed', third.get('error_message')
    assert len(third['created_note_ids']) == 2
    assert second['created_note_ids'][0] in third['created_note_ids']
    session.expire_all()
    active = session.exec(select(NoteNode).where(NoteNode.user_id == user.id, NoteNode.deleted_at.is_(None))).all()
    assert len(active) == 3  # two reports plus the untouched manual diary


def test_moving_task_to_another_folder_preserves_id_and_category(session, monkeypatch):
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
        assert note['note_categories'][0]['key'] == 'uncategorized'
        assert note['note_types'] == note['note_categories']
    session.expire_all()
    manually_classified = session.exec(select(NoteNode).where(
        NoteNode.numeric_id == second['created_note_ids'][0])).one()
    manually_classified.primary_category = 'project'
    manually_classified.note_categories = [{'key': 'project', 'weight': 100}]
    session.commit()
    for _ in range(2):
        result = notes.rebuild_lingnet_diary_day(session.get_bind(), user_id=user.id, date='2026-11-13')
        assert result['status'] == 'completed'
        assert {n['primary_category'] for n in result['created_notes']} == {'uncategorized', 'project'}


def test_generated_notes_match_high_weight_anchor_and_legacy_repair_keeps_entries_separate(session, monkeypatch):
    user, manual, _ = setup_user_and_reports(session)
    at = manual.start_at
    anchor = NoteNode(id='domain-anchor', numeric_id=1051, user_id=user.id, title='文档', weight=2, start_at=at)
    lower = NoteNode(id='not-an-anchor', numeric_id=1052, user_id=user.id, title='文档', weight=1, start_at=at)
    session.add_all([anchor, lower])
    session.commit()
    grouping_model = notes.chat_with_provider

    def model(**kwargs):
        payload = json.loads(kwargs['messages'][0]['content'])
        if isinstance(payload, list):
            return grouping_model(**kwargs)
        assert set(payload['anchors']) == {'domain-anchor'}
        assert all('folder' not in item and item['anchors'] == ['domain-anchor'] for item in payload['entries'])
        return {'content': json.dumps({'matches': {item['key']: 'domain-anchor' for item in payload['entries']}})}

    monkeypatch.setattr(notes, 'chat_with_provider', model)
    monkeypatch.setattr('backend.core.notes.lingnet_diary.collect_source', lambda *a, **kw: source())
    monkeypatch.setattr(notes, '_draft_codex_diary_blocks_in_batches', draft)
    result = notes.rebuild_lingnet_diary_day(session.get_bind(), user_id=user.id, date='2026-11-13')
    assert result['status'] == 'completed', result.get('error_message')
    assert {n['primary_category'] for n in result['created_notes']} == {'anchor:domain-anchor'}
    session.expire_all()
    reports = session.exec(select(NoteNode).where(NoteNode.user_id == user.id, NoteNode.weight == 0,
                                                  NoteNode.deleted_at.is_(None), NoteNode.id != manual.id)).all()
    assert len(reports) == 2
    for note in reports:
        note.primary_category = 'lingnet-folder-f'
        note.note_categories = [{'key': 'lingnet-folder-f', 'weight': 100}]
        note.content = '<p><strong>文档</strong></p>' + note.content
    session.commit()
    repaired = notes.repair_lingnet_diary_categories(session.get_bind(), user_id=user.id, start_date='2026-11-13',
                                                    end_date='2026-11-13', apply=True)
    assert {n['id'] for n in repaired['changed']} == set(map(str, result['created_note_ids']))
    session.expire_all()
    assert all(n.primary_category == 'anchor:domain-anchor' and n.deleted_at is None for n in reports)
    assert all(n.content.startswith('<ol>') for n in reports)
    assert notes.repair_lingnet_diary_categories(session.get_bind(), user_id=user.id,
        start_date='2026-11-13', end_date='2026-11-13')['matched_count'] == 0


def test_scheduler_refreshes_partial_day_then_skips_completed_day(session, monkeypatch):
    user, _, _ = setup_user_and_reports(session)
    state = {'partial': True}
    monkeypatch.setattr('backend.core.notes.lingnet_diary.collect_owners', lambda *a, **kw: {str(user.id)})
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
