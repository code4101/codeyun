"""Lingnet provides evidence boundaries; diary entries follow meaningful work.

Keep native task identities for audit. Small related fragments may share a
presentation block; a folder/session is a clue, never a mandatory diary entry.
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from typing import Any

SOURCE_FIELD = '__lingnet_diary_source'


def normalize_summary_item(value: str) -> str:
    """Normal results need no status label; preserve exceptional-state markers."""
    return re.sub(r'^(?:完成|已完成|结论)\s*[：:]\s*', '', str(value).strip())


def normalize_report_labels(content: str) -> str:
    """Remove generated item-leading labels without rewriting prose or markup."""
    return re.sub(r'(<li(?:\s[^>]*)?>\s*(?:<span(?:\s[^>]*)?>\s*)?)(?:完成|已完成|结论)\s*[：:]\s*',
                  r'\1', content)


def collect_source(date: str, *, user_id: int) -> dict[str, Any]:
    from lingnet.diary import export_daily_activity
    from backend.core.settings import get_settings
    source = export_daily_activity(get_settings().data_dir / 'lingnet', date, owner_id=str(user_id))
    # Existing prose generator expects timezone.key and per-device provenance.
    from zoneinfo import ZoneInfo
    source['timezone'] = ZoneInfo(source['timezone'])
    return source


def build_blocks(source: dict, categories: dict[str, str]) -> list[dict]:
    grouped = defaultdict(list)
    for record in source['turn_records']:
        grouped[record['logical_session_id']].append(record)
    blocks = []
    for series in source['series']:
        records = sorted(grouped.get(series['id'], []), key=lambda r: r['start_at'])
        if not records:
            continue
        spans = sorted((r['start_at'], max(r['start_at'], r.get('end_at') or r['start_at'])) for r in records)
        merged = []
        for start, end in spans:
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        category = categories[series['folder_id']]
        blocks.append({'source_kind': 'lingnet', 'series': series, 'group_key': series['id'],
                       'snapshot_at': source.get('snapshot_at'), 'partial_day': source.get('partial_day', False),
                       'block_key': hashlib.sha256(f"{source['date']}:{series['id']}".encode()).hexdigest()[:24],
                       'title': series['title'], 'note_categories': [{'key': category, 'weight': 100}],
                       'category_key': category, 'category_label': series['folder_name'], 'records': records,
                       'start_at': spans[0][0], 'end_at': max(end for _, end in spans),
                       'duration_seconds': round(sum(end-start for start, end in merged)),
                       'lifecycle_stage': 'doing'})
    denominator = max((max(1, round(b['duration_seconds'] / 60)) for b in blocks), default=1)
    for block in blocks:
        block['progress_base_minutes'] = denominator
    return blocks


def source_metadata(block: dict, *, date: str) -> dict:
    return {'version': 1, 'date': date, **block['series'],
            **({'members': block['member_series']} if block.get('member_series') else {}),
            'source_session_ids': sorted({sid for s in block.get('member_series', [block['series']]) for sid in s['source_session_ids']}),
            'snapshot_at': block.get('snapshot_at'), 'partial_day': bool(block.get('partial_day')),
            'record_keys': sorted(r['record_key'] for r in block['records']),
            'source_message_ids': sorted({mid for r in block['records'] for mid in r.get('source_message_ids', [])})}


def is_fragment(block: dict) -> bool:
    """Content/turn volume only nominates candidates; the model decides relevance.

    Runtime includes waiting and retries, so duration alone cannot decide whether
    a change deserves its own entry.
    """
    items = block.get('summary_items') or []
    return bool(items) and len(items) <= 2 and sum(len(str(i)) for i in items) <= 400 and (
        len(block['records']) <= 3 or len(items) == 1)


def apply_grouping_plan(blocks: list[dict], groups: list[dict]) -> list[dict]:
    """Validate a complete partition, then merge evidence without losing records.

    Related fragments may join one substantial task; two substantial tasks
    remain separate. The strongest task anchors identity so reruns can reuse its
    node while every contributing session stays traceable.
    """
    known = {b['block_key']: b for b in blocks}
    if len(known) != len(blocks) or not isinstance(groups, list):
        raise ValueError('日记归并输入无效')
    assigned, output = set(), []
    for group in groups:
        keys = group.get('members') if isinstance(group, dict) else None
        if not isinstance(keys, list) or not keys or any(not isinstance(k, str) or k not in known or k in assigned for k in keys) or len(set(keys)) != len(keys):
            raise ValueError('日记归并存在遗漏、重复或未知来源')
        assigned.update(keys)
        originals = [known[k] for k in keys]
        if len(originals) == 1:
            output.append(originals[0])
            continue
        major = [b for b in originals if not is_fragment(b)]
        if len(major) > 1:
            raise ValueError('不能把多个独立大任务压成一个日记节点')
        title = str(group.get('title') or '').strip()
        if not title or len(title) > 40 or title in {'综合', '杂项', '其他', '日常工作'} or not str(group.get('reason') or '').strip():
            raise ValueError('归并必须有明确的业务主题和依据')
        anchor = major[0] if major else min(originals, key=lambda b: b['series']['id'])
        records = sorted([r for b in originals for r in b['records']], key=lambda r: (r['start_at'], r['record_key']))
        if len({r['record_key'] for r in records}) != len(records):
            raise ValueError('归并来源轮次重复')
        spans = []
        for r in records:
            start, end = r['start_at'], max(r['start_at'], r.get('end_at') or r['start_at'])
            if spans and start <= spans[-1][1]:
                spans[-1][1] = max(spans[-1][1], end)
            else:
                spans.append([start, end])
        members = {s['id']: s for b in originals for s in b.get('member_series', [b['series']])}
        labels = list(dict.fromkeys(b['category_label'] for b in originals))
        merged = {**anchor, 'title': title, 'records': records, 'member_series': sorted(members.values(), key=lambda s: s['id']),
                  'category_label': ' / '.join(labels), 'start_at': spans[0][0], 'end_at': max(e for _, e in spans),
                  'duration_seconds': round(sum(e-s for s, e in spans)), 'grouping_reason': group['reason'],
                  'grouping_evidence': [{'thread_title': b['series']['title'], 'assistant_result': '\n'.join(b['summary_items'])} for b in originals]}
        # Keep all participating categories, weighted by source volume.
        weights = defaultdict(float)
        for b in originals:
            for category in b['note_categories']:
                weights[category['key']] += max(1, len(b['records'])) * category['weight']
        total = sum(weights.values())
        merged['note_categories'] = [{'key': key, 'weight': max(1, round(100 * weight / total))} for key, weight in sorted(weights.items(), key=lambda p: -p[1])]
        merged['note_categories'][0]['weight'] += 100 - sum(c['weight'] for c in merged['note_categories'])
        merged['category_key'] = merged['note_categories'][0]['key']
        output.append(merged)
    if assigned != set(known):
        raise ValueError('日记归并不能遗漏来源事项')
    denominator = max((max(1, round(b['duration_seconds'] / 60)) for b in output), default=1)
    for block in output:
        block['progress_base_minutes'] = denominator
    return output
