"""Attendance and registration projections: preserve the established header and refund formula rules."""
from __future__ import annotations

import re
import time
from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
from backend.core.attendance.progress_style import parse_threshold_refund_rules
from backend.core.attendance.sheet_projection import _is_archived_attendance_row
from backend.core.notes.sheet_document import (
    _extract_document_entity_cells,
    _extract_document_entity_columns,
    _extract_document_entity_rows,
    _extract_document_grid_rows,
    _get_column_index,
    _get_document_entity_column_id,
    _get_document_entity_row_id,
    _get_formula_reference_row_offset,
    _normalize_document_json,
    _normalize_sheet_row,
    _normalize_sheet_text,
    excel_column_label as _excel_column_label,
    extract_document_rows as _extract_document_rows,
    insert_document_column as _insert_document_column,
    is_formula_expression as _is_formula_expression,
    normalize_document_columns as _normalize_document_columns,
    normalize_document_data_start_row as _normalize_document_data_start_row,
    replace_document_data_rows as _replace_document_data_rows,
)
from backend.core.notes.sheet_events import _broadcast_sheet_resource_update
from backend.models import SheetDocument
from sqlmodel import Session
from typing import Any

ensure_attendance_engine_importable()
from xlsln.kq5034.engine.monthly_template_rules import (
    NOTE_SHEET_ATTENDANCE_REFUND_PERIOD_NAME,
    NOTE_SHEET_REGISTRATION_GROUP_COLUMN,
    NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN,
    NOTE_SHEET_REGISTRATION_ORDER_REQUIRED_COLUMNS,
    NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN,
    NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN,
    NOTE_SHEET_REGISTRATION_SUBMITTED_AT_COLUMN,
)


NOTE_SHEET_REGISTRATION_STANDARD_HEADER_BACKGROUND = "#9DC3E6"


NOTE_SHEET_REGISTRATION_LINKED_USER_ID_NOTE = (
    "有的用户账号数据源不统一，这里可以逗号隔开填写其他相关id，会合并到主id数据中汇总进度"
)


def _is_registration_sheet(document: SheetDocument) -> bool:
    return (
        _normalize_sheet_text(document.sheet_key) == "registration"
        or _normalize_sheet_text(document.title) == "报名表"
    )


def _normalize_registration_sheet_header_document(document_json: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    next_document = dict(normalized)
    changed = False

    if NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN not in columns and _is_registration_append_sheet(columns):
        remark_index = _get_column_index(columns, "备注")
        insert_index = (remark_index + 1) if remark_index >= 0 else min(2, len(columns))
        next_document = _insert_document_column(
            next_document,
            insert_index=insert_index,
            header=NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN,
            width=72,
        )
        columns = _normalize_document_columns(next_document)
        changed = True

    if next_document.get("header_groups") != []:
        next_document["header_groups"] = []
        changed = True
    if next_document.get("merged_cells") != []:
        next_document["merged_cells"] = []
        changed = True

    data_start_row = _normalize_document_data_start_row(next_document)
    if data_start_row <= 0:
        data_start_row = 1
        next_document["data_start_row"] = data_start_row
        changed = True
    field_row_index = next_document.get("field_row_index")
    if not isinstance(field_row_index, int) or field_row_index < 0 or field_row_index >= data_start_row:
        next_document["field_row_index"] = 0
        changed = True

    grid_rows = _extract_document_grid_rows(next_document)
    if not grid_rows:
        grid_rows = [list(columns)]
        changed = True
    else:
        grid_rows = [_normalize_sheet_row(row, len(columns)) for row in grid_rows]
        if grid_rows[0] != columns:
            grid_rows[0] = list(columns)
            changed = True
    while len(grid_rows) < data_start_row:
        grid_rows.append([""] * len(columns))
        changed = True
    if next_document.get("grid_rows") != grid_rows:
        next_document["grid_rows"] = grid_rows
        changed = True

    next_document, style_changed = _apply_registration_standard_user_id_column_styles(next_document)
    changed = changed or style_changed
    next_document, order_visibility_changed = _apply_registration_standard_order_column_visibility(next_document)
    changed = changed or order_visibility_changed
    return next_document, changed


def _normalize_registration_sheet_header_persisted(
    session: Session,
    document: SheetDocument,
    document_json: dict[str, Any] | None = None,
) -> dict[str, Any]:
    source_document = dict(document_json if document_json is not None else (document.document_json or {}))
    if not _is_registration_sheet(document):
        return source_document if document_json is not None else _normalize_document_json(source_document)
    next_document, changed = _normalize_registration_sheet_header_document(source_document)
    if changed:
        document.document_json = next_document
        document.version = max(int(document.version or 1), 1) + 1
        document.updated_at = time.time()
        session.add(document)
        session.commit()
        session.refresh(document)
        _broadcast_sheet_resource_update(document)
    return dict(document.document_json or next_document)


def _apply_registration_standard_user_id_column_styles(document_json: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    target_indexes = [
        index
        for index, header in enumerate(columns)
        if header in {"用户ID", NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN, NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN}
    ]
    if not target_indexes:
        return normalized, False

    next_document = dict(normalized)
    changed = False

    column_configs = dict(next_document.get("column_configs")) if isinstance(next_document.get("column_configs"), dict) else {}
    for header in ("用户ID", NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN, NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN):
        if header not in columns:
            continue
        config = dict(column_configs.get(header)) if isinstance(column_configs.get(header), dict) else {}
        previous_config = dict(config)
        config["header_background_color"] = NOTE_SHEET_REGISTRATION_STANDARD_HEADER_BACKGROUND
        config.setdefault("width_mode", "fixed")
        if header == "用户ID":
            config.setdefault("font_family", "monospace")
            config.setdefault("duplicate_value_highlight", True)
        if header == NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN:
            config.setdefault("font_family", "monospace")
            config.setdefault("note", NOTE_SHEET_REGISTRATION_LINKED_USER_ID_NOTE)
        if header == NOTE_SHEET_REGISTRATION_OVERSEAS_COLUMN:
            config.setdefault("note", "海外/时差学员填“是”后，考勤重建会按课程规则将回放天数前移一档")
        if config != previous_config:
            changed = True
        column_configs[header] = config
    next_document["column_configs"] = column_configs

    field_row_index = normalized.get("field_row_index")
    header_rows = [0] if not isinstance(field_row_index, int) else [field_row_index]
    if isinstance(field_row_index, int) and field_row_index > 0:
        header_rows.insert(0, 0)

    cell_meta = dict(next_document.get("cell_meta")) if isinstance(next_document.get("cell_meta"), dict) else {}
    for row_index in header_rows:
        if row_index < 0:
            continue
        for column_index in target_indexes:
            key = f"{row_index}:{column_index}"
            meta = dict(cell_meta.get(key)) if isinstance(cell_meta.get(key), dict) else {}
            style = dict(meta.get("style")) if isinstance(meta.get("style"), dict) else {}
            previous_style = dict(style)
            style["background_color"] = NOTE_SHEET_REGISTRATION_STANDARD_HEADER_BACKGROUND
            meta["style"] = style
            if not cell_meta.get(key) or style != previous_style:
                changed = True
            cell_meta[key] = meta
    next_document["cell_meta"] = cell_meta

    entity_rows = _extract_document_entity_rows(next_document)
    entity_columns = _extract_document_entity_columns(next_document)
    entity_cells = _extract_document_entity_cells(next_document)
    if entity_rows and entity_columns and entity_cells:
        target_index_set = set(target_indexes)
        next_entity_cells = dict(entity_cells)
        for row_index in header_rows:
            if row_index < 0 or row_index >= len(entity_rows):
                continue
            row_id = _get_document_entity_row_id(entity_rows[row_index])
            if not row_id:
                continue
            source_row_cells = next_entity_cells.get(row_id)
            next_row_cells = dict(source_row_cells) if isinstance(source_row_cells, dict) else {}
            row_changed = False
            for column_index in target_index_set:
                if column_index < 0 or column_index >= len(entity_columns):
                    continue
                column_id = _get_document_entity_column_id(entity_columns[column_index])
                if not column_id:
                    continue
                source_cell = next_row_cells.get(column_id)
                next_cell = dict(source_cell) if isinstance(source_cell, dict) else {}
                style = dict(next_cell.get("style")) if isinstance(next_cell.get("style"), dict) else {}
                previous_style = dict(style)
                style["background_color"] = NOTE_SHEET_REGISTRATION_STANDARD_HEADER_BACKGROUND
                next_cell["style"] = style
                if next_cell != source_cell or style != previous_style:
                    next_row_cells[column_id] = next_cell
                    row_changed = True
            if row_changed:
                next_entity_cells[row_id] = next_row_cells
                changed = True
        if changed:
            next_document["entity_cells"] = next_entity_cells

    return next_document, changed


def _apply_registration_standard_order_column_visibility(document_json: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    if not any(header in columns for header in NOTE_SHEET_REGISTRATION_ORDER_REQUIRED_COLUMNS):
        return normalized, False

    column_configs = dict(normalized.get("column_configs")) if isinstance(normalized.get("column_configs"), dict) else {}
    if not column_configs:
        return normalized, False

    next_configs = dict(column_configs)
    changed = False
    for header in NOTE_SHEET_REGISTRATION_ORDER_REQUIRED_COLUMNS:
        config = next_configs.get(header)
        if not isinstance(config, dict) or config.get("hidden") is not True:
            continue
        next_config = dict(config)
        next_config.pop("hidden", None)
        if next_config:
            next_configs[header] = next_config
        else:
            next_configs.pop(header, None)
        changed = True

    if not changed:
        return normalized, False
    next_document = dict(normalized)
    next_document["column_configs"] = next_configs
    return next_document, True


def _parse_number_sort_value(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = "" if value is None else str(value).strip()
    if re.fullmatch(r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)", text):
        return float(text)
    return None


def _is_registration_append_sheet(columns: list[str]) -> bool:
    required = {
        NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN,
        NOTE_SHEET_REGISTRATION_GROUP_COLUMN,
        NOTE_SHEET_REGISTRATION_SUBMITTED_AT_COLUMN,
        "姓名",
    }
    return required.issubset(set(columns))


def _format_registration_match_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _attendance_row_has_identity_payload(row: list[Any], columns: list[str]) -> bool:
    indexes = {column: index for index, column in enumerate(columns)}
    identity_columns = (
        "报名日期",
        "分组",
        "学号",
        "姓名",
        "昵称",
        "用户ID",
        NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN,
        "商户订单号",
    )
    for column in identity_columns:
        index = indexes.get(column)
        if index is not None and index < len(row) and _normalize_sheet_text(row[index]):
            return True
    return False


def _extract_attendance_clockin_refund_period_reference(formula: Any) -> str:
    text = _normalize_sheet_text(formula)
    if NOTE_SHEET_ATTENDANCE_REFUND_PERIOD_NAME in text:
        return NOTE_SHEET_ATTENDANCE_REFUND_PERIOD_NAME
    match = re.search(r",\s*(\$?[A-Za-z]{1,3}\$?\d+)\s*\)\s*\*", text, re.I)
    if match:
        candidate = match.group(1).strip()
        if candidate:
            return candidate
    return "$J$3"


def _build_attendance_dual_clockin_refund_formula(
    document_json: dict[str, Any],
    columns: list[str],
    *,
    row_number: int,
    period_reference: str,
) -> str | None:
    try:
        from backend.core.attendance.nianzhu_course_sheets import (
            _attendance_refund_period_count_expression,
            _attendance_zen_clockin_refund_formula,
        )

        formula, _refund_limit = _attendance_zen_clockin_refund_formula(
            document_json,
            columns,
            row_number=row_number,
            colearn_period_reference=_attendance_refund_period_count_expression(document_json, columns),
        )
        return formula
    except ValueError:
        # Older dual-clock-in sheets may not yet have parseable row-3 rule notes.
        # Keep their existing compatibility path until their configuration is migrated.
        pass

    study_index = _get_column_index(columns, "共学打卡")
    practice_index = _get_column_index(columns, "共修打卡")
    if study_index < 0 or practice_index < 0:
        return None
    study_ref = f"{_excel_column_label(study_index)}{row_number}"
    practice_ref = f"{_excel_column_label(practice_index)}{row_number}"
    period_ref = period_reference.strip() or "$J$3"
    return (
        f"=MIN(IFERROR(VALUE({study_ref}),0),{period_ref})*5"
        f"+MIN(IFERROR(VALUE({practice_ref}),0),{period_ref})*5"
    )


def _build_attendance_total_refund_formula(
    columns: list[str],
    *,
    row_number: int,
    standard_amount_row_number: int,
) -> str | None:
    video_index = _get_column_index(columns, "视频应返款")
    clockin_index = _get_column_index(columns, "打卡应返款")
    order_amount_index = _get_column_index(columns, "订单金额")
    if video_index < 0 or clockin_index < 0 or order_amount_index < 0:
        return None
    video_ref = f"{_excel_column_label(video_index)}{row_number}"
    clockin_ref = f"{_excel_column_label(clockin_index)}{row_number}"
    order_ref = f"{_excel_column_label(order_amount_index)}{row_number}"
    standard_amount_ref = f"${_excel_column_label(order_amount_index)}${standard_amount_row_number}"
    computed_refund = f"IFERROR({video_ref}+{clockin_ref}+{order_ref}-IF({standard_amount_ref}>0,{standard_amount_ref},{order_ref}),0)"
    return f"=IF({order_ref}>0,MIN(MAX({computed_refund},0),{order_ref}),0)"


def _build_attendance_zen_guest_formula(columns: list[str], *, row_number: int) -> str | None:
    completed_video_index = _get_column_index(columns, "完成视频数")
    clockin_index = _get_column_index(columns, "打卡数")
    if completed_video_index < 0 or clockin_index < 0:
        return None
    completed_video_ref = f"{_excel_column_label(completed_video_index)}{row_number}"
    clockin_ref = f"{_excel_column_label(clockin_index)}{row_number}"
    return f'=IF(AND({completed_video_ref}>=11,{clockin_ref}>=7),"是","")'


def _formula_row_ranges(column_indexes: list[int], row_number: int) -> list[str]:
    sorted_indexes = sorted({index for index in column_indexes if index >= 0})
    if not sorted_indexes:
        return []

    ranges: list[str] = []
    start = previous = sorted_indexes[0]
    for index in sorted_indexes[1:]:
        if index == previous + 1:
            previous = index
            continue
        start_ref = f"{_excel_column_label(start)}{row_number}"
        previous_ref = f"{_excel_column_label(previous)}{row_number}"
        ranges.append(start_ref if start == previous else f"{start_ref}:{previous_ref}")
        start = previous = index
    start_ref = f"{_excel_column_label(start)}{row_number}"
    previous_ref = f"{_excel_column_label(previous)}{row_number}"
    ranges.append(start_ref if start == previous else f"{start_ref}:{previous_ref}")
    return ranges


def _attendance_video_progress_column_indexes(columns: list[str]) -> list[int]:
    return [
        index
        for index, header in enumerate(columns)
        if _is_attendance_video_progress_column(header)
    ]


def _build_attendance_completed_video_formula(
    columns: list[str],
    *,
    row_number: int,
) -> str | None:
    ranges = _formula_row_ranges(_attendance_video_progress_column_indexes(columns), row_number)
    if not ranges:
        return None
    parts = [f'COUNTIF({range_ref},"*完成*")' for range_ref in ranges]
    parts.extend(f'COUNTIF({range_ref},"*回放*")' for range_ref in ranges)
    return "=" + "+".join(parts)


def _build_attendance_clockin_refund_formula(
    document_json: dict[str, Any],
    columns: list[str],
    *,
    row_number: int,
) -> str | None:
    clockin_index = _get_column_index(columns, "打卡数")
    refund_index = _get_column_index(columns, "打卡应返款")
    if clockin_index < 0 or refund_index < 0:
        return None
    rules = _attendance_clockin_rules_by_column(document_json, columns).get(clockin_index)
    if not rules:
        grid_rows = _extract_document_grid_rows(document_json)
        data_start_row = _normalize_document_data_start_row(document_json)
        for raw_row in reversed(grid_rows[:data_start_row]):
            row = _normalize_sheet_row(raw_row, len(columns))
            rules = parse_threshold_refund_rules(row[refund_index])
            if rules:
                break
    if not rules:
        return None
    clockin_ref = f"{_excel_column_label(clockin_index)}{row_number}"
    parts: list[str] = []
    for rule in sorted(rules, key=lambda item: item.threshold, reverse=True):
        parts.extend([
            f"{clockin_ref}>={_format_registration_match_cell(rule.threshold)}",
            _format_registration_match_cell(rule.refund_amount),
        ])
    parts.append("0")
    return "=SWITCH(TRUE," + ",".join(parts) + ")"


def _build_attendance_current_refund_formula(columns: list[str], *, row_number: int) -> str | None:
    total_index = _get_column_index(columns, "总应返款")
    refunded_index = _get_column_index(columns, "已返款")
    order_amount_index = _get_column_index(columns, "订单金额")
    if total_index < 0 or refunded_index < 0 or order_amount_index < 0:
        return None
    total_ref = f"{_excel_column_label(total_index)}{row_number}"
    refunded_ref = f"{_excel_column_label(refunded_index)}{row_number}"
    order_ref = f"{_excel_column_label(order_amount_index)}{row_number}"
    return f"=IF({order_ref}>0,MAX({total_ref}-{refunded_ref},0),0)"


def _build_attendance_refund_config_formula(columns: list[str], *, row_number: int) -> str | None:
    merchant_order_index = _get_column_index(columns, "商户订单号")
    current_refund_index = _get_column_index(columns, "当前应返款")
    if merchant_order_index < 0 or current_refund_index < 0:
        return None
    merchant_order_ref = f"{_excel_column_label(merchant_order_index)}{row_number}"
    current_refund_ref = f"{_excel_column_label(current_refund_index)}{row_number}"
    period_ref = f"${_excel_column_label(current_refund_index)}$1"
    return (
        f'=IF({current_refund_ref}>0,TEXTJOIN(",",TRUE,{merchant_order_ref},{current_refund_ref},'
        f'"念住闯关每日返款",{merchant_order_ref}&"_day"&{period_ref}),"")'
    )


def _normalize_attendance_managed_refund_formulas(
    document_json: dict[str, Any],
    *,
    assume_normalized: bool = False,
) -> tuple[dict[str, Any], int]:
    normalized = dict(document_json) if assume_normalized else _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    formula_builders = {
        "禅客": lambda row_number: _build_attendance_zen_guest_formula(columns, row_number=row_number),
        "完成视频数": lambda row_number: _build_attendance_completed_video_formula(columns, row_number=row_number),
        "打卡应返款": lambda row_number: _build_attendance_clockin_refund_formula(normalized, columns, row_number=row_number),
        "总应返款": lambda row_number: _build_attendance_total_refund_formula(
            columns,
            row_number=row_number,
            standard_amount_row_number=standard_amount_row_number,
        ),
        "当前应返款": lambda row_number: _build_attendance_current_refund_formula(columns, row_number=row_number),
        "返款配置": lambda row_number: _build_attendance_refund_config_formula(columns, row_number=row_number),
    }
    target_column_indexes = {
        _get_column_index(columns, header)
        for header in formula_builders
    }
    target_column_indexes.discard(-1)
    if not target_column_indexes:
        return document_json, 0

    rows = [
        _normalize_sheet_row(row, len(columns))
        for row in _extract_document_rows(normalized)
    ]
    if not rows:
        return document_json, 0

    row_reference_offset = _get_formula_reference_row_offset(normalized)
    standard_amount_row_number = row_reference_offset if row_reference_offset > 0 else 3
    changed_cells: list[tuple[int, int]] = []
    for row_index, row in enumerate(rows):
        if _is_archived_attendance_row(row, columns) or not _attendance_row_has_identity_payload(row, columns):
            continue
        row_number = row_reference_offset + row_index + 1
        for header, builder in formula_builders.items():
            column_index = _get_column_index(columns, header)
            if column_index not in target_column_indexes:
                continue
            formula = builder(row_number)
            if not formula:
                continue
            if row[column_index] != formula:
                row[column_index] = formula
                changed_cells.append((row_index, column_index))

    if not changed_cells:
        return document_json, 0

    next_document = _replace_document_data_rows(normalized, rows)
    data_start_row = _normalize_document_data_start_row(normalized)
    for row_index, column_index in changed_cells:
        next_document = _set_document_entity_cell_value(
            next_document,
            document_row=data_start_row + row_index,
            column_index=column_index,
            value=rows[row_index][column_index],
        )
    return next_document, len(changed_cells)


def _is_legacy_nianzhu_zen_guest_formula(value: Any) -> bool:
    text = _normalize_sheet_text(value)
    if not _is_formula_expression(text):
        return False
    compact = re.sub(r"\s+", "", text).upper()
    return ">=11" in compact and ">=7" in compact and (
        compact.startswith("=AND(")
        or compact.startswith("=IF(AND(")
    )


def _find_attendance_standard_order_amount(rows: list[list[Any]], columns: list[str]) -> str:
    order_amount_index = _get_column_index(columns, "订单金额")
    if order_amount_index < 0:
        return ""
    for row in rows:
        amount = _parse_number_sort_value(row[order_amount_index] if order_amount_index < len(row) else "")
        if amount is not None and amount > 0:
            return _format_registration_match_cell(amount)
    return ""


def _set_document_entity_cell_value(
    document_json: dict[str, Any],
    *,
    document_row: int,
    column_index: int,
    value: Any,
) -> dict[str, Any]:
    entity_rows = _extract_document_entity_rows(document_json)
    entity_columns = _extract_document_entity_columns(document_json)
    if (
        document_row < 0
        or column_index < 0
        or document_row >= len(entity_rows)
        or column_index >= len(entity_columns)
    ):
        return document_json
    row_id = _get_document_entity_row_id(entity_rows[document_row])
    column_id = _get_document_entity_column_id(entity_columns[column_index])
    if not row_id or not column_id:
        return document_json

    entity_cells = _extract_document_entity_cells(document_json)
    row_cells = entity_cells.get(row_id)
    next_row_cells = dict(row_cells) if isinstance(row_cells, dict) else {}
    source_cell = next_row_cells.get(column_id)
    next_cell = dict(source_cell) if isinstance(source_cell, dict) else {}
    next_cell["value"] = value
    if _is_formula_expression(value):
        next_cell.pop("rich_text", None)
        if next_cell.get("cell_type") == "rich_text":
            next_cell.pop("cell_type", None)
    if next_cell == source_cell:
        return document_json

    next_row_cells[column_id] = next_cell
    next_entity_cells = dict(entity_cells)
    next_entity_cells[row_id] = next_row_cells
    next_document = dict(document_json)
    next_document["entity_cells"] = next_entity_cells
    return next_document


def _normalize_attendance_current_refund_note(value: Any) -> str:
    text = _normalize_sheet_text(value)
    if not text:
        return text
    should_normalize = "返款" in text or "最近运行更新时间" in text
    if not should_normalize:
        return text
    timestamp_match = re.search(
        r"\d{4}/\d{1,2}/\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?(?:,\d+)?",
        text,
    )
    if timestamp_match:
        return timestamp_match.group(0)
    if "待首次同步" in text:
        return "待首次同步"
    normalized = re.sub(
        r"^\s*[^\r\n]*返款\s*(?:[\r\n]+|(?=最近运行更新时间\s*[:：]?))",
        "",
        text,
        count=1,
    ).strip()
    normalized = re.sub(
        r"^\s*最近运行更新时间\s*[:：]?\s*",
        "",
        normalized,
        count=1,
    ).strip()
    if normalized != text:
        return normalized
    if re.fullmatch(r"\s*[^\r\n]*返款\s*", text):
        return ""
    return text


def _normalize_attendance_refund_config_row(
    document_json: dict[str, Any],
    columns: list[str],
) -> tuple[dict[str, Any], int]:
    grid_rows = _extract_document_grid_rows(document_json)
    config_row_index = _normalize_document_data_start_row(document_json) - 1
    field_row_index = int(document_json.get("field_row_index") or 0)
    period_display_index = _get_column_index(columns, "已返款")
    order_amount_index = _get_column_index(columns, "订单金额")
    current_refund_index = _get_column_index(columns, "当前应返款")
    if not grid_rows or config_row_index < 0 or config_row_index >= len(grid_rows) or config_row_index <= field_row_index:
        return document_json, 0

    next_grid_rows = [list(row) if isinstance(row, list) else [] for row in grid_rows]
    config_row = _normalize_sheet_row(next_grid_rows[config_row_index], len(columns))
    config_changed_cells: list[int] = []
    if period_display_index >= 0:
        period_label_formula = f'="第"&{NOTE_SHEET_ATTENDANCE_REFUND_PERIOD_NAME}&"周"'
        current_period_label = _normalize_sheet_text(config_row[period_display_index])
        current_period_label_compact = re.sub(r"\s+", "", current_period_label)
        legacy_day_label_formula = f'="第"&{NOTE_SHEET_ATTENDANCE_REFUND_PERIOD_NAME}&"天"'
        if (
            not current_period_label
            or current_period_label_compact == legacy_day_label_formula
        ):
            config_row[period_display_index] = period_label_formula
            config_changed_cells.append(period_display_index)
    standard_amount = _find_attendance_standard_order_amount(
        [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(document_json)],
        columns,
    )
    if (
        order_amount_index >= 0
        and standard_amount
        and (
            not _normalize_sheet_text(config_row[order_amount_index])
            or _is_formula_expression(config_row[order_amount_index])
        )
    ):
        config_row[order_amount_index] = standard_amount
        config_changed_cells.append(order_amount_index)
    if current_refund_index >= 0:
        current_refund_note = _normalize_attendance_current_refund_note(config_row[current_refund_index])
        if current_refund_note != _normalize_sheet_text(config_row[current_refund_index]):
            config_row[current_refund_index] = current_refund_note
            config_changed_cells.append(current_refund_index)
    if not config_changed_cells:
        return document_json, 0

    next_grid_rows[config_row_index] = config_row
    next_document = dict(document_json)
    next_document["grid_rows"] = next_grid_rows
    for column_index in config_changed_cells:
        next_document = _set_document_entity_cell_value(
            next_document,
            document_row=config_row_index,
            column_index=column_index,
            value=config_row[column_index],
        )
    return next_document, len(config_changed_cells)


def _normalize_attendance_current_refund_config_note(
    document_json: dict[str, Any],
    columns: list[str],
) -> tuple[dict[str, Any], int]:
    grid_rows = _extract_document_grid_rows(document_json)
    config_row_index = _normalize_document_data_start_row(document_json) - 1
    field_row_index = int(document_json.get("field_row_index") or 0)
    current_refund_index = _get_column_index(columns, "当前应返款")
    if (
        current_refund_index < 0
        or not grid_rows
        or config_row_index < 0
        or config_row_index >= len(grid_rows)
        or config_row_index <= field_row_index
    ):
        return document_json, 0

    next_grid_rows = [list(row) if isinstance(row, list) else [] for row in grid_rows]
    config_row = _normalize_sheet_row(next_grid_rows[config_row_index], len(columns))
    current_refund_note = _normalize_attendance_current_refund_note(config_row[current_refund_index])
    if current_refund_note == _normalize_sheet_text(config_row[current_refund_index]):
        return document_json, 0

    config_row[current_refund_index] = current_refund_note
    next_grid_rows[config_row_index] = config_row
    next_document = dict(document_json)
    next_document["grid_rows"] = next_grid_rows
    next_document = _set_document_entity_cell_value(
        next_document,
        document_row=config_row_index,
        column_index=current_refund_index,
        value=current_refund_note,
    )
    return next_document, 1


def _attendance_incentive_policy_disabled(document_json: dict[str, Any]) -> bool:
    """与考勤重算一致：source_meta.incentive_policy 关闭表示免费课程，无促学金。"""
    source_meta = document_json.get("source_meta")
    if not isinstance(source_meta, dict):
        return False
    return str(source_meta.get("incentive_policy") or "").strip().lower() in {"disabled", "disabled_hidden", "none"}


def _normalize_attendance_dual_clockin_refund_formulas(
    document_json: dict[str, Any],
    *,
    assume_normalized: bool = False,
) -> tuple[dict[str, Any], int]:
    normalized = dict(document_json) if assume_normalized else _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    normalized, note_changed_count = _normalize_attendance_current_refund_config_note(normalized, columns)
    refund_index = _get_column_index(columns, "打卡应返款")
    total_index = _get_column_index(columns, "总应返款")
    zen_guest_index = _get_column_index(columns, "禅客")
    has_dual_clockin_refund = (
        refund_index >= 0
        and _get_column_index(columns, "共学打卡") >= 0
        and _get_column_index(columns, "共修打卡") >= 0
        # 免费课程返款恒为 =0，不能被兼容规范化改回收费公式；收费课程保持原算法。
        and not _attendance_incentive_policy_disabled(normalized)
    )
    config_row_changed_count = 0
    if has_dual_clockin_refund:
        normalized, config_row_changed_count = _normalize_attendance_refund_config_row(normalized, columns)

    if zen_guest_index < 0 and not has_dual_clockin_refund:
        changed_count = note_changed_count + config_row_changed_count
        return (normalized, changed_count) if changed_count else (document_json, 0)

    rows = [
        _normalize_sheet_row(row, len(columns))
        for row in _extract_document_rows(normalized)
    ]
    changed_formula_cells: list[tuple[int, int]] = []
    row_reference_offset = _get_formula_reference_row_offset(normalized)
    standard_amount_row_number = row_reference_offset if row_reference_offset > 0 else 3
    for row_index, row in enumerate(rows):
        row_number = row_reference_offset + row_index + 1
        if zen_guest_index >= 0 and _is_legacy_nianzhu_zen_guest_formula(row[zen_guest_index]):
            next_zen_guest_formula = _build_attendance_zen_guest_formula(columns, row_number=row_number)
            if next_zen_guest_formula and next_zen_guest_formula != row[zen_guest_index]:
                row[zen_guest_index] = next_zen_guest_formula
                changed_formula_cells.append((row_index, zen_guest_index))

        current_formula = row[refund_index] if has_dual_clockin_refund else ""
        if has_dual_clockin_refund and _is_formula_expression(current_formula):
            next_formula = _build_attendance_dual_clockin_refund_formula(
                normalized,
                columns,
                row_number=row_number,
                period_reference=_extract_attendance_clockin_refund_period_reference(current_formula),
            )
            if next_formula and next_formula != current_formula:
                row[refund_index] = next_formula
                changed_formula_cells.append((row_index, refund_index))

        if has_dual_clockin_refund and total_index >= 0 and _is_formula_expression(row[total_index]):
            next_total_formula = _build_attendance_total_refund_formula(
                columns,
                row_number=row_number,
                standard_amount_row_number=standard_amount_row_number,
            )
            if next_total_formula and next_total_formula != row[total_index]:
                row[total_index] = next_total_formula
                changed_formula_cells.append((row_index, total_index))

    changed_count = note_changed_count + config_row_changed_count
    next_document = normalized
    if changed_formula_cells:
        next_document = _replace_document_data_rows(next_document, rows)
        data_start_row = _normalize_document_data_start_row(normalized)
        for row_index, column_index in changed_formula_cells:
            next_document = _set_document_entity_cell_value(
                next_document,
                document_row=data_start_row + row_index,
                column_index=column_index,
                value=rows[row_index][column_index],
            )
        changed_count += len(changed_formula_cells)

    if has_dual_clockin_refund:
        next_document, next_config_row_changed_count = _normalize_attendance_refund_config_row(next_document, columns)
        changed_count += next_config_row_changed_count

    if changed_count <= 0:
        return document_json, 0
    return next_document, changed_count


def _normalize_attendance_dual_clockin_refund_formulas_persisted(
    session: Session,
    document: SheetDocument,
    document_json: dict[str, Any],
) -> dict[str, Any]:
    next_document, changed_count = _normalize_attendance_dual_clockin_refund_formulas(
        document_json,
        assume_normalized=True,
    )
    if not changed_count:
        return next_document
    document.document_json = next_document
    document.updated_at = time.time()
    session.add(document)
    session.commit()
    session.refresh(document)
    return dict(document.document_json or {})


def _normalize_attendance_managed_refund_formulas_persisted(
    session: Session,
    document: SheetDocument,
    document_json: dict[str, Any],
) -> dict[str, Any]:
    next_document, changed_count = _normalize_attendance_managed_refund_formulas(
        document_json,
        assume_normalized=True,
    )
    if not changed_count:
        return next_document
    document.document_json = next_document
    document.updated_at = time.time()
    session.add(document)
    session.commit()
    session.refresh(document)
    return dict(document.document_json or {})


def _is_attendance_video_progress_column(header: str) -> bool:
    return re.search(r"第\s*0*\d+\s*课", _normalize_sheet_text(header)) is not None


def _is_attendance_clockin_count_column(header: str) -> bool:
    return _normalize_sheet_text(header) in {"打卡数", "共学打卡", "共修打卡"}


def _attendance_clockin_rules_by_column(document_json: dict[str, Any], columns: list[str]) -> dict[int, Any]:
    grid_rows = _extract_document_grid_rows(document_json)
    if not grid_rows:
        return {}

    data_start_row = _normalize_document_data_start_row(document_json)
    header_rows = [
        _normalize_sheet_row(row, len(columns))
        for row in grid_rows[:data_start_row]
    ]
    if not header_rows:
        return {}

    rules_by_column: dict[int, Any] = {}
    for column_index, header in enumerate(columns):
        if not _is_attendance_clockin_count_column(header):
            continue
        candidates = [
            row[column_index]
            for row in header_rows
            if column_index < len(row)
        ]
        for candidate in reversed(candidates):
            rules = parse_threshold_refund_rules(candidate)
            if rules:
                rules_by_column[column_index] = rules
                break
    return rules_by_column


def _apply_course_attendance_header_links_for_response(
    session: Session,
    document: SheetDocument,
    document_json: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    next_document = document_json
    total_count = 0
    try:
        from backend.core.attendance.nianzhu_course_sheets import apply_course_attendance_header_links_for_response as apply_nianzhu_links
    except Exception:
        apply_nianzhu_links = None
    if apply_nianzhu_links is not None:
        next_document, count = apply_nianzhu_links(
            session,
            attendance=document,
            document_json=next_document,
        )
        total_count += count

    try:
        from backend.core.attendance.fanbei_course_sheets import apply_course_attendance_header_links_for_response as apply_fanbei_links
    except Exception:
        apply_fanbei_links = None
    if apply_fanbei_links is not None:
        next_document, count = apply_fanbei_links(
            session,
            attendance=document,
            document_json=next_document,
        )
        total_count += count

    return next_document, total_count
