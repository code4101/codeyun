"""Resolve the lesson timeline from its archive filename, not its folder."""

import os
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


_ZONE = ZoneInfo('Asia/Shanghai')
_ASSET_ID = re.compile(r'^v_[0-9a-f]{24}_', re.IGNORECASE)
_EXPORT_PREFIX = re.compile(r'^20[0-9]{6}_[0-9]{6}_')
_DATE = re.compile(
    r'(?<![0-9])(?P<date>20[0-9]{2}(?:'
    r'[0-9]{4}|(?P<sep>[-_.])[0-9]{1,2}(?P=sep)[0-9]{1,2}|年[0-9]{1,2}月[0-9]{1,2}日?'
    r'))(?![0-9])(?:_(?P<clock>[0-9]{6})(?![0-9]))?'
)


def _first_timestamp(name: str) -> int | None:
    for match in _DATE.finditer(name):
        date_text = match['date']
        if date_text.isascii() and date_text.isdigit():
            year, month, day = date_text[:4], date_text[4:6], date_text[6:]
        else:
            year, month, day = re.findall(r'[0-9]+', date_text)
        try:
            date = datetime(int(year), int(month), int(day), tzinfo=_ZONE)
        except ValueError:
            continue
        clock = match['clock']
        if clock:
            try:
                date = date.replace(hour=int(clock[:2]), minute=int(clock[2:4]), second=int(clock[4:]))
            except ValueError:
                pass
        return int(date.timestamp())
    return None


def chan_filename_timestamp(name: str) -> int | None:
    """Prefer the lesson title date; use the export timestamp if the title has none."""
    title = _ASSET_ID.sub('', name)
    prefix = _EXPORT_PREFIX.match(title)
    if prefix:
        lesson = _first_timestamp(title[prefix.end():])
        if lesson is not None:
            return lesson
    return _first_timestamp(title)


def chan_timeline_date(path: Path) -> tuple[int | None, str | None]:
    """Fall back to the source file's birth time, never modification time."""
    timestamp = chan_filename_timestamp(path.stem)
    if timestamp is not None:
        return timestamp, 'filename'
    stat = path.stat()
    created = getattr(stat, 'st_birthtime', None)
    if created is None and os.name == 'nt':
        created = stat.st_ctime
    return (int(created), 'file_creation') if created and created > 0 else (None, None)
