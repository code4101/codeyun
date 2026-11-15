"""Bound diary model inputs without discarding turns or the ends of answers."""

import json
import re
from typing import Any


def format_diary_duration(minutes: int) -> str:
    """Use hours from 60 minutes onward, retaining the exact minute remainder."""
    minutes = max(0, int(minutes))
    hours, remaining = divmod(minutes, 60)
    if not hours:
        return f'{minutes}分钟'
    return f'{hours}小时' + (f'{remaining}分钟' if remaining else '')


def normalize_report_durations(content: str) -> str:
    """Repair generated source footers only; durations inside prose stay intact."""
    def footer(match):
        text = match[0]
        split = text.rfind('</a>') + len('</a>') if '</a>' in text else 0
        tail = re.sub(r'(轮\s*[·；;]\s*(?:运行\s*|约\s*)?)(\d+)\s*分钟',
                      lambda m: m[1] + format_diary_duration(int(m[2])), text[split:])
        return text[:split] + tail
    return re.sub(r'<p>\s*(?:灵网\s*[·；]|<strong>来源</strong>).*?</p>', footer, content, flags=re.S)


def batch_diary_records(
    records: list[dict[str, Any]], *, max_records: int = 24, max_chars: int = 24000
) -> list[list[dict[str, Any]]]:
    """Split oversized messages, then pack every fragment in chronological order.

    Full source fields take precedence over the legacy 320-character previews.
    Fragment metadata keeps partial answers distinguishable from final results.
    """
    batches: list[list[dict[str, Any]]] = []
    batch: list[dict[str, Any]] = []
    size = 0
    text_limit = max_chars // 4
    for index, record in enumerate(records):
        texts = {
            key: str(record.get(f"{key}_full", record.get(key)) or "")
            for key in ("user_request", "assistant_result")
        }
        if not texts['assistant_result'] and record.get('assistant_process'):
            texts['assistant_process'] = str(record['assistant_process'])
        part_count = max(1, *( (len(text) + text_limit - 1) // text_limit for text in texts.values()))
        for part in range(part_count):
            item = {
                "record_index": index,
                "thread_id": record.get("thread_id"),
                "thread_title": record.get("thread_title"),
                "time_range": record.get("time_range"),
                "device": record.get("source_device_name"),
                "project": record.get("project_label"),
                "part": part + 1,
                "part_count": part_count,
                **{key: record[key] for key in ('completed', 'logical_session_id') if key in record},
                **{key: text[part * text_limit:(part + 1) * text_limit] for key, text in texts.items()},
            }
            item_size = len(json.dumps(item, ensure_ascii=False))
            if batch and (len(batch) >= max_records or size + item_size > max_chars):
                batches.append(batch)
                batch, size = [], 0
            batch.append(item)
            size += item_size
    if batch:
        batches.append(batch)
    return batches
