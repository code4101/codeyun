"""Questionnaire worksheet projections, with no storage or engine lifecycle.

Columns, inline course links, row identities and entity cells are derived here.
Callers retain ownership of persistence, permissions and transaction boundaries.
"""
from __future__ import annotations

import json
import re
import hashlib
from typing import Any
from fastapi import HTTPException
from backend.models import AttendanceWjxDataEntry
from backend.core.notes import sheet_inline_links as note_sheet_inline_links


LOCAL_FEEDBACK_SEQ_START = 645


ATTENDANCE_WJX_SUBMITTED_AT_DISPLAY_FORMAT = 'case(is_current_year, "mm/dd hh:mm", "yyyy/mm/dd hh:mm")'


ATTENDANCE_WJX_AI_COLUMN = "AI初判"


ATTENDANCE_WJX_DEPRECATED_DATA_COLUMNS = {"AI初判报告"}


ATTENDANCE_WJX_DATA_COLUMNS = [
    "序号",
    "提交时间",
    "来源",
    "课程",
    "考勤负责人",
    "学号",
    "姓名",
    "修正需求",
    "补充说明",
    "处理状态",
    ATTENDANCE_WJX_AI_COLUMN,
]


ATTENDANCE_WJX_OMITTED_COURSE_OWNER_NAMES = ("陈坤泽",)


FEEDBACK_COURSE_FIELD_BINDINGS: dict[str, tuple[str, int]] = {
    "course_name": ("课程名称", 1),
    "online_sheet": ("在线考勤表", 2),
    "course_owner": ("考勤负责人", 3),
    "completed_date": ("考勤实际完成结点", 10),
    "start_date": ("课程开始日期", 8),
}


def _create_default_attendance_wjx_sheet_document() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "columns": list(ATTENDANCE_WJX_DATA_COLUMNS),
        "rows": [],
        "column_configs": {
            "序号": {"value_type": "number", "allow_empty": False, "display_mode": "single_line"},
            "提交时间": {
                "value_type": "date",
                "display_format": ATTENDANCE_WJX_SUBMITTED_AT_DISPLAY_FORMAT,
                "display_mode": "single_line",
            },
            "来源": {"display_mode": "single_line"},
            "考勤负责人": {"display_mode": "single_line"},
            "学号": {"display_mode": "single_line"},
            "姓名": {"display_mode": "single_line"},
            ATTENDANCE_WJX_AI_COLUMN: {"display_mode": "wrap"},
        },
        "view_settings": {
            "show_row_numbers": True,
            "row_marker_numbering": "global",
            "row_marker_origin": "sheet",
            "show_column_markers": True,
            "column_marker_style": "letters",
            "frozen_column_count": 0,
            "pagination": {
                "enabled": True,
                "page_size": 100,
            },
        },
    }


def _normalize_attendance_wjx_sheet_cell(value: Any) -> str:
    return _normalize_wjx_data_text(value)


def _coerce_inline_cell_object(value: Any) -> dict[str, Any] | None:
    return note_sheet_inline_links.coerce_inline_cell_object(value)


def _extract_inline_cell_text(value: Any) -> str:
    record = _coerce_inline_cell_object(value)
    if record is not None:
        for key in ("value", "text", "title", "label", "name"):
            if key in record:
                text = _extract_inline_cell_text(record.get(key))
                if text:
                    return text
        link = record.get("link")
        if isinstance(link, dict):
            return _extract_inline_cell_text(link.get("title") or link.get("url"))
        return ""

    if isinstance(value, (list, tuple)):
        return ", ".join(
            text
            for text in (_extract_inline_cell_text(item) for item in value)
            if text
        )
    return _normalize_scalar_wjx_data_text(value)


def _extract_inline_cell_link_url(value: Any) -> str:
    record = _coerce_inline_cell_object(value)
    if record is None:
        return ""
    link = record.get("link")
    if not isinstance(link, dict):
        return ""
    return _extract_inline_cell_text(link.get("url"))


def _normalize_attendance_wjx_course_owner_display(value: Any) -> str:
    text = _normalize_attendance_wjx_sheet_cell(value)
    if not text:
        return ""
    for omitted_name in ATTENDANCE_WJX_OMITTED_COURSE_OWNER_NAMES:
        text = text.replace(omitted_name, "")
    text = re.sub(r"[，、/／]+", ",", text)
    text = re.sub(r"\s*,\s*", ", ", text)
    text = re.sub(r"(?:,\s*){2,}", ", ", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip(" ,")


def _normalize_attendance_wjx_sheet_source_columns(value: Any) -> list[str]:
    columns: list[str] = []
    seen: set[str] = set()
    if isinstance(value, list):
        for item in value:
            header = str(item or "").strip()
            if header and header not in seen:
                columns.append(header)
                seen.add(header)
    return columns


def _normalize_attendance_wjx_sheet_columns(value: Any) -> list[str]:
    source_columns = _normalize_attendance_wjx_sheet_source_columns(value)
    columns: list[str] = []
    seen: set[str] = set()
    for header in ATTENDANCE_WJX_DATA_COLUMNS:
        if header not in seen:
            columns.append(header)
            seen.add(header)
    for header in source_columns:
        if header in ATTENDANCE_WJX_DEPRECATED_DATA_COLUMNS:
            continue
        if header not in seen:
            columns.append(header)
            seen.add(header)
    return columns


def _normalize_attendance_wjx_sheet_row(
    row: Any,
    columns: list[str],
    *,
    source_columns: list[str] | None = None,
) -> list[str]:
    if isinstance(row, dict):
        values = []
        for column in columns:
            if column == ATTENDANCE_WJX_AI_COLUMN:
                values.append(_normalize_attendance_wjx_sheet_cell(row.get(column) or row.get("AI初判报告", "")))
            else:
                values.append(_normalize_attendance_wjx_sheet_cell(row.get(column, "")))
    elif isinstance(row, list):
        source_values = [_normalize_attendance_wjx_sheet_cell(cell) for cell in row]
        if source_columns:
            source_by_header = {
                header: source_values[index] if index < len(source_values) else ""
                for index, header in enumerate(source_columns)
            }
            values = []
            for column in columns:
                if column == ATTENDANCE_WJX_AI_COLUMN:
                    values.append(source_by_header.get(column) or source_by_header.get("AI初判报告", ""))
                else:
                    values.append(source_by_header.get(column, ""))
        else:
            values = source_values
    else:
        values = []
    if len(values) < len(columns):
        values.extend([""] * (len(columns) - len(values)))
    return values[:len(columns)]


def _parse_attendance_wjx_sheet_seq_text(value: Any) -> int | None:
    text = _normalize_attendance_wjx_sheet_cell(value)
    if not text:
        return None
    if re.fullmatch(r"\d+(?:\.0+)?", text):
        return int(float(text))
    return None


def _deduplicate_attendance_wjx_sheet_rows(rows: list[list[str]], columns: list[str]) -> list[list[str]]:
    try:
        seq_index = columns.index("序号")
    except ValueError:
        return rows

    field_indexes = {header: index for index, header in enumerate(columns)}

    def cell(row: list[str], header: str) -> str:
        index = field_indexes.get(header)
        if index is None or index >= len(row):
            return ""
        return _normalize_attendance_wjx_sheet_cell(row[index])

    def score(row: list[str]) -> int:
        # Prefer rows that preserve manual processing and AI diagnosis.
        total = 0
        if cell(row, "处理状态"):
            total += 100000
        if cell(row, ATTENDANCE_WJX_AI_COLUMN):
            total += 10000
        if cell(row, "补充说明"):
            total += 1000
        if cell(row, "修正需求"):
            total += 100
        total += sum(1 for value in row if _normalize_attendance_wjx_sheet_cell(value))
        return total

    best_by_seq: dict[int, int] = {}
    seq_count = 0
    for index, row in enumerate(rows):
        seq = _parse_attendance_wjx_sheet_seq_text(row[seq_index] if seq_index < len(row) else "")
        if seq is None:
            continue
        seq_count += 1
        current_best = best_by_seq.get(seq)
        if current_best is None or (score(row), -index) > (score(rows[current_best]), -current_best):
            best_by_seq[seq] = index

    if len(best_by_seq) == seq_count:
        return rows

    kept_indexes = set(best_by_seq.values())
    deduped_rows: list[list[str]] = []
    for index, row in enumerate(rows):
        seq = _parse_attendance_wjx_sheet_seq_text(row[seq_index] if seq_index < len(row) else "")
        if seq is None or index in kept_indexes:
            deduped_rows.append(row)
    return deduped_rows


def _build_attendance_wjx_sheet_column_index_map(
    source_columns: list[str],
    target_columns: list[str],
) -> dict[int, int]:
    if not source_columns:
        return {}
    target_by_header = {header: index for index, header in enumerate(target_columns)}
    return {
        source_index: target_by_header[header]
        for source_index, header in enumerate(source_columns)
        if header in target_by_header
    }


def _remap_attendance_wjx_sheet_cell_meta_columns(
    cell_meta: Any,
    *,
    source_columns: list[str],
    target_columns: list[str],
) -> dict[str, Any] | None:
    if not isinstance(cell_meta, dict):
        return None
    column_index_map = _build_attendance_wjx_sheet_column_index_map(source_columns, target_columns)
    if not column_index_map:
        return dict(cell_meta)

    remapped: dict[str, Any] = {}
    for key, value in cell_meta.items():
        position = _parse_attendance_wjx_sheet_cell_meta_key(key)
        if position is None:
            remapped[str(key)] = value
            continue
        row_index, source_column_index = position
        target_column_index = column_index_map.get(source_column_index, source_column_index)
        remapped[f"{row_index}:{target_column_index}"] = value
    return remapped


def _strip_attendance_wjx_sheet_cell_meta_links(cell_meta: Any) -> dict[str, Any]:
    if not isinstance(cell_meta, dict):
        return {}
    next_meta: dict[str, Any] = {}
    for key, entry in cell_meta.items():
        if not isinstance(entry, dict):
            next_meta[str(key)] = entry
            continue
        next_entry = dict(entry)
        next_entry.pop("link", None)
        if next_entry:
            next_meta[str(key)] = next_entry
    return next_meta


def _apply_attendance_wjx_sheet_inline_links_to_rows(
    rows: list[list[Any]],
    rows_source: Any,
    *,
    source_columns: list[str],
    target_columns: list[str],
) -> bool:
    if not isinstance(rows_source, list):
        return False
    source_index_by_target: dict[int, int] = {}
    for target_index, header in enumerate(target_columns):
        try:
            source_index_by_target[target_index] = source_columns.index(header)
        except ValueError:
            continue

    changed = False
    for row_index, row in enumerate(rows):
        source_row = rows_source[row_index] if row_index < len(rows_source) else None
        if not isinstance(source_row, list):
            continue
        for target_index, source_index in source_index_by_target.items():
            if source_index >= len(source_row) or target_index >= len(row):
                continue
            url = _extract_inline_cell_link_url(source_row[source_index])
            if not url:
                continue
            next_cell = {
                "value": _extract_inline_cell_text(row[target_index]),
                "link": {"url": url},
            }
            if row[target_index] != next_cell:
                row[target_index] = next_cell
                changed = True
    return changed


def _remap_attendance_wjx_sheet_column_widths(
    column_widths: Any,
    *,
    source_columns: list[str],
    target_columns: list[str],
) -> list[Any] | None:
    if not isinstance(column_widths, list):
        return None
    if not source_columns:
        return list(column_widths)

    source_index_by_header = {header: index for index, header in enumerate(source_columns)}
    course_width = ""
    course_source_index = source_index_by_header.get("课程")
    if course_source_index is not None and course_source_index < len(column_widths):
        course_width = column_widths[course_source_index]

    remapped: list[Any] = []
    for header in target_columns:
        source_index = source_index_by_header.get(header)
        if source_index is not None and source_index < len(column_widths):
            remapped.append(column_widths[source_index])
        elif header == "考勤负责人" and course_width != "":
            remapped.append(course_width)
        else:
            remapped.append(None)
    return remapped


def _normalize_attendance_wjx_sheet_data_start_row(document_json: dict[str, Any]) -> int:
    grid_rows = document_json.get("grid_rows")
    if not isinstance(grid_rows, list):
        return 0
    try:
        return max(int(document_json.get("data_start_row") or 0), 0)
    except (TypeError, ValueError):
        return 0


def _rebuild_attendance_wjx_sheet_entity_model(document_json: dict[str, Any]) -> dict[str, Any]:
    """Bind questionnaire row identities and entity cells to the stable sequence field."""
    document = dict(document_json)
    columns = list(document.get("columns") or [])
    rows = list(document.get("rows") or [])
    data_start_row = _normalize_attendance_wjx_sheet_data_start_row(document)
    try:
        field_row_index = int(document.get("field_row_index") or 0)
    except (TypeError, ValueError):
        field_row_index = 0

    source_column_ids = document.get("column_ids")
    column_ids: list[str] = []
    seen_column_ids: set[str] = set()
    for index, header in enumerate(columns):
        candidate = ""
        if isinstance(source_column_ids, list) and index < len(source_column_ids):
            candidate = str(source_column_ids[index] or "").strip()
        if not candidate or candidate in seen_column_ids:
            digest = hashlib.sha1(str(header).encode("utf-8")).hexdigest()[:12]
            candidate = f"col_wjx_{digest}"
        seen_column_ids.add(candidate)
        column_ids.append(candidate)

    row_ids: list[str] = []
    seen_row_ids: set[str] = set()
    for index, row in enumerate(rows):
        seq = _parse_attendance_wjx_sheet_seq_text(row[0] if isinstance(row, list) and row else "")
        if seq is not None:
            candidate = f"row_wjx_{seq}"
        else:
            payload = json.dumps(row, ensure_ascii=False, sort_keys=True, default=str)
            digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]
            candidate = f"row_wjx_unkeyed_{digest}"
        if candidate in seen_row_ids:
            candidate = f"{candidate}_{index + 1}"
        seen_row_ids.add(candidate)
        row_ids.append(candidate)

    header_row_ids = [
        "field_wjx" if index == field_row_index else f"header_wjx_{index + 1}"
        for index in range(data_start_row)
    ]
    entity_rows = [
        {
            "id": row_id,
            "kind": "field" if index == field_row_index else "header_group",
        }
        for index, row_id in enumerate(header_row_ids)
    ] + [{"id": row_id, "kind": "data"} for row_id in row_ids]
    entity_columns = [
        {"id": column_id, "header": header}
        for column_id, header in zip(column_ids, columns)
    ]

    grid_rows = document.get("grid_rows")
    prefix_rows = list(grid_rows[:data_start_row]) if isinstance(grid_rows, list) else []
    while len(prefix_rows) < data_start_row:
        prefix_rows.append(columns if len(prefix_rows) == field_row_index else [""] * len(columns))
    entity_cells: dict[str, dict[str, dict[str, Any]]] = {}
    for row_id, row in zip([*header_row_ids, *row_ids], [*prefix_rows, *rows]):
        source_row = list(row) if isinstance(row, list) else []
        row_cells: dict[str, dict[str, Any]] = {}
        for column_index, column_id in enumerate(column_ids):
            value = _extract_inline_cell_text(
                source_row[column_index] if column_index < len(source_row) else ""
            )
            if value:
                row_cells[column_id] = {"value": value}
        if row_cells:
            entity_cells[row_id] = row_cells

    document["column_ids"] = column_ids
    document["row_ids"] = row_ids
    document["entity_columns"] = entity_columns
    document["entity_rows"] = entity_rows
    document["entity_cells"] = entity_cells
    return document


def _normalize_attendance_wjx_sheet_document(value: Any) -> dict[str, Any]:
    source = dict(value) if isinstance(value, dict) else {}
    source_columns = _normalize_attendance_wjx_sheet_source_columns(source.get("columns"))
    source_has_ai_column = ATTENDANCE_WJX_AI_COLUMN in source_columns
    columns = _normalize_attendance_wjx_sheet_columns(source.get("columns"))
    rows_source = source.get("rows")
    rows = [
        _normalize_attendance_wjx_sheet_row(row, columns, source_columns=source_columns)
        for row in (rows_source if isinstance(rows_source, list) else [])
    ]
    rows = _deduplicate_attendance_wjx_sheet_rows(rows, columns)

    default_document = _create_default_attendance_wjx_sheet_document()
    source_column_configs = source.get("column_configs") if isinstance(source.get("column_configs"), dict) else {}
    column_configs = dict(source_column_configs)
    for header, config in default_document["column_configs"].items():
        if header == ATTENDANCE_WJX_AI_COLUMN and source_has_ai_column:
            if isinstance(column_configs.get(header), dict):
                column_configs[header] = dict(column_configs[header])
            continue
        if not isinstance(column_configs.get(header), dict):
            column_configs[header] = dict(config)
            continue
        merged_config = dict(config)
        merged_config.update(column_configs[header])
        column_configs[header] = merged_config
    for header in ATTENDANCE_WJX_DEPRECATED_DATA_COLUMNS:
        column_configs.pop(header, None)
    if not source_has_ai_column:
        ai_config = dict(column_configs.get(ATTENDANCE_WJX_AI_COLUMN) or {})
        ai_config.setdefault("display_mode", "wrap")
        column_configs[ATTENDANCE_WJX_AI_COLUMN] = ai_config
    if not isinstance(source_column_configs.get("考勤负责人"), dict) and isinstance(column_configs.get("课程"), dict):
        owner_config = dict(column_configs["课程"])
        owner_config.setdefault("display_mode", "single_line")
        column_configs["考勤负责人"] = owner_config
    elif not isinstance(column_configs.get("考勤负责人"), dict):
        course_config = column_configs.get("课程")
        column_configs["考勤负责人"] = dict(course_config) if isinstance(course_config, dict) else {"display_mode": "single_line"}

    view_settings = dict(source.get("view_settings") if isinstance(source.get("view_settings"), dict) else {})
    view_settings.setdefault("show_row_numbers", True)
    view_settings.setdefault("row_marker_numbering", "global")
    view_settings.setdefault("row_marker_origin", "sheet")
    view_settings.setdefault("show_column_markers", True)
    view_settings.setdefault("column_marker_style", "letters")
    view_settings.setdefault("frozen_column_count", 0)
    pagination = dict(view_settings.get("pagination") if isinstance(view_settings.get("pagination"), dict) else {})
    pagination.setdefault("enabled", True)
    pagination.setdefault("page_size", 100)
    view_settings["pagination"] = pagination

    normalized = {
        **source,
        "schema_version": 1,
        "columns": columns,
        "rows": rows,
        "column_configs": column_configs,
        "view_settings": view_settings,
    }
    cell_meta = _remap_attendance_wjx_sheet_cell_meta_columns(
        source.get("cell_meta"),
        source_columns=source_columns,
        target_columns=columns,
    )
    if cell_meta is not None:
        normalized["cell_meta"] = _strip_attendance_wjx_sheet_cell_meta_links(cell_meta)
    column_widths = _remap_attendance_wjx_sheet_column_widths(
        source.get("column_widths"),
        source_columns=source_columns,
        target_columns=columns,
    )
    if column_widths is not None:
        normalized["column_widths"] = column_widths
    grid_rows = source.get("grid_rows")
    if isinstance(grid_rows, list):
        data_start_row = min(_normalize_attendance_wjx_sheet_data_start_row(normalized), len(grid_rows))
        try:
            field_row_index = int(source.get("field_row_index") or 0)
        except (TypeError, ValueError):
            field_row_index = 0
        prefix_rows = []
        for prefix_index, row in enumerate(grid_rows[:data_start_row]):
            if prefix_index == field_row_index:
                prefix_rows.append(list(columns))
                continue
            prefix_rows.append(_normalize_attendance_wjx_sheet_row(row, columns, source_columns=source_columns))
        normalized["grid_rows"] = [*prefix_rows, *rows]
        normalized["data_start_row"] = data_start_row
    _apply_attendance_wjx_sheet_inline_links_to_rows(
        rows,
        rows_source,
        source_columns=source_columns,
        target_columns=columns,
    )
    if isinstance(normalized.get("grid_rows"), list):
        data_start_row = _normalize_attendance_wjx_sheet_data_start_row(normalized)
        normalized["grid_rows"] = [*normalized["grid_rows"][:data_start_row], *rows]
    return _rebuild_attendance_wjx_sheet_entity_model(normalized)


def _get_attendance_wjx_sheet_column_index(columns: list[str], header: str) -> int:
    try:
        return columns.index(header)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=f"问卷数据表缺少字段：{header}") from exc


def _get_attendance_wjx_sheet_cell(row: list[str], columns: list[str], header: str) -> str:
    index = _get_attendance_wjx_sheet_column_index(columns, header)
    return _normalize_attendance_wjx_sheet_cell(row[index] if index < len(row) else "")


def _set_attendance_wjx_sheet_cell_link(
    document_json: dict[str, Any],
    *,
    row_index: int,
    column_index: int,
    url: str,
) -> bool:
    row_offset = _normalize_attendance_wjx_sheet_data_start_row(document_json)
    normalized_url = _normalize_attendance_wjx_sheet_cell(url)
    rows = document_json.get("rows")
    if not isinstance(rows, list) or row_index < 0 or row_index >= len(rows):
        return False
    row = rows[row_index]
    if not isinstance(row, list):
        return False
    while len(row) <= column_index:
        row.append("")

    current_cell = row[column_index]
    current_value = _extract_inline_cell_text(current_cell)
    current_url = _extract_inline_cell_link_url(current_cell)
    next_cell: Any = (
        {"value": current_value, "link": {"url": normalized_url}}
        if normalized_url
        else current_value
    )
    changed = next_cell != current_cell or current_url != normalized_url
    row[column_index] = next_cell

    grid_rows = document_json.get("grid_rows")
    document_row_index = row_index + row_offset
    if isinstance(grid_rows, list) and 0 <= document_row_index < len(grid_rows):
        grid_row = grid_rows[document_row_index]
        if isinstance(grid_row, list):
            while len(grid_row) <= column_index:
                grid_row.append("")
            if grid_row[column_index] != next_cell:
                grid_row[column_index] = next_cell
                changed = True

    cell_meta = dict(document_json.get("cell_meta") if isinstance(document_json.get("cell_meta"), dict) else {})
    for meta_row in (document_row_index, row_index):
        key = f"{meta_row}:{column_index}"
        entry = cell_meta.get(key)
        if isinstance(entry, dict) and "link" in entry:
            next_entry = dict(entry)
            next_entry.pop("link", None)
            if next_entry:
                cell_meta[key] = next_entry
            else:
                cell_meta.pop(key, None)
            changed = True
    document_json["cell_meta"] = cell_meta
    return changed


def _parse_attendance_wjx_sheet_cell_meta_key(key: Any) -> tuple[int, int] | None:
    if not isinstance(key, str):
        return None
    row_text, separator, column_text = key.partition(":")
    if separator != ":" or not row_text.isdigit() or not column_text.isdigit():
        return None
    return int(row_text), int(column_text)


def _shift_attendance_wjx_sheet_cell_meta_rows_for_insert(
    document_json: dict[str, Any],
    *,
    insert_index: int,
    amount: int,
) -> None:
    cell_meta = document_json.get("cell_meta")
    if not isinstance(cell_meta, dict) or amount <= 0:
        return

    row_offset = _normalize_attendance_wjx_sheet_data_start_row(document_json)
    insert_document_row = insert_index + row_offset
    shifted: dict[str, Any] = {}
    for key, value in cell_meta.items():
        position = _parse_attendance_wjx_sheet_cell_meta_key(key)
        if position is None:
            shifted[str(key)] = value
            continue

        row_index, column_index = position
        next_row_index = row_index + amount if row_index >= insert_document_row else row_index
        shifted[f"{next_row_index}:{column_index}"] = value
    document_json["cell_meta"] = shifted


def _sync_attendance_wjx_sheet_course_info_for_row(
    document_json: dict[str, Any],
    *,
    row_index: int,
    row: list[str],
    columns: list[str],
    course_link_map: dict[str, str] | None,
    course_owner_map: dict[str, str] | None = None,
) -> bool:
    course_column_index = _get_attendance_wjx_sheet_column_index(columns, "课程")
    course_name = _normalize_attendance_wjx_sheet_cell(row[course_column_index] if course_column_index < len(row) else "")
    changed = False
    if course_link_map is not None:
        changed = _set_attendance_wjx_sheet_cell_link(
            document_json,
            row_index=row_index,
            column_index=course_column_index,
            url=course_link_map.get(course_name, ""),
        ) or changed

    if course_owner_map is not None:
        course_owner = _normalize_attendance_wjx_course_owner_display(course_owner_map.get(course_name, ""))
        owner_column_index = _get_attendance_wjx_sheet_column_index(columns, "考勤负责人")
        current_owner = _normalize_attendance_wjx_sheet_cell(
            row[owner_column_index] if owner_column_index < len(row) else ""
        )
        next_owner = course_owner if course_owner else _normalize_attendance_wjx_course_owner_display(current_owner)
        if next_owner != current_owner:
            _set_attendance_wjx_sheet_cell(row, columns, "考勤负责人", next_owner)
            changed = True

    return changed


def _clear_attendance_wjx_sheet_column_links(
    document_json: dict[str, Any],
    *,
    column_index: int,
    row_count: int,
) -> bool:
    if row_count <= 0:
        return False

    row_offset = _normalize_attendance_wjx_sheet_data_start_row(document_json)
    rows = document_json.get("rows")
    grid_rows = document_json.get("grid_rows")
    changed = False
    if isinstance(rows, list):
        for row_index, row in enumerate(rows[:row_count]):
            if not isinstance(row, list) or column_index >= len(row):
                continue
            cell = row[column_index]
            if _extract_inline_cell_link_url(cell):
                row[column_index] = _extract_inline_cell_text(cell)
                changed = True
    if isinstance(grid_rows, list):
        for row_index in range(row_offset, min(row_offset + row_count, len(grid_rows))):
            row = grid_rows[row_index]
            if not isinstance(row, list) or column_index >= len(row):
                continue
            cell = row[column_index]
            if _extract_inline_cell_link_url(cell):
                row[column_index] = _extract_inline_cell_text(cell)
                changed = True

    cell_meta = document_json.get("cell_meta")
    if not isinstance(cell_meta, dict):
        return changed

    candidate_rows = set(range(row_count)) | set(range(row_offset, row_offset + row_count))
    next_meta = dict(cell_meta)
    for row_index in candidate_rows:
        key = f"{row_index}:{column_index}"
        entry = next_meta.get(key)
        if not isinstance(entry, dict) or "link" not in entry:
            continue
        next_entry = dict(entry)
        next_entry.pop("link", None)
        if next_entry:
            next_meta[key] = next_entry
        else:
            next_meta.pop(key, None)
        changed = True

    if changed:
        document_json["cell_meta"] = next_meta
    return changed


def _apply_attendance_wjx_sheet_course_links(
    document_json: dict[str, Any],
    course_link_map: dict[str, str] | None,
    course_owner_map: dict[str, str] | None = None,
) -> tuple[dict[str, Any], bool]:
    source_rows = document_json.get("rows") if isinstance(document_json, dict) else None
    source_row_count = len(source_rows) if isinstance(source_rows, list) else 0
    document = _normalize_attendance_wjx_sheet_document(document_json)
    changed = len(document["rows"]) != source_row_count
    if course_link_map is None and course_owner_map is None:
        return document, changed

    columns = list(document["columns"])
    if course_link_map is not None:
        course_column_index = _get_attendance_wjx_sheet_column_index(columns, "课程")
        changed = _clear_attendance_wjx_sheet_column_links(
            document,
            column_index=course_column_index,
            row_count=len(document["rows"]),
        ) or changed
    for row_index, row in enumerate(document["rows"]):
        changed = _sync_attendance_wjx_sheet_course_info_for_row(
            document,
            row_index=row_index,
            row=row,
            columns=columns,
            course_link_map=course_link_map,
            course_owner_map=course_owner_map,
        ) or changed
    return document, changed


def _set_attendance_wjx_sheet_cell(row: list[str], columns: list[str], header: str, value: Any) -> None:
    index = _get_attendance_wjx_sheet_column_index(columns, header)
    if len(row) < len(columns):
        row.extend([""] * (len(columns) - len(row)))
    row[index] = _normalize_attendance_wjx_sheet_cell(value)


def _parse_attendance_wjx_sheet_seq(value: Any) -> int | None:
    text = _normalize_attendance_wjx_sheet_cell(value)
    if not text:
        return None
    if re.fullmatch(r"\d+(?:\.0+)?", text):
        return int(float(text))
    return None


def _find_attendance_wjx_sheet_row_index(document_json: dict[str, Any], seq: int) -> int | None:
    document = _normalize_attendance_wjx_sheet_document(document_json)
    columns = list(document["columns"])
    rows = list(document["rows"])
    for index, row in enumerate(rows):
        current_seq = _parse_attendance_wjx_sheet_seq(
            _get_attendance_wjx_sheet_cell(row, columns, "序号")
        )
        if current_seq == seq:
            return index
    return None


def _get_attendance_wjx_sheet_insert_index(rows: list[list[str]], columns: list[str], seq: int) -> int:
    first_non_seq_index: int | None = None
    for index, row in enumerate(rows):
        current_seq = _parse_attendance_wjx_sheet_seq(
            _get_attendance_wjx_sheet_cell(row, columns, "序号")
        )
        if current_seq is None:
            if first_non_seq_index is None:
                first_non_seq_index = index
            continue
        if seq > current_seq:
            return index
    return first_non_seq_index if first_non_seq_index is not None else len(rows)


def _get_next_attendance_wjx_sheet_seq(document_json: dict[str, Any]) -> int:
    document = _normalize_attendance_wjx_sheet_document(document_json)
    columns = list(document["columns"])
    max_seq = LOCAL_FEEDBACK_SEQ_START - 1
    for row in document["rows"]:
        seq = _parse_attendance_wjx_sheet_seq(_get_attendance_wjx_sheet_cell(row, columns, "序号"))
        if seq is not None:
            max_seq = max(max_seq, seq)
    return max_seq + 1


def _entry_to_attendance_wjx_sheet_values(
    entry: AttendanceWjxDataEntry,
    *,
    process_status: str | None = None,
) -> dict[str, Any]:
    revision_result = dict(entry.revision_result_json or {})
    ai_precheck = revision_result.get("ai_precheck") if isinstance(revision_result.get("ai_precheck"), dict) else {}
    ai_text = ai_precheck.get("report") or ai_precheck.get("summary", "")
    return {
        "序号": entry.seq,
        "提交时间": entry.submitted_at_text,
        "来源": entry.source,
        "课程": entry.course_name,
        "学号": entry.student_id_text,
        "姓名": entry.student_name,
        "修正需求": entry.correction_request,
        "补充说明": entry.extra_note,
        "处理状态": process_status if process_status is not None else (entry.process_note or entry.process_status),
        ATTENDANCE_WJX_AI_COLUMN: ai_text,
    }


def _wjx_raw_row_to_attendance_wjx_sheet_values(row: dict[str, Any]) -> dict[str, Any] | None:
    seq = _parse_attendance_wjx_sheet_seq(row.get("序号"))
    if seq is None:
        return None
    return {
        "序号": seq,
        "提交时间": _normalize_wjx_data_text(row.get("提交答卷时间")),
        "来源": _normalize_wjx_data_text(row.get("来源")),
        "课程": _normalize_wjx_data_text(row.get("1、所属课程")),
        "学号": _normalize_wjx_data_text(row.get("2、学号")),
        "姓名": _normalize_wjx_data_text(row.get("3、姓名")),
        "修正需求": _normalize_wjx_data_text(row.get("4、修正需求")),
        "补充说明": _normalize_wjx_data_text(row.get("5、其他补充说明")),
        "处理状态": "",
        ATTENDANCE_WJX_AI_COLUMN: "",
    }


def _upsert_attendance_wjx_sheet_values(
    document_json: dict[str, Any],
    values: dict[str, Any],
    *,
    preserve_process_status: bool = True,
    course_link_map: dict[str, str] | None = None,
    course_owner_map: dict[str, str] | None = None,
) -> tuple[dict[str, Any], bool, bool]:
    seq = _parse_attendance_wjx_sheet_seq(values.get("序号"))
    if seq is None:
        return _normalize_attendance_wjx_sheet_document(document_json), False, False

    document = _normalize_attendance_wjx_sheet_document(document_json)
    columns = list(document["columns"])
    rows = list(document["rows"])
    row_index = _find_attendance_wjx_sheet_row_index(document, seq)
    inserted = row_index is None
    if inserted:
        row = [""] * len(columns)
        row_index = _get_attendance_wjx_sheet_insert_index(rows, columns, seq)
        rows.insert(row_index, row)
        _shift_attendance_wjx_sheet_cell_meta_rows_for_insert(
            document,
            insert_index=row_index,
            amount=1,
        )
    else:
        row = list(rows[row_index])

    original_row = list(row)
    existing_process_status = _get_attendance_wjx_sheet_cell(row, columns, "处理状态")
    for header in ATTENDANCE_WJX_DATA_COLUMNS:
        if header == "处理状态" and preserve_process_status and existing_process_status:
            continue
        if header in values:
            _set_attendance_wjx_sheet_cell(row, columns, header, values.get(header))

    rows[row_index] = row
    document["rows"] = rows
    # Insertion changes every following row position. Rebind the grid before
    # writing links: its old rows otherwise alias the preceding submissions.
    document = _normalize_attendance_wjx_sheet_document(document)
    row = document["rows"][row_index]
    course_info_changed = _sync_attendance_wjx_sheet_course_info_for_row(
        document,
        row_index=row_index,
        row=row,
        columns=columns,
        course_link_map=course_link_map,
        course_owner_map=course_owner_map,
    )
    changed = inserted or row != original_row or course_info_changed
    # The storage/UI also consumes entity cells and stable row IDs directly.
    return _normalize_attendance_wjx_sheet_document(document), inserted, changed


def _remove_attendance_wjx_sheet_row(
    document_json: dict[str, Any],
    *,
    seq: int,
) -> tuple[dict[str, Any], bool]:
    document = _normalize_attendance_wjx_sheet_document(document_json)
    row_index = _find_attendance_wjx_sheet_row_index(document, seq)
    if row_index is None:
        return document, False
    rows = list(document["rows"])
    rows.pop(row_index)
    document["rows"] = rows
    return _normalize_attendance_wjx_sheet_document(document), True


def _normalize_feedback_sheet_text(value: Any) -> str:
    return _normalize_wjx_data_text(value)


def _normalize_feedback_sheet_columns(document_json: dict[str, Any]) -> list[str]:
    columns = document_json.get("columns")
    if not isinstance(columns, list):
        return []
    return [str(column or "").strip() for column in columns]


def _extract_feedback_sheet_rows(document_json: dict[str, Any]) -> list[Any]:
    rows = document_json.get("rows")
    return list(rows) if isinstance(rows, list) else []


def _normalize_feedback_sheet_data_start_row(document_json: dict[str, Any]) -> int:
    grid_rows = document_json.get("grid_rows")
    if not isinstance(grid_rows, list) or not grid_rows:
        return 0
    try:
        return max(int(document_json.get("data_start_row") or 0), 0)
    except (TypeError, ValueError):
        return 0


def _find_feedback_course_column_index(columns: list[str], field_key: str) -> int | None:
    binding = FEEDBACK_COURSE_FIELD_BINDINGS.get(field_key)
    if binding is None:
        return None
    header, fallback_index = binding
    for index, column in enumerate(columns):
        if column == header:
            return index
    if 0 <= fallback_index < len(columns):
        return fallback_index
    return None


def _extract_feedback_sheet_cell(row: Any, column_index: int, columns: list[str]) -> Any:
    if isinstance(row, list):
        return row[column_index] if column_index < len(row) else ""
    if isinstance(row, dict):
        column_key = columns[column_index] if column_index < len(columns) else ""
        return row.get(column_key, "")
    return ""


def _extract_feedback_sheet_cell_link_url(document_json: dict[str, Any], row_index: int, column_index: int) -> str:
    meta_row_index = row_index + _normalize_feedback_sheet_data_start_row(document_json)
    rows = _extract_feedback_sheet_rows(document_json)
    columns = _normalize_feedback_sheet_columns(document_json)
    if 0 <= row_index < len(rows):
        url = _extract_inline_cell_link_url(_extract_feedback_sheet_cell(rows[row_index], column_index, columns))
        if url:
            return url
    grid_rows = document_json.get("grid_rows")
    if isinstance(grid_rows, list) and 0 <= meta_row_index < len(grid_rows):
        url = _extract_inline_cell_link_url(_extract_feedback_sheet_cell(grid_rows[meta_row_index], column_index, columns))
        if url:
            return url
    return ""


def _extract_feedback_course_link_map_from_sheet(document_json: dict[str, Any]) -> dict[str, str]:
    columns = _normalize_feedback_sheet_columns(document_json)
    rows = _extract_feedback_sheet_rows(document_json)
    online_sheet_index = _find_feedback_course_column_index(columns, "online_sheet")
    course_name_index = _find_feedback_course_column_index(columns, "course_name")
    if online_sheet_index is None and course_name_index is None:
        return {}

    result: dict[str, str] = {}
    for row_index, row in enumerate(rows):
        attendance_sheet_url = ""
        if online_sheet_index is not None:
            attendance_sheet_url = _extract_feedback_sheet_cell_link_url(document_json, row_index, online_sheet_index)
        if not attendance_sheet_url and course_name_index is not None:
            attendance_sheet_url = _extract_feedback_sheet_cell_link_url(document_json, row_index, course_name_index)
        if not attendance_sheet_url:
            continue

        candidates: list[str] = []
        if online_sheet_index is not None:
            candidates.append(_normalize_feedback_sheet_text(
                _extract_feedback_sheet_cell(row, online_sheet_index, columns)
            ))
        if course_name_index is not None:
            candidates.append(_normalize_feedback_sheet_text(
                _extract_feedback_sheet_cell(row, course_name_index, columns)
            ))

        for name in candidates:
            if name and name not in result:
                result[name] = attendance_sheet_url
    return result


def _extract_feedback_course_owner_map_from_sheet(document_json: dict[str, Any]) -> dict[str, str]:
    columns = _normalize_feedback_sheet_columns(document_json)
    rows = _extract_feedback_sheet_rows(document_json)
    online_sheet_index = _find_feedback_course_column_index(columns, "online_sheet")
    course_name_index = _find_feedback_course_column_index(columns, "course_name")
    owner_index = _find_feedback_course_column_index(columns, "course_owner")
    if owner_index is None or (online_sheet_index is None and course_name_index is None):
        return {}

    result: dict[str, str] = {}
    for row in rows:
        course_owner = _normalize_attendance_wjx_course_owner_display(
            _extract_feedback_sheet_cell(row, owner_index, columns)
        )
        if not course_owner:
            continue

        candidates: list[str] = []
        if online_sheet_index is not None:
            candidates.append(_normalize_feedback_sheet_text(
                _extract_feedback_sheet_cell(row, online_sheet_index, columns)
            ))
        if course_name_index is not None:
            candidates.append(_normalize_feedback_sheet_text(
                _extract_feedback_sheet_cell(row, course_name_index, columns)
            ))

        for name in candidates:
            if name and name not in result:
                result[name] = course_owner
    return result


def _normalize_scalar_wjx_data_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:g}"
    return str(value).strip()


def _normalize_wjx_data_text(value: Any) -> str:
    return _extract_inline_cell_text(value)
