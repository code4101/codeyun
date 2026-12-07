"""按上海自然日累加运行时长；同一轮回执只计一次。"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


def workload_days(spans, *, now: float | None = None) -> dict[str, float]:
    """按上海自然日切分，跨会话可并行累加；span 需要 id、start_at、end_at。"""
    now = time.time() if now is None else now
    zone = ZoneInfo('Asia/Shanghai')
    days: dict[str, float] = {}
    seen: set = set()
    for span in spans:
        if span['id'] in seen:
            continue
        seen.add(span['id'])
        start, end = float(span['start_at']), min(now, float(span['end_at']))
        if start <= 0 or end <= start:
            continue
        while start < end:
            day = datetime.fromtimestamp(start, zone).replace(hour=0, minute=0, second=0, microsecond=0)
            boundary = (day + timedelta(days=1)).timestamp()
            stop = min(end, boundary)
            key = day.strftime('%Y-%m-%d')
            days[key] = days.get(key, 0) + stop - start
            start = stop
    return {key: round(value, 3) for key, value in sorted(days.items())}
