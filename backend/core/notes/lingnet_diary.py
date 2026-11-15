"""Lingnet daily work → one block per logical task, independent of AI wording."""
from __future__ import annotations

import hashlib
from collections import defaultdict
from typing import Any

SOURCE_FIELD = '__lingnet_diary_source'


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
            'snapshot_at': block.get('snapshot_at'), 'partial_day': bool(block.get('partial_day')),
            'record_keys': sorted(r['record_key'] for r in block['records']),
            'source_message_ids': sorted({mid for r in block['records'] for mid in r.get('source_message_ids', [])})}
