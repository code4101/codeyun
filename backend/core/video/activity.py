"""Viewer activity signals that prioritize subtitle background work.

The API records a lightweight activity map when a study is opened, polled or
played. Background schedulers rank videos before their normal rotation:

1. playing now (fresh heartbeat),
2. recently used within five minutes,
3. ordinary background queue.

Activity files are advisory; read or write failures never block media requests.
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from filelock import FileLock, Timeout

from backend.core.video import study as study_assets

ACTIVITY_FILE = 'activity.json'
PLAYING_FRESH_SECONDS = 25
RECENT_SECONDS = 300
RETENTION_SECONDS = 24 * 3600


def activity_path(video_id: str) -> Path:
    return study_assets.study_directory(video_id).parent / ACTIVITY_FILE


def read_activity_file(path: Path) -> dict[str, dict]:
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return {}
    items = raw.get('items') if isinstance(raw, dict) else None
    if not isinstance(items, dict):
        return {}
    return {str(key): value for key, value in items.items() if isinstance(value, dict)}


def read_activities() -> dict[str, dict]:
    """Read all viewer activity signals without coupling callers to storage layout."""
    try:
        path = study_assets.get_settings().data_dir / 'video-study' / ACTIVITY_FILE
    except (AttributeError, OSError, TypeError, ValueError):
        return {}
    return read_activity_file(path)


def activity_priority(activity: dict | None, now: float | None = None) -> tuple[int, float]:
    """Return (rank, -last_active_at); smaller ranks are more urgent."""
    if not isinstance(activity, dict):
        return (2, 0.0)
    now = time.time() if now is None else now
    try:
        last = float(activity.get('last_active_at') or 0)
    except (TypeError, ValueError):
        return (2, 0.0)
    age = now - last
    if last <= 0 or age > RECENT_SECONDS:
        return (2, 0.0)
    if activity.get('playing') and age <= PLAYING_FRESH_SECONDS:
        return (0, -last)
    return (1, -last)


def is_active_priority(priority: tuple[int, float] | int) -> bool:
    rank = priority[0] if isinstance(priority, tuple) else int(priority)
    return rank < 2


def active_priority_delay(activities: dict[str, dict], now: float | None = None) -> float | None:
    """Short retry delay while a playing or recently used resource is waiting."""
    ranks = [activity_priority(item, now)[0] for item in activities.values()]
    if not ranks:
        return None
    best = min(ranks)
    if best == 0:
        return 2.0
    if best == 1:
        return 5.0
    return None


def touch_video_activity(video_id: str, *, playing: bool | None = None,
                         position: float | None = None, min_interval: float = 3.0) -> None:
    """Record viewer interest without letting activity persistence break requests."""
    try:
        path = activity_path(video_id)
    except ValueError:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(str(path) + '.lock', timeout=1):
            items = read_activity_file(path)
            previous = items.get(video_id) or {}
            now = time.time()
            unchanged_playing = playing is None or bool(previous.get('playing')) == bool(playing)
            try:
                last = float(previous.get('last_active_at') or 0)
            except (TypeError, ValueError):
                last = 0.0
            if last and now - last < min_interval and unchanged_playing:
                return
            items[video_id] = {
                'last_active_at': now,
                'playing': bool(previous.get('playing')) if playing is None else bool(playing),
                'position': (float(previous.get('position') or 0) if position is None
                             else max(0.0, float(position))),
            }
            cutoff = now - RETENTION_SECONDS
            items = {key: value for key, value in items.items()
                     if float(value.get('last_active_at') or 0) >= cutoff}
            temporary = path.with_name(f'{path.name}.{uuid.uuid4().hex}.tmp')
            temporary.write_text(json.dumps({'version': 1, 'items': items}, ensure_ascii=False),
                                 encoding='utf-8')
            try:
                temporary.replace(path)
            except OSError:
                temporary.unlink(missing_ok=True)
                raise
    except (OSError, Timeout):
        return
