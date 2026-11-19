"""Reconcile registration rows into attendance documents, preserving identity, archived progress and styles."""
from __future__ import annotations

import re
from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
from backend.core.attendance.sheet_normalization import (
    _attendance_row_has_identity_payload,
    _format_registration_match_cell,
    _normalize_attendance_dual_clockin_refund_formulas,
    _normalize_attendance_managed_refund_formulas,
    _parse_number_sort_value,
)
from backend.core.attendance.sheet_projection import (
    _is_archived_attendance_row,
    _is_attendance_tracking_sheet,
    _parse_registration_submitted_at_datetime,
    _registration_cutoff_date,
    order_attendance_rows_by_dynamic_expiration as _order_attendance_rows_by_dynamic_expiration,
)
from backend.core.notes.sheet_document import (
    _delete_document_entity_data_rows,
    _extract_document_entity_cells,
    _extract_document_entity_columns,
    _extract_document_entity_rows,
    _extract_document_grid_rows,
    _get_column_index,
    _get_document_entity_column_id,
    _get_document_entity_row_id,
    _get_formula_reference_row_offset,
    _natural_sort_key,
    _new_sheet_row_id,
    _normalize_document_json,
    _normalize_sheet_row,
    _normalize_sheet_text,
    _parse_cell_meta_key,
    _remap_cell_meta_rows,
    _remap_document_entity_data_rows,
    _remap_row_formula_cell_references,
    _shift_cell_meta_rows_for_delete,
    _shift_merged_cell_rows_for_delete,
    _strip_legacy_text_prefix,
    _with_inline_cell_link,
    extract_document_rows as _extract_document_rows,
    is_formula_expression as _is_formula_expression,
    normalize_document_columns as _normalize_document_columns,
    normalize_document_data_start_row as _normalize_document_data_start_row,
    replace_document_data_rows as _replace_document_data_rows,
)
from copy import deepcopy
from datetime import date
from typing import Any

ensure_attendance_engine_importable()
from xlsln.kq5034.engine.monthly_template_rules import (
    NOTE_SHEET_REGISTRATION_FROZEN_AT_COLUMN,
    NOTE_SHEET_REGISTRATION_GROUP_COLUMN,
    NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN,
    NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN,
    NOTE_SHEET_REGISTRATION_SUBMITTED_AT_COLUMN,
    NOTE_SHEET_REGISTRATION_TRACKING_DEADLINE_COLUMN,
    NOTE_SHEET_REGISTRATION_TRACKING_GROUP_COLUMN,
    NOTE_SHEET_REGISTRATION_TRACKING_STATUS_COLUMN,
    _filter_entity_model_for_document_row_prefix,
    _remap_existing_rows_for_insert,
    _shift_cell_meta_rows_for_insert,
    _shift_formula_value_references,
)


NOTE_SHEET_CELL_ACTION_SHEET_EXPORT = "sheet_export"


NOTE_SHEET_CELL_ACTION_ATTENDANCE_EXPORT = "attendance_export"


NOTE_SHEET_ATTENDANCE_FEEDBACK_TEXT = "反馈问题"


NOTE_SHEET_ATTENDANCE_FEEDBACK_URL = "/kq5034/feedback"


NOTE_SHEET_INLINE_LINK_STYLE = {"text_color": "#0000FF", "underline": True}


NOTE_SHEET_ATTENDANCE_INITIAL_ZERO_COLUMNS = {
    "禅客",
    "优秀学员评分",
    "完成视频数",
    "视频应返款",
    "打卡应返款",
    "总应返款",
    "已返款",
    "当前应返款",
}


NOTE_SHEET_ATTENDANCE_SOURCE_OVERLAY_COLUMNS = {
    "报名日期",
    "学号",
    "分组",
    "组号",
    "姓名",
    "昵称",
    "微信昵称",
    "手机号",
    "微信支付订单号",
    "订单日期",
    "商户订单号",
    "订单金额",
    "用户ID",
    NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN,
    "匹配得分",
    "规则版本",
    NOTE_SHEET_REGISTRATION_TRACKING_STATUS_COLUMN,
    NOTE_SHEET_REGISTRATION_TRACKING_GROUP_COLUMN,
    NOTE_SHEET_REGISTRATION_TRACKING_DEADLINE_COLUMN,
}


NOTE_SHEET_ATTENDANCE_REGISTRATION_AUTHORITATIVE_COLUMNS = {
    "报名日期",
    "学号",
    "分组",
    "组号",
    "姓名",
    "昵称",
    "微信昵称",
    "手机号",
    "微信支付订单号",
    "订单日期",
    "商户订单号",
    "订单金额",
    "已返款",
    "用户ID",
    NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN,
    "匹配得分",
}


NOTE_SHEET_ATTENDANCE_GROUP_IDENTITY_BACKGROUND_COLORS = [
    "#DDEBF7",
    "#FCE4D6",
    "#E2F0D9",
    "#FFF2CC",
    "#E4DFEC",
    "#DAEEF3",
    "#F4CCCC",
    "#EADCF8",
]


NOTE_SHEET_ATTENDANCE_GROUP_IDENTITY_END_COLUMNS = (
    "禅客",
    "优秀学员评分",
    "用户ID",
    "商户订单号",
    "昵称",
)


NOTE_SHEET_ATTENDANCE_TRAILING_META_COLUMNS = {
    "规则版本",
    NOTE_SHEET_REGISTRATION_TRACKING_GROUP_COLUMN,
    NOTE_SHEET_REGISTRATION_TRACKING_STATUS_COLUMN,
    NOTE_SHEET_REGISTRATION_TRACKING_DEADLINE_COLUMN,
    NOTE_SHEET_REGISTRATION_FROZEN_AT_COLUMN,
}


def _is_archived_registration_row(row: list[Any], columns: list[str], *, now: date | None = None) -> bool:
    submitted_at_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_SUBMITTED_AT_COLUMN)
    if submitted_at_index < 0:
        return False
    submitted_at = _parse_registration_submitted_at_datetime(row[submitted_at_index])
    return submitted_at is not None and submitted_at.date() < _registration_cutoff_date(now)


CHINESE_INTEGER_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}


REGISTRATION_GROUP_SEQUENCE_RE = re.compile(
    r"^\s*(?P<group>\d{1,3})\s*(?:[_\-－–—]|组)\s*(?P<number>\d{1,4})\s*(?:号)?\s*$"
)


def _parse_chinese_integer(value: str) -> int | None:
    text = value.strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if any(char not in (set(CHINESE_INTEGER_DIGITS) | {"十"}) for char in text):
        return None
    if "十" in text:
        left, _sep, right = text.partition("十")
        tens = 1 if not left else CHINESE_INTEGER_DIGITS.get(left)
        ones = 0 if not right else CHINESE_INTEGER_DIGITS.get(right)
        if tens is None or ones is None:
            return None
        return tens * 10 + ones
    if len(text) == 1:
        return CHINESE_INTEGER_DIGITS.get(text)
    digits = [CHINESE_INTEGER_DIGITS.get(char) for char in text]
    if any(digit is None for digit in digits):
        return None
    return int("".join(str(digit) for digit in digits if digit is not None))


def _parse_registration_group_number(value: Any) -> str | None:
    text = _normalize_sheet_text(value)
    if not text:
        return None
    match = re.search(r"(?:第\s*)?(\d{1,3})\s*(?:小组|组)", text)
    if match:
        return str(int(match.group(1)))
    match = re.search(r"(?:第\s*)?([零〇一二两三四五六七八九十]{1,4})\s*(?:小组|组)", text)
    if match:
        number = _parse_chinese_integer(match.group(1))
        return str(number) if number and number > 0 else None
    return None


def _parse_registration_group_sequence(value: Any) -> tuple[str, int, int] | None:
    text = _normalize_sheet_text(value)
    if not text:
        return None
    match = REGISTRATION_GROUP_SEQUENCE_RE.fullmatch(text)
    if not match:
        return None
    member_text = match.group("number")
    member = int(member_text)
    return str(int(match.group("group"))), member, max(len(member_text), 2)


def _registration_rows_have_group_scoped_sequences(rows: list[list[Any]], sequence_index: int) -> bool:
    if sequence_index < 0:
        return False
    return any(
        _parse_registration_group_sequence(row[sequence_index] if sequence_index < len(row) else "") is not None
        for row in rows
    )


def _repair_group_scoped_sequence_column_config(document_json: dict[str, Any], column_name: str) -> dict[str, Any]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)

    sequence_index = _get_column_index(columns, column_name)
    if sequence_index < 0:
        return document_json

    rows = [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(normalized)]
    if not _registration_rows_have_group_scoped_sequences(rows, sequence_index):
        return document_json

    configs = normalized.get("column_configs")
    if not isinstance(configs, dict):
        return document_json

    current = configs.get(column_name)
    if not isinstance(current, dict) or "value_type" not in current:
        return document_json

    next_config = dict(current)
    next_config.pop("value_type", None)
    next_configs = dict(configs)
    if next_config:
        next_configs[column_name] = next_config
    else:
        next_configs.pop(column_name, None)

    next_document = dict(normalized)
    next_document["column_configs"] = next_configs
    return next_document


def _repair_attendance_student_id_column_config(document_json: dict[str, Any]) -> dict[str, Any]:
    return _repair_group_scoped_sequence_column_config(document_json, "学号")


def _repair_attendance_group_column_configs(document_json: dict[str, Any]) -> dict[str, Any]:
    normalized = _normalize_document_json(document_json)
    configs = normalized.get("column_configs")
    if not isinstance(configs, dict):
        return normalized
    next_configs = dict(configs)
    changed = False
    for column_name in (NOTE_SHEET_REGISTRATION_GROUP_COLUMN, "组号"):
        current = next_configs.get(column_name)
        if not isinstance(current, dict) or "value_type" not in current:
            continue
        next_config = dict(current)
        next_config.pop("value_type", None)
        next_configs[column_name] = next_config
        changed = True
    if changed:
        normalized["column_configs"] = next_configs
    return normalized


def _repair_attendance_note_row_style(document_json: dict[str, Any]) -> dict[str, Any]:
    """Keep the attendance note row visually consistent with the sheet standard.

    Excel export is a workbook/sheet menu capability, so legacy in-cell export
    buttons are removed while normal note-row links remain intact.
    """
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    note_row_index = int(normalized.get("data_start_row") or 1) - 1
    if not columns or note_row_index < 0:
        return normalized
    source_meta = normalized.get("cell_meta")
    next_meta = dict(source_meta) if isinstance(source_meta, dict) else {}
    for column_index in range(len(columns)):
        key = f"{note_row_index}:{column_index}"
        cell = dict(next_meta.get(key) or {})
        style = dict(cell.get("style") or {})
        style["background_color"] = "#D8D8D8"
        cell["style"] = style
        next_meta[key] = cell
    export_key = f"{note_row_index}:0"
    export_cell = dict(next_meta.get(export_key) or {})
    export_action = export_cell.get("action")
    if isinstance(export_action, dict) and export_action.get("type") in {
        NOTE_SHEET_CELL_ACTION_SHEET_EXPORT,
        NOTE_SHEET_CELL_ACTION_ATTENDANCE_EXPORT,
    }:
        export_cell.pop("action", None)
    next_meta[export_key] = export_cell
    grid_rows = normalized.get("grid_rows")
    if isinstance(grid_rows, list) and note_row_index < len(grid_rows):
        next_grid_rows = [list(row) if isinstance(row, list) else row for row in grid_rows]
        note_row = list(next_grid_rows[note_row_index])
        while len(note_row) < len(columns):
            note_row.append("")
        if _normalize_sheet_text(note_row[0]).lower() == "导出excel":
            note_row[0] = ""
        next_grid_rows[note_row_index] = note_row
        normalized["grid_rows"] = next_grid_rows
    # The merged FAQ anchor follows the legacy template's emphasized near-grey.
    faq_key = f"{note_row_index}:1"
    faq_cell = dict(next_meta.get(faq_key) or {})
    faq_style = dict(faq_cell.get("style") or {})
    faq_style["background_color"] = "#D9D9D9"
    faq_cell["style"] = faq_style
    next_meta[faq_key] = faq_cell
    normalized["cell_meta"] = next_meta
    return _normalize_attendance_feedback_link(normalized)


def _build_registration_match_summary(**overrides: int) -> dict[str, int]:
    summary = {
        "target_count": 0,
        "updated_count": 0,
        "skipped_count": 0,
        "error_count": 0,
        "warning_count": 0,
        "matched_count": 0,
        "unmatched_count": 0,
        "invalid_count": 0,
        "already_complete_count": 0,
    }
    for key, value in overrides.items():
        summary[key] = int(value or 0)
    return summary


def _registration_attendance_row_identity(row: list[Any], columns: list[str]) -> tuple[str, str, str]:
    user_id_index = _get_column_index(columns, "用户ID")
    student_id_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN)
    if student_id_index < 0:
        student_id_index = _get_column_index(columns, "学号")
    merchant_order_index = _get_column_index(columns, "商户订单号")
    user_id = _normalize_sheet_text(row[user_id_index]) if user_id_index >= 0 else ""
    student_id = _normalize_sheet_text(row[student_id_index]) if student_id_index >= 0 else ""
    merchant_order_id = (
        _strip_legacy_text_prefix(row[merchant_order_index])
        if merchant_order_index >= 0
        else ""
    )
    return user_id, student_id, merchant_order_id


def _find_registration_attendance_existing_index(
    *,
    user_id: str,
    student_id: str,
    merchant_order_id: str,
    existing_user_id_rows: dict[str, int],
    existing_student_id_rows: dict[str, int],
    existing_merchant_order_id_rows: dict[str, int],
) -> int | None:
    existing_index = existing_user_id_rows.get(user_id) if user_id else None
    if existing_index is None and student_id:
        existing_index = existing_student_id_rows.get(student_id)
    if existing_index is None and merchant_order_id:
        existing_index = existing_merchant_order_id_rows.get(merchant_order_id)
    return existing_index


def _registration_row_has_identity_payload(row: list[Any], columns: list[str]) -> bool:
    """Return whether a registration row contains real learner/source data.

    Order fields alone are not enough to make a row active: blank template rows
    can accidentally retain merchant order ids or amounts. Those rows must not
    be sent through order matching or attendance synchronization.
    """

    indexes = {column: index for index, column in enumerate(columns)}
    identity_columns = (
        "序号",
        "提交时间",
        "姓名",
        "微信昵称",
        "手机号",
        "错误手机号",
        "用户ID",
        NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN,
    )
    for column in identity_columns:
        index = indexes.get(column)
        if index is not None and index < len(row) and _normalize_sheet_text(row[index]):
            return True
    return False


def _format_registration_attendance_submitted_at(value: Any) -> str:
    parsed = _parse_registration_submitted_at_datetime(value)
    if parsed is None:
        return _normalize_sheet_text(value)
    if parsed.hour or parsed.minute or parsed.second:
        return parsed.strftime("%Y-%m-%d %H:%M")
    return parsed.strftime("%Y-%m-%d")


def _remove_empty_attendance_identity_rows(document_json: dict[str, Any]) -> tuple[dict[str, Any], int]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    rows = [
        _normalize_sheet_row(row, len(columns))
        for row in _extract_document_rows(normalized)
    ]
    if not rows:
        return normalized, 0
    next_rows: list[list[Any]] = []
    removed_count = 0
    for row in rows:
        if not _is_archived_attendance_row(row, columns) and not _attendance_row_has_identity_payload(row, columns):
            removed_count += 1
            continue
        next_rows.append(row)
    if removed_count <= 0:
        return normalized, 0
    return _replace_document_data_rows(normalized, next_rows), removed_count


def _attendance_group_sequence_sort_key(
    row: list[Any],
    columns: list[str],
    source_index: int,
) -> tuple[Any, ...]:
    student_id_index = _get_column_index(columns, "学号")
    student_id = row[student_id_index] if student_id_index >= 0 else ""
    parsed = _parse_registration_group_sequence(student_id)
    group_index = _get_column_index(columns, "分组")
    group = _normalize_sheet_text(row[group_index]) if group_index >= 0 else ""
    # 明确分组优先；普通数字学号也按组内自然顺序排列。
    if group or parsed is not None:
        group_value = (_parse_registration_group_number(group) or group) if group else str(parsed[0])
        member_value = str(parsed[1]) if parsed is not None else _normalize_sheet_text(student_id)
        # 中心1组与旁听1组是不同班别，不能只提取数字后交错排序。
        group_family = re.sub(r"[\d\s_\-组第]", "", group)
        return 0, _natural_sort_key(group_family), _natural_sort_key(group_value), _natural_sort_key(member_value), source_index
    return 1, source_index


def _order_attendance_rows_by_group_sequence(document_json: dict[str, Any]) -> tuple[dict[str, Any], int]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    if _is_attendance_tracking_sheet(columns):
        return normalized, 0
    if _get_column_index(columns, "学号") < 0:
        return normalized, 0

    rows = [
        _normalize_sheet_row(row, len(columns))
        for row in _extract_document_rows(normalized)
    ]
    if not rows:
        return normalized, 0
    group_index = _get_column_index(columns, "分组")
    if not any(
        (group_index >= 0 and _normalize_sheet_text(row[group_index]))
        or _parse_registration_group_sequence(row[_get_column_index(columns, "学号")]) is not None
        for row in rows
    ):
        return normalized, 0

    ordered_source_indexes = sorted(
        range(len(rows)),
        key=lambda index: _attendance_group_sequence_sort_key(rows[index], columns, index),
    )
    if ordered_source_indexes == list(range(len(rows))):
        return normalized, 0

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
    next_document = _replace_document_data_rows({
        **normalized,
        "columns": columns,
    }, next_rows)
    row_ids = normalized.get("row_ids")
    if isinstance(row_ids, list) and len(row_ids) == len(rows):
        next_document["row_ids"] = [row_ids[source_index] for source_index in ordered_source_indexes]
    elif isinstance(row_ids, list) and len(row_ids) == len(rows) + _normalize_document_data_start_row(normalized):
        offset = _normalize_document_data_start_row(normalized)
        next_document["row_ids"] = [
            *row_ids[:offset],
            *(row_ids[offset + source_index] for source_index in ordered_source_indexes),
        ]
    if isinstance(normalized.get("cell_meta"), dict):
        next_document["cell_meta"] = _remap_cell_meta_rows(
            normalized.get("cell_meta"),
            row_index_map,
            row_offset=_normalize_document_data_start_row(normalized),
        )
    next_document = _remap_document_entity_data_rows(
        next_document,
        normalized,
        row_index_map=row_index_map,
        data_row_count=len(rows),
    )
    return next_document, 1


def _is_refunded_registration_row(row: list[Any], columns: list[str]) -> bool:
    remark_index = _get_column_index(columns, "备注")
    if remark_index < 0:
        return False
    remark = _normalize_sheet_text(row[remark_index])
    if not remark:
        return False
    return bool(
        re.search(
            r"(?:退\s*课|已\s*退\s*(?:费|款)|退款\s*成功|退费\s*完成|退款\s*完成)",
            remark,
        )
    )


def _remove_withdrawn_registration_rows_from_attendance(
    registration_rows: list[list[Any]],
    registration_columns: list[str],
    attendance_document: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    excluded_user_ids: set[str] = set()
    excluded_student_ids: set[str] = set()
    excluded_merchant_order_ids: set[str] = set()
    active_user_ids: set[str] = set()
    active_student_ids: set[str] = set()
    active_merchant_order_ids: set[str] = set()
    for row in registration_rows:
        user_id, student_id, merchant_order_id = _registration_attendance_row_identity(row, registration_columns)
        if _is_refunded_registration_row(row, registration_columns):
            if user_id:
                excluded_user_ids.add(user_id)
            if student_id:
                excluded_student_ids.add(student_id)
            if merchant_order_id:
                excluded_merchant_order_ids.add(merchant_order_id)
        else:
            if user_id:
                active_user_ids.add(user_id)
            if student_id:
                active_student_ids.add(student_id)
            if merchant_order_id:
                active_merchant_order_ids.add(merchant_order_id)

    columns = _normalize_document_columns(attendance_document)
    reconcile_fixed_course_roster = (
        not _is_attendance_tracking_sheet(columns)
        and _get_column_index(columns, "分组") >= 0
        and _get_column_index(columns, "学号") >= 0
    )
    if (
        not reconcile_fixed_course_roster
        and not excluded_user_ids
        and not excluded_student_ids
        and not excluded_merchant_order_ids
    ):
        return attendance_document, 0

    rows = [
        _normalize_sheet_row(row, len(columns))
        for row in _extract_document_rows(attendance_document)
    ]
    deleted_indexes: set[int] = set()
    for row_index, row in enumerate(rows):
        user_id, student_id, merchant_order_id = _registration_attendance_row_identity(row, columns)
        is_withdrawn = (
            (user_id and user_id in excluded_user_ids)
            or (student_id and student_id in excluded_student_ids)
            or (merchant_order_id and merchant_order_id in excluded_merchant_order_ids)
        )
        is_current_registration = (
            (user_id and user_id in active_user_ids)
            or (student_id and student_id in active_student_ids)
            or (merchant_order_id and merchant_order_id in active_merchant_order_ids)
        )
        if is_withdrawn or (reconcile_fixed_course_roster and not is_current_registration):
            deleted_indexes.add(row_index)

    if not deleted_indexes:
        return attendance_document, 0

    next_document = _replace_document_data_rows(
        attendance_document,
        [row for row_index, row in enumerate(rows) if row_index not in deleted_indexes],
    )
    data_start_row = _normalize_document_data_start_row(attendance_document)
    next_cell_meta = attendance_document.get("cell_meta")
    next_merged_cells = attendance_document.get("merged_cells")
    for row_index in sorted(deleted_indexes, reverse=True):
        if isinstance(next_cell_meta, dict):
            next_cell_meta = _shift_cell_meta_rows_for_delete(
                next_cell_meta,
                row_index,
                row_offset=data_start_row,
            )
        if isinstance(next_merged_cells, list):
            next_merged_cells = _shift_merged_cell_rows_for_delete(
                next_merged_cells,
                row_index,
                row_offset=data_start_row,
            )
    if isinstance(next_cell_meta, dict):
        next_document["cell_meta"] = next_cell_meta
    if isinstance(next_merged_cells, list):
        next_document["merged_cells"] = next_merged_cells
    row_ids = attendance_document.get("row_ids")
    if isinstance(row_ids, list):
        next_document["row_ids"] = [
            row_id for row_index, row_id in enumerate(row_ids) if row_index not in deleted_indexes
        ]
    next_document = _delete_document_entity_data_rows(next_document, deleted_indexes)
    return next_document, len(deleted_indexes)


def _get_attendance_append_insert_index(rows: list[list[Any]], columns: list[str]) -> int:
    for index, row in enumerate(rows):
        if _is_archived_attendance_row(row, columns):
            return index
    return len(rows)


def _find_attendance_row_template_index(
    rows: list[list[Any]],
    columns: list[str],
    target_index: int,
) -> int | None:
    before_limit = max(0, min(target_index, len(rows)))
    for index in range(before_limit - 1, -1, -1):
        if not _is_archived_attendance_row(rows[index], columns):
            return index
    for index, row in enumerate(rows):
        if index == target_index:
            continue
        if not _is_archived_attendance_row(row, columns):
            return index
    return None


def _build_attendance_row_from_template(
    attendance_columns: list[str],
    *,
    template_row: list[Any] | None = None,
    template_row_index: int | None = None,
    target_row_index: int | None = None,
) -> list[Any]:
    next_row = [""] * len(attendance_columns)
    if template_row is None:
        for index, header in enumerate(attendance_columns):
            if header in NOTE_SHEET_ATTENDANCE_INITIAL_ZERO_COLUMNS:
                next_row[index] = "0"
        return next_row

    normalized_template = _normalize_sheet_row(template_row, len(attendance_columns))
    row_delta = (
        target_row_index - template_row_index
        if template_row_index is not None and target_row_index is not None
        else 0
    )
    for index, header in enumerate(attendance_columns):
        template_value = normalized_template[index]
        if _is_formula_expression(template_value):
            next_row[index] = _shift_formula_value_references(template_value, row_delta=row_delta)
        elif header in NOTE_SHEET_ATTENDANCE_INITIAL_ZERO_COLUMNS:
            next_row[index] = "0"
    return next_row


def _build_attendance_row_from_registration(
    registration_row: list[Any],
    registration_columns: list[str],
    attendance_columns: list[str],
    *,
    template_row: list[Any] | None = None,
    template_row_index: int | None = None,
    target_row_index: int | None = None,
) -> list[Any]:
    source = dict(zip(registration_columns, _normalize_sheet_row(registration_row, len(registration_columns))))

    def source_value(*headers: str) -> str:
        for header in headers:
            text = _normalize_sheet_text(source.get(header))
            if text:
                return text
        return ""

    def source_order_amount() -> str:
        merchant_order = _strip_legacy_text_prefix(source_value("商户订单号"))
        amount = _parse_number_sort_value(source.get("订单金额"))
        if merchant_order and amount is not None and amount > 0:
            return _format_registration_match_cell(amount)
        return "0"

    submitted_at = _format_registration_attendance_submitted_at(source.get(NOTE_SHEET_REGISTRATION_SUBMITTED_AT_COLUMN))
    next_row = _build_attendance_row_from_template(
        attendance_columns,
        template_row=template_row,
        template_row_index=template_row_index,
        target_row_index=target_row_index,
    )
    for index, header in enumerate(attendance_columns):
        if header == "报名日期":
            next_row[index] = submitted_at
        elif header == "学号":
            next_row[index] = source_value(NOTE_SHEET_REGISTRATION_SEQUENCE_COLUMN)
        elif header in {"分组", "组号"}:
            next_row[index] = source_value(NOTE_SHEET_REGISTRATION_GROUP_COLUMN)
        elif header == "姓名":
            next_row[index] = source_value("姓名")
        elif header in {"昵称", "微信昵称"}:
            next_row[index] = source_value("微信昵称", "昵称")
        elif header == "手机号":
            next_row[index] = source_value("手机号")
        elif header == "微信支付订单号":
            next_row[index] = source_value("微信支付订单号")
        elif header == "商户订单号":
            next_row[index] = source_value("商户订单号")
        elif header == "订单日期":
            next_row[index] = source_value("订单日期")
        elif header == "订单金额":
            next_row[index] = source_order_amount()
        elif header == "已返款" and not _is_formula_expression(next_row[index]):
            next_row[index] = source_value("已返款") or "0"
        elif header == "用户ID":
            next_row[index] = source_value("用户ID")
        elif header == NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN:
            next_row[index] = source_value(NOTE_SHEET_REGISTRATION_LINKED_USER_ID_COLUMN)
        elif header == "匹配得分":
            next_row[index] = source_value("匹配得分")
        elif header == "规则版本":
            next_row[index] = "当前规则"
        elif header == NOTE_SHEET_REGISTRATION_TRACKING_STATUS_COLUMN:
            next_row[index] = "追踪中"
        elif header == NOTE_SHEET_REGISTRATION_TRACKING_GROUP_COLUMN:
            next_row[index] = source_value(NOTE_SHEET_REGISTRATION_GROUP_COLUMN)
    return next_row


def _merge_attendance_registration_defaults(
    current_row: list[Any],
    candidate_row: list[Any],
    attendance_columns: list[str],
) -> tuple[list[Any], bool]:
    next_row = _normalize_sheet_row(current_row, len(attendance_columns))
    candidate = _normalize_sheet_row(candidate_row, len(attendance_columns))
    changed = False
    for index, header in enumerate(attendance_columns):
        candidate_value = candidate[index]
        if _normalize_sheet_text(candidate_value) == "":
            continue
        current_value = next_row[index]
        current_text = _normalize_sheet_text(current_value)
        should_fill = False
        if _is_formula_expression(candidate_value):
            should_fill = not current_text or not _is_formula_expression(current_value)
        elif header == "已返款":
            candidate_amount = _parse_number_sort_value(candidate_value)
            current_amount = _parse_number_sort_value(current_value)
            should_fill = candidate_amount is not None and (
                current_amount is None or abs(candidate_amount - current_amount) > 1e-9
            )
        elif header in NOTE_SHEET_ATTENDANCE_INITIAL_ZERO_COLUMNS:
            should_fill = not current_text
        elif header == "报名日期":
            candidate_datetime = _parse_registration_submitted_at_datetime(candidate_value)
            should_fill = candidate_datetime is not None and (
                not current_text
                or _parse_registration_submitted_at_datetime(current_value) is None
                or _format_registration_attendance_submitted_at(current_value) != current_text
            )
        elif header == "订单金额":
            candidate_amount = _parse_number_sort_value(candidate_value)
            current_amount = _parse_number_sort_value(current_value)
            if candidate_amount is not None:
                should_fill = (
                    not current_text
                    or current_amount is None
                    or abs(candidate_amount - current_amount) > 1e-9
                )
        elif header in NOTE_SHEET_ATTENDANCE_SOURCE_OVERLAY_COLUMNS:
            should_fill = (
                not current_text
                or (
                    header in NOTE_SHEET_ATTENDANCE_REGISTRATION_AUTHORITATIVE_COLUMNS
                    and current_value != candidate_value
                )
            )
        if should_fill and current_value != candidate_value:
            next_row[index] = candidate_value
            changed = True
    return next_row, changed


def _attendance_progress_style_start_column(columns: list[str]) -> int:
    candidate_indexes = [
        index
        for header in ("打卡数", "共学打卡", "共修打卡")
        for index in [_get_column_index(columns, header)]
        if index >= 0
    ]
    if candidate_indexes:
        return min(candidate_indexes)

    current_refund_index = _get_column_index(columns, "当前应返款")
    if current_refund_index >= 0:
        return min(current_refund_index + 1, len(columns))
    return len(columns)


def _attendance_cell_meta_template_column_limit(columns: list[str]) -> int:
    return _attendance_progress_style_start_column(columns)


def _attendance_group_identity_end_column_index(columns: list[str]) -> int:
    for header in NOTE_SHEET_ATTENDANCE_GROUP_IDENTITY_END_COLUMNS:
        index = _get_column_index(columns, header)
        if index >= 0:
            return index
    return -1


def _attendance_group_background_key(row: list[Any], columns: list[str]) -> str:
    group_index = _get_column_index(columns, NOTE_SHEET_REGISTRATION_GROUP_COLUMN)
    group_number = _parse_registration_group_number(row[group_index] if group_index >= 0 else "")
    if group_number:
        return group_number

    student_id_index = _get_column_index(columns, "学号")
    parsed_sequence = _parse_registration_group_sequence(row[student_id_index] if student_id_index >= 0 else "")
    if parsed_sequence is not None:
        return parsed_sequence[0]

    return _normalize_sheet_text(row[group_index] if group_index >= 0 else "")


def _attendance_group_color_for_key(group_key: str, color_by_group: dict[str, str]) -> str:
    if group_key not in color_by_group:
        palette = NOTE_SHEET_ATTENDANCE_GROUP_IDENTITY_BACKGROUND_COLORS
        color_by_group[group_key] = palette[len(color_by_group) % len(palette)]
    return color_by_group[group_key]


def _set_cell_meta_background(
    cell_meta: dict[str, Any],
    *,
    document_row: int,
    column_index: int,
    color: str,
) -> bool:
    key = f"{document_row}:{column_index}"
    previous_meta = cell_meta.get(key)
    next_meta = dict(previous_meta) if isinstance(previous_meta, dict) else {}
    style = dict(next_meta.get("style")) if isinstance(next_meta.get("style"), dict) else {}
    previous_color = style.get("background_color")
    style["background_color"] = color
    next_meta["style"] = style
    cell_meta[key] = next_meta
    return previous_color != color


def _set_entity_cell_background(
    document_json: dict[str, Any],
    *,
    document_row: int,
    column_index: int,
    color: str,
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
    style = dict(next_cell.get("style")) if isinstance(next_cell.get("style"), dict) else {}
    previous_color = style.get("background_color")
    style["background_color"] = color
    next_cell["style"] = style
    row_cells[column_id] = next_cell
    entity_cells[row_id] = row_cells
    document_json["entity_cells"] = entity_cells
    return previous_color != color


def _apply_attendance_group_identity_backgrounds(
    document_json: dict[str, Any],
    rows: list[list[Any]],
    columns: list[str],
) -> tuple[dict[str, Any], int]:
    end_column_index = _attendance_group_identity_end_column_index(columns)
    if end_column_index < 0:
        return document_json, 0

    next_document = dict(document_json)
    cell_meta = dict(next_document.get("cell_meta")) if isinstance(next_document.get("cell_meta"), dict) else {}
    row_offset = _normalize_document_data_start_row(next_document) if _extract_document_grid_rows(next_document) else 0
    changed_rows: set[int] = set()
    color_by_group: dict[str, str] = {}
    for row_index, row in enumerate(rows):
        normalized_row = _normalize_sheet_row(row, len(columns))
        if _is_archived_attendance_row(normalized_row, columns):
            continue
        group_key = _attendance_group_background_key(normalized_row, columns)
        if not group_key:
            continue
        color = _attendance_group_color_for_key(group_key, color_by_group)
        document_row = row_offset + row_index
        for column_index in range(0, min(end_column_index + 1, len(columns))):
            legacy_changed = _set_cell_meta_background(
                cell_meta,
                document_row=document_row,
                column_index=column_index,
                color=color,
            )
            entity_changed = _set_entity_cell_background(
                next_document,
                document_row=document_row,
                column_index=column_index,
                color=color,
            )
            if legacy_changed or entity_changed:
                changed_rows.add(row_index)

    next_document["cell_meta"] = cell_meta
    return next_document, len(changed_rows)


def _attendance_progress_style_column_range(columns: list[str]) -> tuple[int, int]:
    start_index = _attendance_progress_style_start_column(columns)
    if start_index >= len(columns):
        return len(columns), len(columns)
    end_index = len(columns)
    for column_index in range(start_index + 1, len(columns)):
        if columns[column_index] in NOTE_SHEET_ATTENDANCE_TRAILING_META_COLUMNS:
            end_index = column_index
            break
    return start_index, end_index


def _cell_meta_has_style(meta: Any) -> bool:
    return isinstance(meta, dict) and isinstance(meta.get("style"), dict) and bool(meta.get("style"))


def _cell_meta_has_archived_attendance_style(meta: Any) -> bool:
    if not isinstance(meta, dict):
        return False
    style = meta.get("style")
    if not isinstance(style, dict):
        return False
    background_color = _normalize_sheet_text(style.get("background_color")).upper()
    text_color = _normalize_sheet_text(style.get("text_color")).upper()
    return background_color == "#F2F2F2" and text_color == "#6B7280"


def _attendance_row_has_archived_cell_meta(
    cell_meta: Any,
    *,
    document_row: int,
    column_limit: int,
) -> bool:
    if not isinstance(cell_meta, dict):
        return False
    for column_index in range(max(column_limit, 0)):
        if _cell_meta_has_archived_attendance_style(cell_meta.get(f"{document_row}:{column_index}")):
            return True
    return False


def _attendance_row_has_empty_progress_cell_meta(
    row: list[Any],
    cell_meta: Any,
    *,
    document_row: int,
    start_column: int,
    end_column: int,
) -> bool:
    if not isinstance(cell_meta, dict) or start_column >= end_column:
        return False
    if any(_normalize_sheet_text(row[column_index]) for column_index in range(start_column, min(end_column, len(row)))):
        return False
    for column_index in range(start_column, end_column):
        if _cell_meta_has_style(cell_meta.get(f"{document_row}:{column_index}")):
            return True
    return False


def _apply_attendance_template_cell_meta(
    cell_meta: Any,
    *,
    template_document_row: int | None,
    target_document_row: int,
    column_limit: int,
) -> dict[str, Any]:
    if not isinstance(cell_meta, dict):
        return {}
    next_meta: dict[str, Any] = {}
    for key, meta in cell_meta.items():
        parsed = _parse_cell_meta_key(key)
        if parsed is None:
            next_meta[str(key)] = meta
            continue
        row_index, _column_index = parsed
        if row_index != target_document_row:
            next_meta[str(key)] = meta

    if template_document_row is None:
        return next_meta
    for column_index in range(max(column_limit, 0)):
        meta = cell_meta.get(f"{template_document_row}:{column_index}")
        if meta is not None:
            next_meta[f"{target_document_row}:{column_index}"] = deepcopy(meta)
    return next_meta


def _entity_cell_has_archived_attendance_style(cells: Any, column_id: str) -> bool:
    if not isinstance(cells, dict) or not column_id:
        return False
    return _cell_meta_has_archived_attendance_style(cells.get(column_id))


def _attendance_row_has_archived_entity_cell_meta(
    document_json: dict[str, Any],
    *,
    document_row: int,
    column_limit: int,
) -> bool:
    entity_rows = _extract_document_entity_rows(document_json)
    entity_columns = _extract_document_entity_columns(document_json)
    if document_row < 0 or document_row >= len(entity_rows):
        return False
    row_id = _get_document_entity_row_id(entity_rows[document_row])
    row_cells = _extract_document_entity_cells(document_json).get(row_id)
    if not isinstance(row_cells, dict):
        return False
    for column_index in range(min(max(column_limit, 0), len(entity_columns))):
        column_id = _get_document_entity_column_id(entity_columns[column_index])
        if _entity_cell_has_archived_attendance_style(row_cells, column_id):
            return True
    return False


def _attendance_row_has_empty_progress_entity_cell_meta(
    row: list[Any],
    document_json: dict[str, Any],
    *,
    document_row: int,
    start_column: int,
    end_column: int,
) -> bool:
    if start_column >= end_column:
        return False
    if any(_normalize_sheet_text(row[column_index]) for column_index in range(start_column, min(end_column, len(row)))):
        return False

    entity_rows = _extract_document_entity_rows(document_json)
    entity_columns = _extract_document_entity_columns(document_json)
    if document_row < 0 or document_row >= len(entity_rows):
        return False
    row_id = _get_document_entity_row_id(entity_rows[document_row])
    row_cells = _extract_document_entity_cells(document_json).get(row_id)
    if not isinstance(row_cells, dict):
        return False
    for column_index in range(start_column, min(end_column, len(entity_columns))):
        column_id = _get_document_entity_column_id(entity_columns[column_index])
        if column_id and _cell_meta_has_style(row_cells.get(column_id)):
            return True
    return False


def _attendance_row_needs_registration_meta_repair(
    row: list[Any],
    document_json: dict[str, Any],
    *,
    document_row: int,
    column_limit: int,
    progress_style_start_column: int,
    progress_style_end_column: int,
) -> bool:
    cell_meta = document_json.get("cell_meta")
    return (
        _attendance_row_has_archived_cell_meta(
            cell_meta,
            document_row=document_row,
            column_limit=column_limit,
        )
        or _attendance_row_has_archived_entity_cell_meta(
            document_json,
            document_row=document_row,
            column_limit=column_limit,
        )
        or _attendance_row_has_empty_progress_cell_meta(
            row,
            cell_meta,
            document_row=document_row,
            start_column=progress_style_start_column,
            end_column=progress_style_end_column,
        )
        or _attendance_row_has_empty_progress_entity_cell_meta(
            row,
            document_json,
            document_row=document_row,
            start_column=progress_style_start_column,
            end_column=progress_style_end_column,
        )
    )


def _remove_attendance_row_entity_cell_styles(
    document_json: dict[str, Any],
    *,
    target_document_row: int,
) -> dict[str, Any]:
    entity_rows = _extract_document_entity_rows(document_json)
    if target_document_row < 0 or target_document_row >= len(entity_rows):
        return document_json
    target_row_id = _get_document_entity_row_id(entity_rows[target_document_row])
    if not target_row_id:
        return document_json
    entity_cells = _extract_document_entity_cells(document_json)
    target_cells = entity_cells.get(target_row_id)
    if not isinstance(target_cells, dict):
        return document_json

    next_target_cells: dict[str, Any] = {}
    changed = False
    for column_id, cell in target_cells.items():
        if not isinstance(cell, dict) or "style" not in cell:
            next_target_cells[column_id] = cell
            continue
        next_cell = dict(cell)
        next_cell.pop("style", None)
        changed = True
        if next_cell:
            next_target_cells[column_id] = next_cell
    if not changed:
        return document_json

    next_document = dict(document_json)
    next_entity_cells = dict(entity_cells)
    if next_target_cells:
        next_entity_cells[target_row_id] = next_target_cells
    else:
        next_entity_cells.pop(target_row_id, None)
    next_document["entity_cells"] = next_entity_cells
    return next_document


def _sync_registration_rows_to_attendance_document(
    registration_json: dict[str, Any],
    attendance_json: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, int]]:
    registration_document = _normalize_document_json(registration_json)
    attendance_document = _normalize_document_json(attendance_json)
    registration_columns = _normalize_document_columns(registration_document)
    attendance_columns = _normalize_document_columns(attendance_document)
    if "用户ID" not in registration_columns:
        return attendance_document, _build_registration_match_summary(error_count=1)

    attendance_document, empty_attendance_rows_removed = _remove_empty_attendance_identity_rows(attendance_document)
    attendance_columns = _normalize_document_columns(attendance_document)
    registration_rows = [
        _normalize_sheet_row(row, len(registration_columns))
        for row in _extract_document_rows(registration_document)
    ]
    attendance_document, withdrawn_attendance_rows_removed = _remove_withdrawn_registration_rows_from_attendance(
        registration_rows,
        registration_columns,
        attendance_document,
    )
    attendance_rows = [
        _normalize_sheet_row(row, len(attendance_columns))
        for row in _extract_document_rows(attendance_document)
    ]
    attendance_document, formula_repaired_count = _normalize_attendance_dual_clockin_refund_formulas(attendance_document)
    attendance_document, managed_formula_repaired_count = _normalize_attendance_managed_refund_formulas(attendance_document)
    formula_repaired_count += managed_formula_repaired_count
    attendance_document, tracking_repaired_count = _order_attendance_rows_by_dynamic_expiration(attendance_document)
    attendance_rows = [
        _normalize_sheet_row(row, len(attendance_columns))
        for row in _extract_document_rows(attendance_document)
    ]
    user_id_index = _get_column_index(attendance_columns, "用户ID")
    student_id_index = _get_column_index(attendance_columns, "学号")
    merchant_order_index = _get_column_index(attendance_columns, "商户订单号")
    existing_user_id_rows = {
        _normalize_sheet_text(row[user_id_index]): index
        for index, row in enumerate(attendance_rows)
        if user_id_index >= 0 and _normalize_sheet_text(row[user_id_index])
    }
    existing_student_id_rows = {
        _normalize_sheet_text(row[student_id_index]): index
        for index, row in enumerate(attendance_rows)
        if student_id_index >= 0 and _normalize_sheet_text(row[student_id_index])
    }
    existing_merchant_order_id_rows = {
        _strip_legacy_text_prefix(row[merchant_order_index]): index
        for index, row in enumerate(attendance_rows)
        if merchant_order_index >= 0 and _strip_legacy_text_prefix(row[merchant_order_index])
    }
    existing_user_ids = set(existing_user_id_rows)
    existing_student_ids = set(existing_student_id_rows)
    existing_merchant_order_ids = set(existing_merchant_order_id_rows)

    skipped_count = 0
    repaired_count = empty_attendance_rows_removed + withdrawn_attendance_rows_removed
    repair_meta_targets: list[tuple[int, int | None]] = []
    pending_registration_rows: list[list[Any]] = []
    cell_meta_row_offset = _normalize_document_data_start_row(attendance_document) if _extract_document_grid_rows(attendance_document) else 0
    cell_meta_column_limit = _attendance_cell_meta_template_column_limit(attendance_columns)
    progress_style_start_column, progress_style_end_column = _attendance_progress_style_column_range(attendance_columns)
    attendance_uses_dynamic_expiration = _is_attendance_tracking_sheet(attendance_columns)
    for row in registration_rows:
        if not _registration_row_has_identity_payload(row, registration_columns):
            skipped_count += 1
            continue
        if attendance_uses_dynamic_expiration and _is_archived_registration_row(row, registration_columns):
            skipped_count += 1
            continue
        if _is_refunded_registration_row(row, registration_columns):
            skipped_count += 1
            continue
        user_id, student_id, merchant_order_id = _registration_attendance_row_identity(row, registration_columns)
        if not user_id and not student_id and not merchant_order_id:
            skipped_count += 1
            continue

        existing_index = _find_registration_attendance_existing_index(
            user_id=user_id,
            student_id=student_id,
            merchant_order_id=merchant_order_id,
            existing_user_id_rows=existing_user_id_rows,
            existing_student_id_rows=existing_student_id_rows,
            existing_merchant_order_id_rows=existing_merchant_order_id_rows,
        )
        if existing_index is not None:
            if 0 <= existing_index < len(attendance_rows) and not _is_archived_attendance_row(
                attendance_rows[existing_index],
                attendance_columns,
            ):
                template_index = _find_attendance_row_template_index(attendance_rows, attendance_columns, existing_index)
                candidate_row = _build_attendance_row_from_registration(
                    row,
                    registration_columns,
                    attendance_columns,
                    template_row=attendance_rows[template_index] if template_index is not None else None,
                    template_row_index=template_index,
                    target_row_index=existing_index,
                )
                repaired_row, changed = _merge_attendance_registration_defaults(
                    attendance_rows[existing_index],
                    candidate_row,
                    attendance_columns,
                )
                needs_meta_repair = _attendance_row_needs_registration_meta_repair(
                    attendance_rows[existing_index],
                    attendance_document,
                    document_row=cell_meta_row_offset + existing_index,
                    column_limit=cell_meta_column_limit,
                    progress_style_start_column=progress_style_start_column,
                    progress_style_end_column=progress_style_end_column,
                )
                if changed:
                    attendance_rows[existing_index] = repaired_row
                if changed or needs_meta_repair:
                    repaired_count += 1
                    repair_meta_targets.append((existing_index, template_index))
            skipped_count += 1
            continue
        if student_id and student_id in existing_student_ids:
            skipped_count += 1
            continue
        if merchant_order_id and merchant_order_id in existing_merchant_order_ids:
            skipped_count += 1
            continue

        pending_registration_rows.append(row)
        pending_row_index = len(attendance_rows) + len(pending_registration_rows) - 1
        if user_id:
            existing_user_ids.add(user_id)
            existing_user_id_rows[user_id] = pending_row_index
        if student_id:
            existing_student_ids.add(student_id)
            existing_student_id_rows[student_id] = pending_row_index
        if merchant_order_id:
            existing_merchant_order_ids.add(merchant_order_id)
            existing_merchant_order_id_rows[merchant_order_id] = pending_row_index

    insert_index = _get_attendance_append_insert_index(attendance_rows, attendance_columns)
    template_index = _find_attendance_row_template_index(attendance_rows, attendance_columns, insert_index)
    inserted_rows = [
        _build_attendance_row_from_registration(
            row,
            registration_columns,
            attendance_columns,
            template_row=attendance_rows[template_index] if template_index is not None else None,
            template_row_index=template_index,
            target_row_index=insert_index + offset,
        )
        for offset, row in enumerate(pending_registration_rows)
    ]

    if not inserted_rows and repaired_count <= 0 and formula_repaired_count <= 0 and tracking_repaired_count <= 0:
        ordered_document, group_sequence_ordered_count = _order_attendance_rows_by_group_sequence(attendance_document)
        ordered_rows = [_normalize_sheet_row(row, len(attendance_columns)) for row in _extract_document_rows(ordered_document)]
        styled_document, group_style_repaired_count = _apply_attendance_group_identity_backgrounds(
            ordered_document,
            ordered_rows,
            attendance_columns,
        )
        if group_style_repaired_count + group_sequence_ordered_count > 0:
            return styled_document, _build_registration_match_summary(
                updated_count=group_style_repaired_count + group_sequence_ordered_count,
                matched_count=group_style_repaired_count + group_sequence_ordered_count,
                skipped_count=skipped_count,
                inserted_count=0,
                repaired_count=group_style_repaired_count + group_sequence_ordered_count,
            )
        return attendance_document, _build_registration_match_summary(skipped_count=skipped_count)

    if inserted_rows:
        formula_row_offset = _get_formula_reference_row_offset(attendance_document)
        existing_rows = _remap_existing_rows_for_insert(
            attendance_rows,
            columns=attendance_columns,
            insert_index=insert_index,
            amount=len(inserted_rows),
            row_index_offset=formula_row_offset,
        )
    else:
        existing_rows = attendance_rows
    next_rows = [
        *existing_rows[:insert_index],
        *inserted_rows,
        *existing_rows[insert_index:],
    ]
    next_document = _replace_document_data_rows(attendance_document, next_rows)
    if inserted_rows:
        existing_row_ids = attendance_document.get("row_ids")
        if isinstance(existing_row_ids, list) and len(existing_row_ids) == len(attendance_rows):
            next_document["row_ids"] = [
                *existing_row_ids[:insert_index],
                *[_new_sheet_row_id() for _ in inserted_rows],
                *existing_row_ids[insert_index:],
            ]
        next_document = _filter_entity_model_for_document_row_prefix(
            next_document,
            max_document_row=_normalize_document_data_start_row(next_document),
        )
    else:
        for target_index, _source_template_index in repair_meta_targets:
            next_document = _remove_attendance_row_entity_cell_styles(
                next_document,
                target_document_row=cell_meta_row_offset + target_index,
            )
    if isinstance(attendance_document.get("cell_meta"), dict):
        row_offset = cell_meta_row_offset
        column_limit = cell_meta_column_limit
        next_cell_meta = attendance_document.get("cell_meta")
        for target_index, source_template_index in repair_meta_targets:
            next_cell_meta = _apply_attendance_template_cell_meta(
                next_cell_meta,
                template_document_row=row_offset + source_template_index if source_template_index is not None else None,
                target_document_row=row_offset + target_index,
                column_limit=column_limit,
            )
        if inserted_rows and insert_index < len(attendance_rows):
            next_cell_meta = _shift_cell_meta_rows_for_insert(
                next_cell_meta,
                insert_index,
                len(inserted_rows),
                row_offset=row_offset,
            )
        for offset in range(len(inserted_rows)):
            target_index = insert_index + offset
            shifted_template_index = template_index
            if shifted_template_index is not None and shifted_template_index >= insert_index:
                shifted_template_index += len(inserted_rows)
            next_cell_meta = _apply_attendance_template_cell_meta(
                next_cell_meta,
                template_document_row=row_offset + shifted_template_index if shifted_template_index is not None else None,
                target_document_row=row_offset + target_index,
                column_limit=column_limit,
            )
        next_document["cell_meta"] = next_cell_meta
    next_document = _repair_attendance_student_id_column_config(next_document)
    next_document = _repair_attendance_group_column_configs(next_document)
    next_document = _repair_attendance_note_row_style(next_document)
    next_document, managed_formula_repaired_count = _normalize_attendance_managed_refund_formulas(next_document)
    if managed_formula_repaired_count:
        next_rows = [
            _normalize_sheet_row(row, len(attendance_columns))
            for row in _extract_document_rows(next_document)
        ]
    next_document, group_sequence_ordered_count = _order_attendance_rows_by_group_sequence(next_document)
    if group_sequence_ordered_count:
        next_rows = [
            _normalize_sheet_row(row, len(attendance_columns))
            for row in _extract_document_rows(next_document)
        ]
    next_document, group_style_repaired_count = _apply_attendance_group_identity_backgrounds(
        next_document,
        next_rows,
        attendance_columns,
    )
    return next_document, _build_registration_match_summary(
        updated_count=len(inserted_rows) + repaired_count + formula_repaired_count + tracking_repaired_count + managed_formula_repaired_count + group_sequence_ordered_count + group_style_repaired_count,
        matched_count=len(inserted_rows) + repaired_count + formula_repaired_count + tracking_repaired_count + managed_formula_repaired_count + group_sequence_ordered_count + group_style_repaired_count,
        skipped_count=skipped_count,
        inserted_count=len(inserted_rows),
        repaired_count=repaired_count + formula_repaired_count + tracking_repaired_count + managed_formula_repaired_count + group_sequence_ordered_count + group_style_repaired_count,
    )


def _set_header_grid_cell_inline_link(
    document_json: dict[str, Any],
    *,
    row_index: int,
    column_index: int,
    text: str,
    url: str,
    style: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], bool]:
    columns = _normalize_document_columns(document_json)
    if row_index < 0 or column_index < 0 or column_index >= len(columns):
        return document_json, False

    next_document = deepcopy(document_json)
    grid_rows = _extract_document_grid_rows(next_document)
    if row_index >= len(grid_rows):
        return next_document, False

    changed = False
    next_grid_rows = [list(row) if isinstance(row, list) else [] for row in grid_rows]
    target_row = _normalize_sheet_row(next_grid_rows[row_index], len(columns))
    source_grid_cell = target_row[column_index]
    linked_cell = _with_inline_cell_link(text, url)
    link_style = style or NOTE_SHEET_INLINE_LINK_STYLE
    if isinstance(linked_cell, dict):
        source_style = source_grid_cell.get("style") if isinstance(source_grid_cell, dict) else None
        linked_cell["style"] = {
            **(source_style if isinstance(source_style, dict) else {}),
            **link_style,
        }
    if target_row[column_index] != linked_cell:
        target_row[column_index] = linked_cell
        next_grid_rows[row_index] = target_row
        next_document = dict(next_document)
        next_document["grid_rows"] = next_grid_rows
        changed = True

    entity_rows = _extract_document_entity_rows(next_document)
    entity_columns = _extract_document_entity_columns(next_document)
    entity_cells = _extract_document_entity_cells(next_document)
    if (
        entity_rows
        and entity_columns
        and row_index < len(entity_rows)
        and column_index < len(entity_columns)
    ):
        row_id = _get_document_entity_row_id(entity_rows[row_index])
        column_id = _get_document_entity_column_id(entity_columns[column_index])
        if row_id and column_id:
            next_entity_cells = dict(entity_cells)
            row_cells = dict(next_entity_cells.get(row_id) or {})
            source_entry = row_cells.get(column_id)
            next_entry = dict(source_entry) if isinstance(source_entry, dict) else {}
            next_entry["value"] = text
            next_entry["link"] = {"url": url}
            source_style = next_entry.get("style")
            next_entry["style"] = {
                **(source_style if isinstance(source_style, dict) else {}),
                **link_style,
            }
            if next_entry != source_entry:
                row_cells[column_id] = next_entry
                next_entity_cells[row_id] = row_cells
                next_document = dict(next_document)
                next_document["entity_cells"] = next_entity_cells
                changed = True

    return next_document, changed


def _normalize_attendance_feedback_link(document_json: dict[str, Any]) -> dict[str, Any]:
    next_document = deepcopy(document_json)
    columns = _normalize_document_columns(next_document)
    total_refund_index = _get_column_index(columns, "总应返款")
    config_row_index = _normalize_document_data_start_row(next_document) - 1
    field_row_index = int(next_document.get("field_row_index") or 0)
    if total_refund_index < 0 or config_row_index < 0 or config_row_index <= field_row_index:
        return next_document

    next_document, changed = _set_header_grid_cell_inline_link(
        next_document,
        row_index=config_row_index,
        column_index=total_refund_index,
        text=NOTE_SHEET_ATTENDANCE_FEEDBACK_TEXT,
        url=NOTE_SHEET_ATTENDANCE_FEEDBACK_URL,
    )
    return next_document if changed else document_json
