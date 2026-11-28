"""岗位 CSV 导出：UTF-8 BOM、标准 CSV 转义、防公式注入、超过上限时显式标注截断。"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from . import storage

EXPORT_MAX_ROWS = 5000
EXPORT_COLUMNS = (
    "id", "title", "company", "location", "salary_text", "salary_min", "salary_max", "salary_currency",
    "salary_period", "salary_months", "employment_type", "work_types", "published_at", "score",
    "starred", "ignored", "note", "detail_status", "url", "company_url", "first_seen", "last_seen", "last_changed",
)
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")
_TZ = ZoneInfo("Asia/Shanghai")
_SNAPSHOT_PREFIX = b'{"columns":' + json.dumps(EXPORT_COLUMNS, separators=(",", ":")).encode() + b',"rows":['


def _cell_value(value: Any) -> str | int | float:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, (list, tuple)):
        value = "|".join(str(item) for item in value)
    return str(value)


def safe_cell(value: Any) -> str | int | float:
    """Prefix formula-like text with an apostrophe and preserve numeric cells."""
    cell = _cell_value(value)
    return "'" + cell if isinstance(cell, str) and cell.startswith(_FORMULA_PREFIXES) else cell


def _row(job: dict[str, Any]) -> list[Any]:
    row = []
    for column in EXPORT_COLUMNS:
        value = job.get(column)
        if column in {"first_seen", "last_seen", "last_changed"} and value is not None:
            value = datetime.fromtimestamp(float(value), _TZ).isoformat(timespec="seconds")
        row.append(value)
    return row


def export_jobs_csv(*, max_rows: int = EXPORT_MAX_ROWS, db_path: Any = None, **filters: Any) -> tuple[bytes, dict[str, Any]]:
    """Export every job matching ``storage.list_jobs`` filters (all pages, up to ``max_rows``).

    Returns ``(csv_bytes, meta)`` with ``meta = {"total", "exported", "truncated", "max_rows"}``.
    When truncated, a final row starting with ``#`` states how many rows were omitted, so the
    file itself never silently looks complete.
    """
    body, meta, _ = prepare_jobs_export(max_rows=max_rows, db_path=db_path, **filters)
    return body, meta


def prepare_jobs_export(
    *, max_rows: int = EXPORT_MAX_ROWS, max_snapshot_bytes: int = 0, db_path: Any = None, **filters: Any,
) -> tuple[bytes, dict[str, Any], bool]:
    """Read the filtered pages once. Return a bounded gateway snapshot or the original CSV."""
    filters.pop("limit", None)
    filters.pop("offset", None)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    snapshot_rows: list[bytes] = []
    snapshot_size = len(_SNAPSHOT_PREFIX)
    use_snapshot = snapshot_size <= max_snapshot_bytes

    def start_csv() -> None:
        writer.writerow(EXPORT_COLUMNS)
        # Numeric cells carry their Python spelling, including signs and trailing zeroes.
        for saved in snapshot_rows:
            writer.writerow(cell[0] if isinstance(cell, list) else safe_cell(cell) for cell in json.loads(saved))
        snapshot_rows.clear()

    if not use_snapshot:
        start_csv()
    exported, total = 0, 0
    while exported < max_rows:
        page = storage.list_jobs(limit=min(200, max_rows - exported), offset=exported, db_path=db_path, **filters)
        total = page["total"]
        for job in page["items"]:
            values = _row(job)
            if use_snapshot:
                cells = [cell if isinstance(cell, str) else (str(cell),) for cell in map(_cell_value, values)]
                encoded = json.dumps(cells, ensure_ascii=False, separators=(",", ":")).encode()
                snapshot_size += len(encoded) + bool(snapshot_rows)
                if snapshot_size <= max_snapshot_bytes:
                    snapshot_rows.append(encoded)
                    continue
                use_snapshot = False
                start_csv()
            writer.writerow(map(safe_cell, values))
        exported += len(page["items"])
        if not page["items"] or exported >= total:
            break
    if exported == 0:
        total = storage.list_jobs(limit=1, db_path=db_path, **filters)["total"]
    truncated = total > exported
    meta = {"total": total, "exported": exported, "truncated": truncated, "max_rows": max_rows}
    if use_snapshot:
        suffix = b'],"total":%d,"max_rows":%d}' % (total, max_rows)
        if snapshot_size + len(suffix) <= max_snapshot_bytes:
            return _SNAPSHOT_PREFIX + b",".join(snapshot_rows) + suffix, meta, True
        start_csv()
    if truncated:
        writer.writerow([f"# 已截断：共 {total} 条，仅导出前 {exported} 条（上限 {max_rows}）；请缩小筛选条件后再导出"])
    return buffer.getvalue().encode("utf-8-sig"), meta, False
