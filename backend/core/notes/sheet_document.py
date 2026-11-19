"""Shared sheet-document operations: rows, columns, identity, links and formula remapping.

No HTTP router or database state lives here. Attendance and sheet adapters use
the same implementation so structural edits preserve entity ids and references."""

from __future__ import annotations

import re
import uuid
from backend.core.notes import sheet_inline_links as note_sheet_inline_links
from datetime import (
    date,
    datetime,
)
from typing import Any


# Spreadsheet syntax belongs to the document model, independently of attendance.
EXCEL_DATE_UNIX_EPOCH_SERIAL = 25569
FORMULA_CELL_REFERENCE_RE = re.compile(r"(^|[^A-Za-z0-9_.$])(\$?)([A-Za-z]{1,3})(\$?)(\d+)(?![A-Za-z0-9_(!])")
DEFAULT_NOTE_SHEET_COLUMNS = ["列1", "列2", "列3"]
DEFAULT_NOTE_SHEET_PAGE_SIZE = 50

def _create_default_sheet_document() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "columns": list(DEFAULT_NOTE_SHEET_COLUMNS),
        "column_ids": [_new_sheet_column_id() for _ in DEFAULT_NOTE_SHEET_COLUMNS],
        "rows": [],
        "row_ids": [],
        "grid_rows": [list(DEFAULT_NOTE_SHEET_COLUMNS)],
        "data_start_row": 1,
        "field_row_index": 0,
        "merged_cells": [],
        "formula_reference_origin": "sheet_v2",
        "view_settings": {
            "show_row_numbers": True,
            "row_marker_numbering": "global",
            "row_marker_origin": "sheet",
            "show_column_markers": True,
            "column_marker_style": "letters",
            "frozen_column_count": 0,
            "pagination": {
                "enabled": False,
                "page_size": DEFAULT_NOTE_SHEET_PAGE_SIZE,
            },
        },
    }

def _normalize_document_json(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return _create_default_sheet_document()
    return _canonicalize_sheet_document_links(dict(value), migrate_legacy_links=True)

def _canonicalize_sheet_document_links(
    document_json: dict[str, Any],
    *,
    migrate_legacy_links: bool,
) -> dict[str, Any]:
    normalized, _stats = note_sheet_inline_links.canonicalize_sheet_document_inline_links(
        document_json,
        migrate_legacy_links=migrate_legacy_links,
        strip_legacy_links=True,
    )
    return normalized

def normalize_document_data_start_row(document_json: dict[str, Any]) -> int:
    raw_value = document_json.get("data_start_row")
    try:
        numeric = int(raw_value)
    except (TypeError, ValueError):
        return 0
    return max(numeric, 0)

def _uses_sheet_formula_reference_origin(document_json: dict[str, Any]) -> bool:
    return document_json.get("formula_reference_origin") == "sheet_v2"

def _get_formula_reference_row_offset(document_json: dict[str, Any]) -> int:
    return normalize_document_data_start_row(document_json) if _uses_sheet_formula_reference_origin(document_json) else 0

def _extract_document_grid_rows(document_json: dict[str, Any]) -> list[Any]:
    grid_rows = document_json.get("grid_rows")
    return list(grid_rows) if isinstance(grid_rows, list) else []

def replace_document_data_rows(document_json: dict[str, Any], rows: list[Any]) -> dict[str, Any]:
    """Return a document with new data rows, retaining its leading grid headers."""
    next_document = dict(document_json)
    next_document["rows"] = rows
    grid_rows = _extract_document_grid_rows(next_document)
    if grid_rows:
        data_start_row = min(normalize_document_data_start_row(next_document), len(grid_rows))
        next_document["grid_rows"] = [*grid_rows[:data_start_row], *rows]
    return next_document

def normalize_document_columns(document_json: dict[str, Any]) -> list[str]:
    """Return stripped column labels, using the standard columns for invalid input."""
    columns = document_json.get("columns")
    if not isinstance(columns, list):
        return list(DEFAULT_NOTE_SHEET_COLUMNS)
    normalized = [str(column or "").strip() for column in columns]
    return normalized or list(DEFAULT_NOTE_SHEET_COLUMNS)

def extract_document_rows(document_json: dict[str, Any]) -> list[Any]:
    """Return a shallow row-list copy; cell values keep their existing representation."""
    rows = document_json.get("rows")
    return list(rows) if isinstance(rows, list) else []

def _new_sheet_column_id() -> str:
    return f"col_{uuid.uuid4().hex[:12]}"

def _extract_document_entity_rows(document_json: dict[str, Any]) -> list[Any]:
    entity_rows = document_json.get("entity_rows")
    return list(entity_rows) if isinstance(entity_rows, list) else []

def _extract_document_entity_columns(document_json: dict[str, Any]) -> list[Any]:
    entity_columns = document_json.get("entity_columns")
    return list(entity_columns) if isinstance(entity_columns, list) else []

def _extract_document_entity_cells(document_json: dict[str, Any]) -> dict[str, Any]:
    entity_cells = document_json.get("entity_cells")
    return dict(entity_cells) if isinstance(entity_cells, dict) else {}

def _get_document_entity_row_id(row: Any) -> str:
    if not isinstance(row, dict):
        return ""
    return str(row.get("id") or "").strip()

def _get_document_entity_column_id(column: Any) -> str:
    if not isinstance(column, dict):
        return ""
    return str(column.get("id") or "").strip()

def is_formula_expression(value: Any) -> bool:
    value = _extract_cell_value(value)
    return isinstance(value, str) and value.startswith("=")

def _serial_to_date_parts(value: float) -> tuple[int, int, int] | None:
    try:
        parsed = date.fromordinal(date(1970, 1, 1).toordinal() + round(value - EXCEL_DATE_UNIX_EPOCH_SERIAL))
    except (OverflowError, ValueError):
        return None
    return parsed.year, parsed.month, parsed.day

def _excel_column_index(label: str) -> int | None:
    index = 0
    for char in label.upper():
        char_code = ord(char)
        if char_code < 65 or char_code > 90:
            return None
        index = index * 26 + char_code - 64
    return index - 1

def excel_column_label(index: int) -> str:
    current = index
    label = ""
    while True:
        label = chr(65 + (current % 26)) + label
        current = current // 26 - 1
        if current < 0:
            return label

def _apply_formula_reference_column_case(label: str, source_label: str) -> str:
    return label.lower() if source_label == source_label.lower() else label

def _remap_formula_cell_references(
    formula: str,
    *,
    row_index_map: dict[int, int | None] | None = None,
    column_index_map: dict[int, int | None] | None = None,
    row_index_offset: int = 0,
) -> str:
    if not is_formula_expression(formula):
        return formula

    def replace(match: re.Match[str]) -> str:
        prefix = match.group(1)
        column_absolute_marker = match.group(2)
        column_label = match.group(3)
        row_absolute_marker = match.group(4)
        row_label = match.group(5)
        source_column_index = _excel_column_index(column_label)
        source_row_number = int(row_label)
        if source_column_index is None or source_row_number < 1:
            return f"{prefix}#REF!"

        source_row_index = source_row_number - 1
        next_column_index = (
            column_index_map.get(source_column_index, source_column_index)
            if column_index_map is not None
            else source_column_index
        )
        if row_index_map is None:
            next_row_index = source_row_index
        elif source_row_index < row_index_offset:
            next_row_index = source_row_index
        else:
            source_data_row_index = source_row_index - row_index_offset
            next_data_row_index = row_index_map.get(source_data_row_index, source_data_row_index)
            next_row_index = None if next_data_row_index is None else next_data_row_index + row_index_offset
        if next_column_index is None or next_row_index is None or next_column_index < 0 or next_row_index < 0:
            return f"{prefix}#REF!"

        next_column_label = _apply_formula_reference_column_case(
            excel_column_label(next_column_index),
            column_label,
        )
        return f"{prefix}{column_absolute_marker}{next_column_label}{row_absolute_marker}{next_row_index + 1}"

    return FORMULA_CELL_REFERENCE_RE.sub(replace, formula)

def _remap_formula_value_references(
    value: Any,
    *,
    row_index_map: dict[int, int | None] | None = None,
    column_index_map: dict[int, int | None] | None = None,
    row_index_offset: int = 0,
) -> Any:
    if not is_formula_expression(value):
        return value
    return _remap_formula_cell_references(
        value,
        row_index_map=row_index_map,
        column_index_map=column_index_map,
        row_index_offset=row_index_offset,
    )

def _remap_row_formula_cell_references(
    row: Any,
    *,
    columns: list[Any],
    row_index_map: dict[int, int | None] | None = None,
    column_index_map: dict[int, int | None] | None = None,
    row_index_offset: int = 0,
) -> Any:
    if isinstance(row, list):
        return [
            _remap_formula_value_references(
                value,
                row_index_map=row_index_map,
                column_index_map=column_index_map,
                row_index_offset=row_index_offset,
            )
            for value in row
        ]

    if isinstance(row, dict):
        next_row = dict(row)
        for column in columns:
            column_key = str(column)
            if column_key not in next_row:
                continue
            next_row[column_key] = _remap_formula_value_references(
                next_row[column_key],
                row_index_map=row_index_map,
                column_index_map=column_index_map,
                row_index_offset=row_index_offset,
            )
        return next_row

    return row

def _normalize_sheet_row(row: Any, column_count: int) -> list[Any]:
    if isinstance(row, list):
        return [*(row[:column_count]), *([""] * max(column_count - len(row), 0))]
    if isinstance(row, dict):
        return [row.get(str(index), "") for index in range(column_count)]
    return [""] * column_count

def _extract_cell_value(value: Any) -> Any:
    return note_sheet_inline_links.extract_inline_cell_value(value)

def _normalize_sheet_text(value: Any) -> str:
    value = _extract_cell_value(value)
    return "" if value is None else str(value).strip()

def _strip_legacy_text_prefix(value: Any) -> str:
    return _normalize_sheet_text(value).lstrip("`'")

def _get_column_index(columns: list[str], header: str) -> int:
    try:
        return columns.index(header)
    except ValueError:
        return -1

def _remap_document_entity_data_rows(
    document_json: dict[str, Any],
    source_document_json: dict[str, Any],
    *,
    row_index_map: dict[int, int],
    data_row_count: int,
) -> dict[str, Any]:
    source_entity_rows = _extract_document_entity_rows(source_document_json)
    if not source_entity_rows:
        return document_json

    data_start_row = normalize_document_data_start_row(source_document_json)
    source_data_entity_rows = source_entity_rows[data_start_row:data_start_row + data_row_count]
    if not source_data_entity_rows:
        return document_json

    next_data_entity_rows: list[Any | None] = [None] * data_row_count
    for source_index, target_index in row_index_map.items():
        if (
            0 <= source_index < len(source_data_entity_rows)
            and 0 <= target_index < data_row_count
        ):
            next_data_entity_rows[target_index] = source_data_entity_rows[source_index]

    if any(row is None for row in next_data_entity_rows):
        return document_json

    next_document = dict(document_json)
    next_document["entity_rows"] = [
        *source_entity_rows[:data_start_row],
        *(row for row in next_data_entity_rows if row is not None),
        *source_entity_rows[data_start_row + data_row_count:],
    ]
    if "entity_cells" in source_document_json:
        next_document["entity_cells"] = source_document_json["entity_cells"]
    if "entity_columns" in source_document_json:
        next_document["entity_columns"] = source_document_json["entity_columns"]
    return next_document

def _set_entity_cell_style(
    document_json: dict[str, Any],
    *,
    document_row: int,
    column_index: int,
    style: dict[str, Any],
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
    previous_cell = row_cells.get(column_id)
    next_cell = dict(previous_cell) if isinstance(previous_cell, dict) else {}
    previous_style = next_cell.get("style")
    next_cell["style"] = dict(style)
    row_cells[column_id] = next_cell
    entity_cells[row_id] = row_cells
    document_json["entity_cells"] = entity_cells
    return previous_style != next_cell["style"]

def _shift_cell_meta_columns_for_insert(cell_meta: Any, insert_index: int, amount: int) -> dict[str, Any]:
    if not isinstance(cell_meta, dict) or amount <= 0:
        return dict(cell_meta) if isinstance(cell_meta, dict) else {}

    shifted: dict[str, Any] = {}
    for key, meta in cell_meta.items():
        parsed = _parse_cell_meta_key(key)
        if parsed is None:
            shifted[str(key)] = meta
            continue
        row_index, column_index = parsed
        next_column_index = column_index + amount if column_index >= insert_index else column_index
        shifted[f"{row_index}:{next_column_index}"] = meta
    return shifted

def _insert_columns_into_header_groups(header_groups: Any, insert_index: int, amount: int) -> list[Any]:
    if not isinstance(header_groups, list) or amount <= 0:
        return list(header_groups) if isinstance(header_groups, list) else []

    next_groups: list[Any] = []
    for row in header_groups:
        if not isinstance(row, list):
            next_groups.append(row)
            continue

        next_row: list[Any] = []
        current_index = 0
        expanded = False
        for cell in row:
            if isinstance(cell, dict):
                next_cell = dict(cell)
                colspan = int(next_cell.get("colspan") or 1)
            else:
                next_cell = cell
                colspan = 1

            colspan = max(colspan, 1)
            if not expanded and current_index <= insert_index < current_index + colspan:
                if isinstance(next_cell, dict):
                    next_cell["colspan"] = colspan + amount
                else:
                    next_cell = {"label": str(next_cell), "colspan": colspan + amount}
                expanded = True

            next_row.append(next_cell)
            current_index += colspan

        if not expanded and insert_index >= current_index:
            next_row.append({"label": "", "colspan": amount})
        next_groups.append(next_row)
    return next_groups

def _shift_merged_cell_columns_for_insert(merged_cells: Any, insert_index: int, amount: int) -> list[Any]:
    if not isinstance(merged_cells, list) or amount <= 0:
        return list(merged_cells) if isinstance(merged_cells, list) else []

    shifted: list[Any] = []
    for cell in merged_cells:
        if not isinstance(cell, dict):
            continue
        row = int(cell.get("row") or 0)
        col = int(cell.get("col") or 0)
        rowspan = max(int(cell.get("rowspan") or 1), 1)
        colspan = max(int(cell.get("colspan") or 1), 1)
        if col < insert_index < col + colspan:
            colspan += amount
        elif col >= insert_index:
            col += amount
        if rowspan > 1 or colspan > 1:
            shifted.append({"row": row, "col": col, "rowspan": rowspan, "colspan": colspan})
    return shifted

def _insert_cell_into_grid_row(row: Any, column_count: int, insert_index: int) -> list[Any]:
    normalized_row = _normalize_sheet_row(row, column_count)
    return [
        *normalized_row[:insert_index],
        "",
        *normalized_row[insert_index:],
    ]

def _delete_cell_from_grid_row(row: Any, column_count: int, delete_index: int) -> list[Any]:
    normalized_row = _normalize_sheet_row(row, column_count)
    return [
        *normalized_row[:delete_index],
        *normalized_row[delete_index + 1:],
    ]

def insert_document_column(
    document_json: dict[str, Any],
    *,
    insert_index: int,
    header: str,
    width: int = 96,
) -> dict[str, Any]:
    """Insert a column and shift formulas, grid cells, styles and header spans."""
    normalized = _normalize_document_json(document_json)
    columns = normalize_document_columns(normalized)
    bounded_insert_index = min(max(insert_index, 0), len(columns))
    column_index_map = {
        index: index + 1 if index >= bounded_insert_index else index
        for index in range(len(columns))
    }

    remapped_rows = [
        _remap_row_formula_cell_references(row, columns=columns, column_index_map=column_index_map)
        for row in extract_document_rows(normalized)
    ]
    next_rows: list[Any] = []
    for row in remapped_rows:
        if isinstance(row, list):
            normalized_row = _normalize_sheet_row(row, len(columns))
            next_rows.append([
                *normalized_row[:bounded_insert_index],
                "",
                *normalized_row[bounded_insert_index:],
            ])
        elif isinstance(row, dict):
            next_row = dict(row)
            next_row.setdefault(header, "")
            next_rows.append(next_row)
        else:
            next_rows.append([""] * bounded_insert_index + [""] + [""] * (len(columns) - bounded_insert_index))

    source_widths = normalized.get("column_widths")
    if isinstance(source_widths, list):
        next_widths = [*source_widths[:bounded_insert_index], width, *source_widths[bounded_insert_index:]]
    else:
        next_widths = [width] * (len(columns) + 1)

    next_document = {
        **normalized,
        "columns": [*columns[:bounded_insert_index], header, *columns[bounded_insert_index:]],
        "rows": next_rows,
        "column_widths": next_widths,
    }
    grid_rows = _extract_document_grid_rows(normalized)
    if grid_rows:
        next_grid_rows = [
            _insert_cell_into_grid_row(row, len(columns), bounded_insert_index)
            for row in grid_rows
        ]
        field_row_index = int(normalized.get("field_row_index") or 0)
        if 0 <= field_row_index < len(next_grid_rows):
            next_grid_rows[field_row_index][bounded_insert_index] = header
        next_document["grid_rows"] = next_grid_rows
    if "cell_meta" in normalized:
        next_document["cell_meta"] = _shift_cell_meta_columns_for_insert(
            normalized.get("cell_meta"),
            bounded_insert_index,
            1,
        )
    if "merged_cells" in normalized:
        next_document["merged_cells"] = _shift_merged_cell_columns_for_insert(
            normalized.get("merged_cells"),
            bounded_insert_index,
            1,
        )
    if "header_groups" in normalized:
        next_document["header_groups"] = _insert_columns_into_header_groups(
            normalized.get("header_groups"),
            bounded_insert_index,
            1,
        )
    return next_document

def _shift_cell_meta_columns_for_delete(cell_meta: Any, delete_index: int) -> dict[str, Any]:
    if not isinstance(cell_meta, dict):
        return {}

    shifted: dict[str, Any] = {}
    for key, meta in cell_meta.items():
        parsed = _parse_cell_meta_key(key)
        if parsed is None:
            shifted[str(key)] = meta
            continue
        row_index, column_index = parsed
        if column_index == delete_index:
            continue
        next_column_index = column_index - 1 if column_index > delete_index else column_index
        shifted[f"{row_index}:{next_column_index}"] = meta
    return shifted

def _shift_merged_cell_columns_for_delete(merged_cells: Any, delete_index: int) -> list[Any]:
    if not isinstance(merged_cells, list):
        return []

    shifted: list[Any] = []
    for cell in merged_cells:
        if not isinstance(cell, dict):
            continue
        row = int(cell.get("row") or 0)
        col = int(cell.get("col") or 0)
        rowspan = max(int(cell.get("rowspan") or 1), 1)
        colspan = max(int(cell.get("colspan") or 1), 1)
        if col <= delete_index < col + colspan:
            colspan -= 1
        elif col > delete_index:
            col -= 1
        if rowspan > 1 or colspan > 1:
            shifted.append({"row": row, "col": col, "rowspan": rowspan, "colspan": colspan})
    return shifted

def _delete_columns_from_header_groups(header_groups: Any, delete_index: int) -> list[Any]:
    if not isinstance(header_groups, list):
        return []

    next_groups: list[Any] = []
    for row in header_groups:
        if not isinstance(row, list):
            next_groups.append(row)
            continue

        next_row: list[Any] = []
        current_index = 0
        for cell in row:
            if isinstance(cell, dict):
                next_cell = dict(cell)
                colspan = int(next_cell.get("colspan") or 1)
            else:
                next_cell = cell
                colspan = 1
            colspan = max(colspan, 1)
            cell_end = current_index + colspan
            if current_index <= delete_index < cell_end:
                if colspan > 1:
                    if isinstance(next_cell, dict):
                        next_cell["colspan"] = colspan - 1
                    else:
                        next_cell = {"label": str(next_cell), "colspan": colspan - 1}
                    next_row.append(next_cell)
            else:
                next_row.append(next_cell)
            current_index = cell_end
        next_groups.append(next_row)
    return next_groups

def delete_document_column(
    document_json: dict[str, Any],
    *,
    delete_index: int,
) -> dict[str, Any]:
    """Remove a column, shifting references and replacing deleted targets with #REF!."""
    normalized = _normalize_document_json(document_json)
    columns = normalize_document_columns(normalized)
    if delete_index < 0 or delete_index >= len(columns):
        return normalized
    deleted_header = columns[delete_index]
    column_index_map = {
        index: (None if index == delete_index else index - 1 if index > delete_index else index)
        for index in range(len(columns))
    }

    remapped_rows = [
        _remap_row_formula_cell_references(row, columns=columns, column_index_map=column_index_map)
        for row in extract_document_rows(normalized)
    ]
    next_rows: list[Any] = []
    for row in remapped_rows:
        if isinstance(row, list):
            normalized_row = _normalize_sheet_row(row, len(columns))
            next_rows.append([*normalized_row[:delete_index], *normalized_row[delete_index + 1:]])
        elif isinstance(row, dict):
            next_row = dict(row)
            next_row.pop(str(deleted_header), None)
            next_rows.append(next_row)
        else:
            next_rows.append([""] * (len(columns) - 1))

    source_widths = normalized.get("column_widths")
    if isinstance(source_widths, list):
        next_widths = [*source_widths[:delete_index], *source_widths[delete_index + 1:]]
    else:
        next_widths = [96] * (len(columns) - 1)

    next_document = {
        **normalized,
        "columns": [*columns[:delete_index], *columns[delete_index + 1:]],
        "rows": next_rows,
        "column_widths": next_widths,
    }
    grid_rows = _extract_document_grid_rows(normalized)
    if grid_rows:
        next_grid_rows: list[Any] = []
        for row in grid_rows:
            remapped_row = _remap_row_formula_cell_references(row, columns=columns, column_index_map=column_index_map)
            next_grid_rows.append(_delete_cell_from_grid_row(remapped_row, len(columns), delete_index))
        next_document["grid_rows"] = next_grid_rows
    if "cell_meta" in normalized:
        next_document["cell_meta"] = _shift_cell_meta_columns_for_delete(
            normalized.get("cell_meta"),
            delete_index,
        )
    if "merged_cells" in normalized:
        next_document["merged_cells"] = _shift_merged_cell_columns_for_delete(
            normalized.get("merged_cells"),
            delete_index,
        )
    if "header_groups" in normalized:
        next_document["header_groups"] = _delete_columns_from_header_groups(
            normalized.get("header_groups"),
            delete_index,
        )
    if isinstance(normalized.get("column_configs"), dict):
        configs = dict(normalized.get("column_configs") or {})
        configs.pop(str(deleted_header), None)
        next_document["column_configs"] = configs
    elif isinstance(normalized.get("column_configs"), list):
        configs = list(normalized.get("column_configs") or [])
        next_document["column_configs"] = [*configs[:delete_index], *configs[delete_index + 1:]]
    entity_columns = normalized.get("entity_columns")
    entity_cells = normalized.get("entity_cells")
    if isinstance(entity_columns, list):
        deleted_column = entity_columns[delete_index] if delete_index < len(entity_columns) else None
        deleted_column_id = _get_document_entity_column_id(deleted_column)
        next_document["entity_columns"] = [*entity_columns[:delete_index], *entity_columns[delete_index + 1:]]
        if isinstance(entity_cells, dict) and deleted_column_id:
            next_entity_cells: dict[str, Any] = {}
            for row_id, row_cells in entity_cells.items():
                if not isinstance(row_cells, dict):
                    next_entity_cells[row_id] = row_cells
                    continue
                next_row_cells = dict(row_cells)
                next_row_cells.pop(deleted_column_id, None)
                if next_row_cells:
                    next_entity_cells[row_id] = next_row_cells
            next_document["entity_cells"] = next_entity_cells
    return next_document

def _set_row_cell_value(row: Any, columns: list[Any], column_index: int, value: Any) -> Any:
    if isinstance(row, list):
        next_row = [*row, *([""] * max(column_index + 1 - len(row), 0))]
        current = next_row[column_index]
        if isinstance(current, dict) and "link" in current and not isinstance(value, dict):
            next_cell = dict(current)
            next_cell["value"] = value
            next_row[column_index] = next_cell
        else:
            next_row[column_index] = value
        return next_row
    if isinstance(row, dict):
        next_row = dict(row)
        column_key = str(columns[column_index]) if column_index < len(columns) else str(column_index)
        current = next_row.get(column_key)
        if isinstance(current, dict) and "link" in current and not isinstance(value, dict):
            next_cell = dict(current)
            next_cell["value"] = value
            next_row[column_key] = next_cell
        else:
            next_row[column_key] = value
        return next_row
    next_row = [""] * max(len(columns), column_index + 1)
    next_row[column_index] = value
    return next_row

def _parse_cell_meta_key(key: Any) -> tuple[int, int] | None:
    if not isinstance(key, str):
        return None
    row_text, separator, column_text = key.partition(":")
    if separator != ":" or not row_text.isdigit() or not column_text.isdigit():
        return None
    return int(row_text), int(column_text)

def _remap_cell_meta_rows(cell_meta: Any, row_index_map: dict[int, int], *, row_offset: int = 0) -> dict[str, Any]:
    if not isinstance(cell_meta, dict):
        return {}

    remapped: dict[str, Any] = {}
    for key, value in cell_meta.items():
        position = _parse_cell_meta_key(key)
        if position is None:
            remapped[str(key)] = value
            continue

        row_index, column_index = position
        lookup_row_index = row_index - row_offset
        next_row_index = row_index_map.get(lookup_row_index)
        if next_row_index is None:
            remapped[str(key)] = value
        else:
            remapped[f"{next_row_index + row_offset}:{column_index}"] = value
    return remapped

def _coerce_formula_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return float(int(value))
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, datetime):
        return float(value.toordinal())
    if isinstance(value, date):
        return float(value.toordinal())
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        return float(text)
    except ValueError:
        return None


_extract_document_rows = extract_document_rows
_normalize_document_columns = normalize_document_columns
_normalize_document_data_start_row = normalize_document_data_start_row

NOTE_SHEET_EXCEL_IMPORT_EXTRA_COLUMN_WIDTH = 132


NOTE_SHEET_EXCEL_IMPORT_EXTRA_COLUMN_HEADER_BACKGROUND = "#E5E7EB"


NOTE_SHEET_EXCEL_IMPORT_EXTRA_COLUMN_HEADER_TEXT = "#4B5563"


NATURAL_SORT_SPLIT_RE = re.compile(r"(\d+)")


def _with_inline_cell_link(value: Any, url: str) -> Any:
    if not url:
        return value
    return note_sheet_inline_links.with_inline_cell_link(value, {"url": url})


def _new_sheet_row_id() -> str:
    return f"row_{uuid.uuid4().hex[:12]}"


def _shift_merged_cell_rows_for_delete(merged_cells: Any, delete_index: int, *, row_offset: int = 0) -> list[Any]:
    if not isinstance(merged_cells, list):
        return []
    effective_delete_index = delete_index + row_offset
    shifted: list[Any] = []
    for cell in merged_cells:
        if not isinstance(cell, dict):
            continue
        row = int(cell.get("row") or 0)
        col = int(cell.get("col") or 0)
        rowspan = max(int(cell.get("rowspan") or 1), 1)
        colspan = max(int(cell.get("colspan") or 1), 1)
        if row <= effective_delete_index < row + rowspan:
            rowspan -= 1
        elif row > effective_delete_index:
            row -= 1
        if rowspan > 1 or colspan > 1:
            shifted.append({"row": row, "col": col, "rowspan": rowspan, "colspan": colspan})
    return shifted


def _shift_cell_meta_rows_for_delete(cell_meta: Any, delete_index: int, *, row_offset: int = 0) -> dict[str, Any]:
    if not isinstance(cell_meta, dict):
        return {}
    shifted: dict[str, Any] = {}
    effective_delete_index = delete_index + row_offset
    for key, meta in cell_meta.items():
        parsed = _parse_cell_meta_key(key)
        if parsed is None:
            shifted[str(key)] = meta
            continue
        row_index, column_index = parsed
        if row_index == effective_delete_index:
            continue
        next_row_index = row_index - 1 if row_index > effective_delete_index else row_index
        shifted[f"{next_row_index}:{column_index}"] = meta
    return shifted


def _delete_document_entity_data_rows(
    document_json: dict[str, Any],
    deleted_data_indexes: set[int],
) -> dict[str, Any]:
    if not deleted_data_indexes:
        return document_json

    current_entity_rows = _extract_document_entity_rows(document_json)
    current_entity_cells = _extract_document_entity_cells(document_json)
    if not current_entity_rows and not current_entity_cells:
        return document_json

    data_start_row = _normalize_document_data_start_row(document_json)
    next_entity_rows: list[Any] = []
    removed_row_ids: set[str] = set()
    for row_index, row in enumerate(current_entity_rows):
        data_index = row_index - data_start_row
        if data_index >= 0 and data_index in deleted_data_indexes:
            row_id = _get_document_entity_row_id(row)
            if row_id:
                removed_row_ids.add(row_id)
            continue
        next_entity_rows.append(row)

    next_document = dict(document_json)
    if current_entity_rows:
        next_document["entity_rows"] = next_entity_rows
    if current_entity_cells:
        next_entity_cells = dict(current_entity_cells)
        for row_id in removed_row_ids:
            next_entity_cells.pop(row_id, None)
        next_document["entity_cells"] = next_entity_cells
    return next_document


def _get_excel_import_field_row_index(document_json: dict[str, Any], data_start_row: int) -> int:
    try:
        index = int(document_json.get("field_row_index") or 0)
    except (TypeError, ValueError):
        index = 0
    if 0 <= index < data_start_row:
        return index
    return max(data_start_row - 1, 0)


def _append_document_extra_columns_for_excel_import(
    document_json: dict[str, Any],
    extra_columns: list[str],
) -> tuple[dict[str, Any], list[str]]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    appended_columns: list[str] = []
    used_keys = {_normalize_import_record_key(column) for column in columns}
    for header in extra_columns:
        _append_excel_import_extra_column_header(appended_columns, used_keys, header)

    if not appended_columns:
        return normalized, []

    extra_count = len(appended_columns)
    next_columns = [*columns, *appended_columns]
    next_document = {
        **normalized,
        "columns": next_columns,
    }

    next_document["rows"] = [
        [*_normalize_sheet_row(row, len(columns)), *([""] * extra_count)]
        for row in _extract_document_rows(normalized)
    ]

    source_widths = normalized.get("column_widths")
    if isinstance(source_widths, list):
        next_document["column_widths"] = [
            *source_widths[:len(columns)],
            *([NOTE_SHEET_EXCEL_IMPORT_EXTRA_COLUMN_WIDTH] * extra_count),
        ]
    else:
        next_document["column_widths"] = [NOTE_SHEET_EXCEL_IMPORT_EXTRA_COLUMN_WIDTH] * len(next_columns)

    grid_rows = _extract_document_grid_rows(normalized)
    if grid_rows:
        data_start_row = min(_normalize_document_data_start_row(normalized), len(grid_rows))
        field_row_index = _get_excel_import_field_row_index(normalized, data_start_row)
        next_grid_rows: list[list[Any]] = []
        for row_index, row in enumerate(grid_rows):
            suffix = appended_columns if row_index == field_row_index else [""] * extra_count
            next_grid_rows.append([*_normalize_sheet_row(row, len(columns)), *suffix])
        next_document["grid_rows"] = next_grid_rows

    source_configs = normalized.get("column_configs")
    next_configs = dict(source_configs) if isinstance(source_configs, dict) else {}
    for header in appended_columns:
        current = next_configs.get(header)
        config = dict(current) if isinstance(current, dict) else {}
        config.setdefault("header_background_color", NOTE_SHEET_EXCEL_IMPORT_EXTRA_COLUMN_HEADER_BACKGROUND)
        config.setdefault("header_text_color", NOTE_SHEET_EXCEL_IMPORT_EXTRA_COLUMN_HEADER_TEXT)
        next_configs[header] = config
    next_document["column_configs"] = next_configs

    if "header_groups" in normalized:
        next_document["header_groups"] = _insert_columns_into_header_groups(
            normalized.get("header_groups"),
            len(columns),
            extra_count,
        )

    return next_document, appended_columns


def _normalize_import_record_key(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def _normalize_excel_import_extra_column_header(value: Any) -> str:
    header = _normalize_sheet_text(value)
    header = re.sub(r"[\r\n\t]+", " ", header)
    header = re.sub(r"\s{2,}", " ", header).strip()
    return header[:60].strip()


def _append_excel_import_extra_column_header(
    headers: list[str],
    used_keys: set[str],
    value: Any,
) -> None:
    header = _normalize_excel_import_extra_column_header(value)
    if not header:
        return
    key = _normalize_import_record_key(header)
    if not key or key in used_keys:
        return
    headers.append(header)
    used_keys.add(key)


def _find_column_index(columns: list[Any], header: str) -> int | None:
    for index, column in enumerate(columns):
        if _normalize_sheet_text(column) == header:
            return index
    return None


def _natural_sort_key(value: str) -> tuple[tuple[int, Any], ...]:
    normalized = value.casefold()
    parts = NATURAL_SORT_SPLIT_RE.split(normalized)
    key: list[tuple[int, Any]] = []
    for part in parts:
        if not part:
            continue
        if part.isdigit():
            key.append((0, int(part)))
        else:
            key.append((1, part))
    return tuple(key)
