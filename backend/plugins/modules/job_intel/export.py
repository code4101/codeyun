"""岗位 CSV 导出：UTF-8 BOM、标准 CSV 转义、防公式注入、超过上限时显式标注截断。"""
from __future__ import annotations

import csv
import io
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


def safe_cell(value: Any) -> Any:
    """Neutralise spreadsheet formulas: text starting with ``= + - @`` / tab / CR / LF gets a ``'`` prefix.

    Numbers stay numeric; ``None`` becomes an empty cell; lists are joined with ``|``.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, (list, tuple)):
        value = "|".join(str(item) for item in value)
    text = str(value)
    return "'" + text if text.startswith(_FORMULA_PREFIXES) else text


def _row(job: dict[str, Any]) -> list[Any]:
    row = []
    for column in EXPORT_COLUMNS:
        value = job.get(column)
        if column in {"first_seen", "last_seen", "last_changed"} and value is not None:
            value = datetime.fromtimestamp(float(value), _TZ).isoformat(timespec="seconds")
        row.append(safe_cell(value))
    return row


def export_jobs_csv(*, max_rows: int = EXPORT_MAX_ROWS, db_path: Any = None, **filters: Any) -> tuple[bytes, dict[str, Any]]:
    """Export every job matching ``storage.list_jobs`` filters (all pages, up to ``max_rows``).

    Returns ``(csv_bytes, meta)`` with ``meta = {"total", "exported", "truncated", "max_rows"}``.
    When truncated, a final row starting with ``#`` states how many rows were omitted, so the
    file itself never silently looks complete.
    """
    filters.pop("limit", None)
    filters.pop("offset", None)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(EXPORT_COLUMNS)
    exported, total, offset = 0, 0, 0
    while exported < max_rows:
        page = storage.list_jobs(limit=min(200, max_rows - exported), offset=offset, db_path=db_path, **filters)
        total = page["total"]
        for job in page["items"]:
            writer.writerow(_row(job))
        exported += len(page["items"])
        offset += len(page["items"])
        if not page["items"] or offset >= total:
            break
    if exported == 0:
        total = storage.list_jobs(limit=1, db_path=db_path, **filters)["total"]
    truncated = total > exported
    if truncated:
        writer.writerow([f"# 已截断：共 {total} 条，仅导出前 {exported} 条（上限 {max_rows}）；请缩小筛选条件后再导出"])
    meta = {"total": total, "exported": exported, "truncated": truncated, "max_rows": max_rows}
    return buffer.getvalue().encode("utf-8-sig"), meta
