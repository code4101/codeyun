"""Lingnet provides evidence boundaries; diary entries follow meaningful work.

Keep native task identities for audit. Related fragments may join a work entry;
short leftover items share a daily recap.
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from typing import Any

SOURCE_FIELD = '__lingnet_diary_source'
SHORT_ITEM_MAX_SECONDS = 15 * 60


def normalize_summary_item(value: str) -> str:
    """Normal results need no status label; preserve exceptional-state markers."""
    return re.sub(r'^(?:完成|已完成|结论)\s*[：:]\s*', '', str(value).strip())


def normalize_report_labels(content: str) -> str:
    """Remove generated item-leading labels without rewriting prose or markup."""
    return re.sub(r'(<li(?:\s[^>]*)?>\s*(?:<span(?:\s[^>]*)?>\s*)?)(?:完成|已完成|结论)\s*[：:]\s*',
                  r'\1', content)


def collect_source(date: str, *, user_id: int) -> dict[str, Any]:
    if lingnet2_active():
        source = _lingnet2_get('/api/diary/daily-activity', {'date': date, 'owner': str(user_id)})
        from zoneinfo import ZoneInfo
        source['timezone'] = ZoneInfo(source.get('timezone') or 'Asia/Shanghai')
        return source
    from lingnet.diary import export_daily_activity
    from backend.core.settings import get_settings
    source = export_daily_activity(get_settings().data_dir / 'lingnet', date, owner_id=str(user_id))
    # Existing prose generator expects timezone.key and per-device provenance.
    from zoneinfo import ZoneInfo
    source['timezone'] = ZoneInfo(source['timezone'])
    return source


def collect_owners(date: str) -> set[str]:
    """Owners with registered work that day, from the store that actually serves it."""
    if lingnet2_active():
        return {str(owner) for owner in _lingnet2_get('/api/diary/owners', {'date': date}).get('owners') or []
                if str(owner).isdigit()}
    from lingnet.diary import diary_owners
    from backend.core.settings import get_settings
    return diary_owners(get_settings().data_dir / 'lingnet', date=date)


def lingnet2_active() -> bool:
    """LingNet2 owns new sessions once it is enabled; the legacy store is read-only history."""
    from backend.core.runtime.lingnet2_service import release_mode
    return release_mode() in ('enabled', 'primary')


def _lingnet2_get(path: str, params: dict[str, str]) -> dict[str, Any]:
    import httpx
    from backend.core.runtime.lingnet2_service import MOUNT, serving_origin
    url = f'{serving_origin()}{MOUNT}{path}'
    response = httpx.get(url, params=params, headers={'Authorization': 'Bearer ' + _system_token()},
                         trust_env=False, timeout=120)
    if response.status_code == 401:
        response = httpx.get(url, params=params, headers={'Authorization': 'Bearer ' + _system_token()},
                             trust_env=False, timeout=120)
    if response.status_code >= 400:
        raise RuntimeError(f'灵网二代日记来源读取失败（{response.status_code}）：{response.text[:300]}')
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError('灵网二代日记来源返回格式无效')
    return payload


def _system_token() -> str:
    """A local owner session lets the provider read the shared daily census."""
    from sqlmodel import Session, select
    from backend.core.access.auth import create_local_owner_session
    from backend.db import engine
    from backend.models import User
    with Session(engine) as session:
        user = session.exec(
            select(User)
            .where(User.is_active == True)  # noqa: E712
            .where(User.is_superuser == True)  # noqa: E712
            .order_by(User.id)
        ).first()
    if user is None:
        raise RuntimeError('没有可用的超级管理员账号读取灵网日记来源')
    return create_local_owner_session(username=user.username, expires_minutes=10)['access_token']


def build_blocks(source: dict) -> list[dict]:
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
        blocks.append({'source_kind': 'lingnet', 'series': series, 'group_key': series['id'],
                       'snapshot_at': source.get('snapshot_at'), 'partial_day': source.get('partial_day', False),
                       'block_key': hashlib.sha256(f"{source['date']}:{series['id']}".encode()).hexdigest()[:24],
                       'title': series['title'], 'source_folder': series['folder_name'], 'records': records,
                       'start_at': spans[0][0], 'end_at': max(end for _, end in spans),
                       'duration_seconds': round(sum(end-start for start, end in merged))})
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


def is_short_item(block: dict) -> bool:
    """Use both runtime and size to identify entries eligible for the daily recap."""
    return is_short_diary_summary(block['duration_seconds'], len(block['records']), block.get('summary_items') or [])


def is_short_diary_summary(duration_seconds: int, turn_count: int, items: list[str]) -> bool:
    """The recap eligibility rule for new drafts and stored reports."""
    return (0 < duration_seconds <= SHORT_ITEM_MAX_SECONDS and 0 < turn_count <= 3
            and 0 < len(items) <= 2 and sum(map(len, items)) <= 400)


def _merge_items(originals: list[dict], *, anchor: dict, title: str, reason: str) -> dict:
    records = sorted([r for b in originals for r in b['records']], key=lambda r: (r['start_at'], r['record_key']))
    if len({r['record_key'] for r in records}) != len(records):
        raise ValueError('归并来源轮次重复')
    spans = []
    for record in records:
        start = record['start_at']
        end = max(start, record.get('end_at') or start)
        if spans and start <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([start, end])
    members = {s['id']: s for b in originals for s in b.get('member_series', [b['series']])}
    labels = dict.fromkeys(b['source_folder'] for b in originals)
    return {**anchor, 'title': title, 'records': records, 'member_series': sorted(members.values(), key=lambda s: s['id']),
            'source_folder': ' / '.join(labels), 'start_at': spans[0][0], 'end_at': spans[-1][1],
            'duration_seconds': round(sum(end - start for start, end in spans)), 'grouping_reason': reason}


def apply_grouping_plan(blocks: list[dict], groups: list[dict]) -> list[dict]:
    """Validate a complete partition, then merge evidence without losing records.

    Related fragments may join one substantial task; two substantial tasks
    remain separate. The strongest task anchors identity so reruns can reuse its
    node while every contributing session stays traceable. Short, standalone
    items without an explicit reason to stand out go into one dated recap.
    """
    known = {b['block_key']: b for b in blocks}
    if len(known) != len(blocks) or not isinstance(groups, list):
        raise ValueError('日记归并输入无效')
    assigned, output, short_items = set(), [], []
    for group in groups:
        keys = group.get('members') if isinstance(group, dict) else None
        if not isinstance(keys, list) or not keys or any(not isinstance(k, str) or k not in known or k in assigned for k in keys) or len(set(keys)) != len(keys):
            raise ValueError('日记归并存在遗漏、重复或未知来源')
        assigned.update(keys)
        originals = [known[k] for k in keys]
        if len(originals) == 1:
            item = originals[0]
            if is_short_item(item) and not (group.get('keep_separate') is True and str(group.get('reason') or '').strip()):
                short_items.append(item)
            else:
                output.append(item)
            continue
        major = [b for b in originals if not is_fragment(b)]
        if len(major) > 1:
            raise ValueError('不能把多个独立大任务压成一个日记节点')
        title = str(group.get('title') or '').strip()
        if not title or len(title) > 40 or title in {'综合', '杂项', '其他', '日常工作'} or not str(group.get('reason') or '').strip():
            raise ValueError('归并必须有明确的业务主题和依据')
        anchor = major[0] if major else min(originals, key=lambda b: b['series']['id'])
        merged = _merge_items(originals, anchor=anchor, title=title, reason=group['reason'])
        merged['grouping_evidence'] = [
            {'thread_title': b['series']['title'], 'assistant_result': '\n'.join(b['summary_items'])} for b in originals
        ]
        output.append(merged)
    if assigned != set(known):
        raise ValueError('日记归并不能遗漏来源事项')
    if len(short_items) < 2:
        output.extend(short_items)
    else:
        short_items.sort(key=lambda b: (b['start_at'], b['block_key']))
        recap = _merge_items(short_items, anchor=min(short_items, key=lambda b: b['series']['id']),
                             title='零散事项', reason='当天短小、无须独立成篇的事项')
        recap['short_items_recap'] = True
        recap['summary_items'] = [f"{item['title']}：" + ' '.join(map(normalize_summary_item, item['summary_items']))
                                  for item in short_items]
        output.append(recap)
    denominator = max((max(1, round(b['duration_seconds'] / 60)) for b in output), default=1)
    for block in output:
        block['progress_base_minutes'] = denominator
    return output
