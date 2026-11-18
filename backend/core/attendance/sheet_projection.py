"""Attendance sheet projections: tracking order, archived styles and completion rows.

Consumes and returns document dictionaries; persistence, access checks and
scheduling stay with the calling application. Shared changes use staged release."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import re
from typing import Any

from fastapi import HTTPException

from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable

# Core consumers do not pass through note_sheets' HTTP import bootstrap.
ensure_attendance_engine_importable()

from xlsln.kq5034.engine.monthly_template_rules import (
    NOTE_SHEET_REGISTRATION_FROZEN_AT_COLUMN,
    NOTE_SHEET_REGISTRATION_TRACKING_DEADLINE_COLUMN,
    NOTE_SHEET_REGISTRATION_TRACKING_GROUP_COLUMN,
    NOTE_SHEET_REGISTRATION_TRACKING_STATUS_COLUMN,
    _attendance_row_has_completion,
    _find_attendance_column_index,
    _format_attendance_date_serial,
    _order_active_attendance_summary_rows,
)
from xlsln.kq5034.engine.summary_rows import realign_summary_entity_rows

from backend.core.notes.sheet_document import (
    _extract_document_entity_cells,
    _extract_document_entity_columns,
    _extract_document_entity_rows,
    _extract_document_grid_rows,
    extract_document_rows,
    _get_column_index,
    _get_document_entity_column_id,
    _get_document_entity_row_id,
    _get_formula_reference_row_offset,
    normalize_document_columns,
    normalize_document_data_start_row,
    _normalize_document_json,
    _normalize_sheet_row,
    _normalize_sheet_text,
    _remap_cell_meta_rows,
    _remap_document_entity_data_rows,
    _remap_row_formula_cell_references,
    replace_document_data_rows,
    _serial_to_date_parts,
    _set_entity_cell_style,
    _set_row_cell_value,
)

NOTE_SHEET_REGISTRATION_FROZEN_GROUP = "A组"
NOTE_SHEET_REGISTRATION_FROZEN_STATUS = "已冻结"
NOTE_SHEET_REGISTRATION_ACTIVE_GROUP = "B组"
NOTE_SHEET_REGISTRATION_ACTIVE_STATUS = "追踪中"
NOTE_SHEET_REGISTRATION_ARCHIVED_BACKGROUND = "#F2F2F2"
NOTE_SHEET_REGISTRATION_ARCHIVED_TEXT = "#6B7280"

def _registration_cutoff_date(now: date | None = None) -> date:
    current = now or date.today()
    month_index = current.year * 12 + (current.month - 1) - 2
    year = month_index // 12
    month = month_index % 12 + 1
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    last_day = (next_month - timedelta(days=1)).day
    return date(year, month, min(current.day, last_day))

def _add_registration_months(value: date, months: int) -> date:
    month_index = value.year * 12 + (value.month - 1) + months
    year = month_index // 12
    month = month_index % 12 + 1
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    last_day = (next_month - timedelta(days=1)).day
    return date(year, month, min(value.day, last_day))

def _parse_registration_submitted_at_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        parts = _serial_to_date_parts(float(value))
        return datetime(parts[0], parts[1], parts[2]) if parts else None

    text = _normalize_sheet_text(value)
    if not text:
        return None
    normalized = text.replace("T", " ")
    if re.fullmatch(r"-?\d+(?:\.\d+)?", normalized):
        parts = _serial_to_date_parts(float(normalized))
        return datetime(parts[0], parts[1], parts[2]) if parts else None
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M",
        "%Y年%m月%d日 %H:%M:%S",
        "%Y年%m月%d日 %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%Y年%m月%d日",
        "%Y%m%d%H%M%S",
        "%Y%m%d%H%M",
        "%Y%m%d",
    ):
        try:
            return datetime.strptime(normalized, fmt)
        except ValueError:
            continue
    return None

def _format_registration_tracking_date(value: date) -> str:
    return value.isoformat()

def _format_registration_tracking_datetime(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S")

def _is_registration_archived_style(style: Any) -> bool:
    if not isinstance(style, dict):
        return False
    return (
        _normalize_sheet_text(style.get("background_color")).upper() == NOTE_SHEET_REGISTRATION_ARCHIVED_BACKGROUND
        and _normalize_sheet_text(style.get("text_color")).upper() == NOTE_SHEET_REGISTRATION_ARCHIVED_TEXT
    )

def _is_archived_attendance_row(row: list[Any], columns: list[str]) -> bool:
    tracking_group_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_TRACKING_GROUP_COLUMN)
    tracking_status_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_TRACKING_STATUS_COLUMN)
    frozen_at_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_FROZEN_AT_COLUMN)
    if tracking_group_index >= 0 and _normalize_sheet_text(row[tracking_group_index]) == NOTE_SHEET_REGISTRATION_FROZEN_GROUP:
        return True
    if tracking_status_index >= 0 and _normalize_sheet_text(row[tracking_status_index]) == NOTE_SHEET_REGISTRATION_FROZEN_STATUS:
        return True
    if frozen_at_index >= 0 and _normalize_sheet_text(row[frozen_at_index]):
        return True
    return False

def _parse_attendance_registration_datetime(value: Any, *, now: date | None = None) -> datetime | None:
    parsed = _parse_registration_submitted_at_datetime(value)
    if parsed is not None:
        return parsed
    text = _normalize_sheet_text(value)
    if not text:
        return None
    current = now or date.today()
    for fmt in ("%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y/%m/%d"):
        try:
            parsed_without_year = datetime.strptime(f"{current.year}/{text}", fmt)
        except ValueError:
            continue
        return parsed_without_year
    return None

def _is_attendance_tracking_sheet(columns: list[str]) -> bool:
    if _get_column_index(columns, "报名日期") < 0:
        return False
    return any(
        _get_column_index(columns, header) >= 0
        for header in (
            NOTE_SHEET_REGISTRATION_TRACKING_GROUP_COLUMN,
            NOTE_SHEET_REGISTRATION_TRACKING_STATUS_COLUMN,
            NOTE_SHEET_REGISTRATION_TRACKING_DEADLINE_COLUMN,
            NOTE_SHEET_REGISTRATION_FROZEN_AT_COLUMN,
        )
    )

def _apply_attendance_tracking_values_to_row(
    row: list[Any],
    columns: list[str],
    *,
    now: date | None = None,
) -> bool:
    submitted_at_index = _get_column_index(columns, "报名日期")
    group_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_TRACKING_GROUP_COLUMN)
    status_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_TRACKING_STATUS_COLUMN)
    deadline_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_TRACKING_DEADLINE_COLUMN)
    frozen_at_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_FROZEN_AT_COLUMN)
    if submitted_at_index < 0:
        return False

    submitted_at = _parse_attendance_registration_datetime(row[submitted_at_index], now=now)
    current_date = now or date.today()
    current_datetime = datetime.combine(current_date, datetime.now().time()) if now is not None else datetime.now()
    changed = False

    def set_cell(column_index: int, value: str) -> None:
        nonlocal changed
        if column_index < 0 or column_index >= len(row):
            return
        if _normalize_sheet_text(row[column_index]) == value:
            return
        row[column_index] = value
        changed = True

    if submitted_at is None:
        return False

    submitted_date = submitted_at.date()
    archived = submitted_date < _registration_cutoff_date(current_date)
    if archived:
        set_cell(group_index, NOTE_SHEET_REGISTRATION_FROZEN_GROUP)
        set_cell(status_index, NOTE_SHEET_REGISTRATION_FROZEN_STATUS)
        if frozen_at_index >= 0 and not _normalize_sheet_text(row[frozen_at_index]):
            set_cell(frozen_at_index, _format_registration_tracking_datetime(current_datetime))
    else:
        if group_index >= 0 and _normalize_sheet_text(row[group_index]) in {"", NOTE_SHEET_REGISTRATION_FROZEN_GROUP}:
            set_cell(group_index, NOTE_SHEET_REGISTRATION_ACTIVE_GROUP)
        set_cell(status_index, NOTE_SHEET_REGISTRATION_ACTIVE_STATUS)
        set_cell(frozen_at_index, "")
    set_cell(deadline_index, _format_registration_tracking_date(_add_registration_months(submitted_date, 2)))
    return changed

def _attendance_dynamic_group_sort_key(
    row: list[Any],
    columns: list[str],
    source_index: int,
    *,
    now: date | None = None,
) -> tuple[Any, ...]:
    submitted_at_index = _get_column_index(columns, "报名日期")
    submitted_at = (
        _parse_attendance_registration_datetime(row[submitted_at_index], now=now)
        if submitted_at_index >= 0
        else None
    )
    if submitted_at is None:
        return 0, 1, source_index
    day = submitted_at.date().toordinal()
    second = submitted_at.hour * 3600 + submitted_at.minute * 60 + submitted_at.second
    if day >= _registration_cutoff_date(now).toordinal():
        return 0, 0, day, second, source_index
    return 1, 0, -day, -second, source_index

def order_attendance_rows_by_dynamic_expiration(
    document_json: dict[str, Any],
    *,
    now: date | None = None,
) -> tuple[dict[str, Any], int]:
    """Project tracking groups and row order; return the number of repaired rows."""
    normalized = _normalize_document_json(document_json)
    columns = normalize_document_columns(normalized)
    if not _is_attendance_tracking_sheet(columns):
        return normalized, 0

    rows: list[list[Any]] = []
    tracking_changed_count = 0
    for row in extract_document_rows(normalized):
        next_row = _normalize_sheet_row(row, len(columns))
        if _apply_attendance_tracking_values_to_row(next_row, columns, now=now):
            tracking_changed_count += 1
        rows.append(next_row)

    ordered_source_indexes = sorted(
        range(len(rows)),
        key=lambda index: _attendance_dynamic_group_sort_key(rows[index], columns, index, now=now),
    )
    order_changed = ordered_source_indexes != list(range(len(rows)))
    if order_changed or tracking_changed_count > 0:
        row_index_map = {
            source_index: target_index
            for target_index, source_index in enumerate(ordered_source_indexes)
        }
        formula_row_offset = _get_formula_reference_row_offset(normalized)
        next_rows = [
            _remap_row_formula_cell_references(
                rows[source_index],
                columns=columns,
                row_index_map=row_index_map,
                row_index_offset=formula_row_offset,
            )
            for source_index in ordered_source_indexes
        ]
        next_document = replace_document_data_rows({
            **normalized,
            "columns": columns,
        }, next_rows)
        if isinstance(normalized.get("cell_meta"), dict):
            next_document["cell_meta"] = _remap_cell_meta_rows(
                normalized.get("cell_meta"),
                row_index_map,
                row_offset=normalize_document_data_start_row(normalized),
            )
        next_document = _remap_document_entity_data_rows(
            next_document,
            normalized,
            row_index_map=row_index_map,
            data_row_count=len(rows),
        )
    else:
        next_rows = rows
        next_document = normalized
    next_document, style_repaired_count = _apply_attendance_archived_row_styles(
        next_document,
        next_rows,
        columns,
    )
    return next_document, tracking_changed_count + style_repaired_count + (1 if order_changed else 0)

def _remove_entity_cell_archived_style(
    document_json: dict[str, Any],
    *,
    document_row: int,
    column_index: int,
) -> bool:
    entity_rows = _extract_document_entity_rows(document_json)
    entity_columns = _extract_document_entity_columns(document_json)
    if document_row < 0 or document_row >= len(entity_rows) or column_index < 0 or column_index >= len(entity_columns):
        return False

    row_id = _get_document_entity_row_id(entity_rows[document_row])
    column_id = _get_document_entity_column_id(entity_columns[column_index])
    if not row_id or not column_id:
        return False

    entity_cells = _extract_document_entity_cells(document_json)
    row_cells = dict(entity_cells.get(row_id)) if isinstance(entity_cells.get(row_id), dict) else {}
    current_cell = row_cells.get(column_id)
    if not isinstance(current_cell, dict) or not _is_registration_archived_style(current_cell.get("style")):
        return False

    next_cell = dict(current_cell)
    next_cell.pop("style", None)
    if next_cell:
        row_cells[column_id] = next_cell
    else:
        row_cells.pop(column_id, None)
    if row_cells:
        entity_cells[row_id] = row_cells
    else:
        entity_cells.pop(row_id, None)
    document_json["entity_cells"] = entity_cells
    return True

def _apply_attendance_archived_row_styles(
    document_json: dict[str, Any],
    rows: list[list[Any]],
    columns: list[str],
) -> tuple[dict[str, Any], int]:
    if not rows or not columns:
        return document_json, 0

    next_document = dict(document_json)
    cell_meta = dict(next_document.get("cell_meta")) if isinstance(next_document.get("cell_meta"), dict) else {}
    row_offset = normalize_document_data_start_row(next_document) if _extract_document_grid_rows(next_document) else 0
    archived_style = {
        "background_color": NOTE_SHEET_REGISTRATION_ARCHIVED_BACKGROUND,
        "text_color": NOTE_SHEET_REGISTRATION_ARCHIVED_TEXT,
    }
    changed_rows: set[int] = set()

    for row_index, row in enumerate(rows):
        archived = _is_archived_attendance_row(_normalize_sheet_row(row, len(columns)), columns)
        document_row = row_offset + row_index
        for column_index in range(len(columns)):
            key = f"{document_row}:{column_index}"
            current_meta = cell_meta.get(key)
            next_meta = dict(current_meta) if isinstance(current_meta, dict) else {}
            current_style = next_meta.get("style")
            next_style = dict(current_style) if isinstance(current_style, dict) else {}
            if archived:
                merged_style = {**next_style, **archived_style}
                if next_style != merged_style:
                    next_meta["style"] = merged_style
                    cell_meta[key] = next_meta
                    changed_rows.add(row_index)
                if _set_entity_cell_style(
                    next_document,
                    document_row=document_row,
                    column_index=column_index,
                    style=merged_style,
                ):
                    changed_rows.add(row_index)
                continue

            if _is_registration_archived_style(next_style):
                next_style.pop("background_color", None)
                next_style.pop("text_color", None)
                if next_style:
                    next_meta["style"] = next_style
                else:
                    next_meta.pop("style", None)
                if next_meta:
                    cell_meta[key] = next_meta
                else:
                    cell_meta.pop(key, None)
                changed_rows.add(row_index)
            if _remove_entity_cell_archived_style(
                next_document,
                document_row=document_row,
                column_index=column_index,
            ):
                changed_rows.add(row_index)

    next_document["cell_meta"] = cell_meta
    return next_document, len(changed_rows)

def set_attendance_summary_row_completed(
    document_json: dict[str, Any],
    *,
    row_index: int,
    completion_date: date,
) -> tuple[dict[str, Any], int]:
    """Mark completion and move the row with formulas/identity; return its new index."""
    return _place_attendance_summary_row(
        document_json,
        row_index=row_index,
        completion_value=_format_attendance_date_serial(completion_date),
    )

def reopen_attendance_summary_row(
    document_json: dict[str, Any],
    *,
    row_index: int,
) -> tuple[dict[str, Any], int]:
    """Inverse of completion: clear the node and move the row back to the active block.

    Formula references, cell styles and row_ids travel with the row; the active
    block then takes its canonical order. Archived rows keep their relative order.
    """
    next_document, next_row_index = _place_attendance_summary_row(
        document_json, row_index=row_index, completion_value="",
    )
    row_ids = list(next_document.get("row_ids") or [])
    row_id = row_ids[next_row_index] if next_row_index < len(row_ids) else None
    next_document = _order_active_attendance_summary_rows(next_document)
    ordered_ids = list(next_document.get("row_ids") or [])
    if row_id is not None and row_id in ordered_ids:
        next_row_index = ordered_ids.index(row_id)
    next_document = realign_summary_entity_rows(next_document)
    return next_document, next_row_index

def _place_attendance_summary_row(
    document_json: dict[str, Any],
    *,
    row_index: int,
    completion_value: str,
) -> tuple[dict[str, Any], int]:
    normalized = _normalize_document_json(document_json)
    columns = normalize_document_columns(normalized)
    rows = extract_document_rows(normalized)
    completed_index = _find_attendance_column_index(columns, "completed_date")
    if completed_index is None:
        raise HTTPException(status_code=400, detail="当前表缺少考勤实际完成结点字段")
    if row_index < 0 or row_index >= len(rows):
        raise HTTPException(status_code=400, detail="row_index 超出表格范围")

    completed_row = _set_row_cell_value(
        rows[row_index],
        columns,
        completed_index,
        completion_value,
    )
    remaining_rows = [
        (source_index, row)
        for source_index, row in enumerate(rows)
        if source_index != row_index
    ]
    insert_index = next(
        (
            index
            for index, (_source_index, row) in enumerate(remaining_rows)
            if _attendance_row_has_completion(row, columns, completed_index)
        ),
        len(remaining_rows),
    )
    ordered_rows = [
        *remaining_rows[:insert_index],
        (row_index, completed_row),
        *remaining_rows[insert_index:],
    ]
    row_index_map = {
        source_index: target_index
        for target_index, (source_index, _row) in enumerate(ordered_rows)
    }
    formula_row_offset = _get_formula_reference_row_offset(normalized)
    next_rows = [
        _remap_row_formula_cell_references(
            row,
            columns=columns,
            row_index_map=row_index_map,
            row_index_offset=formula_row_offset,
        )
        for _source_index, row in ordered_rows
    ]
    next_document = replace_document_data_rows({
        **normalized,
        "columns": columns,
    }, next_rows)
    if isinstance(normalized.get("cell_meta"), dict):
        next_document["cell_meta"] = _remap_cell_meta_rows(
            normalized.get("cell_meta"),
            row_index_map,
            row_offset=normalize_document_data_start_row(normalized),
        )
    # Row identity must travel with the course: row_ids address patches and
    # key entity styles, so a reorder without them reattaches another course.
    row_ids = normalized.get("row_ids")
    if isinstance(row_ids, list) and len(row_ids) == len(rows):
        next_document["row_ids"] = [row_ids[source_index] for source_index, _row in ordered_rows]
        next_document = realign_summary_entity_rows(next_document)
    return next_document, row_index_map[row_index]

