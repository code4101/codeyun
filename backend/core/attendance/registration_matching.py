"""Registration matching application service and background job execution.

The independent attendance client owns atomic document replacement; legacy sheets
retain their existing incremental commits. Business run state belongs to sheet_job_state.
Local Job owns queueing and execution lifecycle, and the browser provider owns its dispatch."""
from __future__ import annotations

import contextlib
import os
import re
import time
from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
from backend.core.attendance.registration_rows import (
    _build_registration_match_summary,
    _registration_row_has_identity_payload,
    _sync_registration_rows_to_attendance_document,
)
from backend.core.attendance.sheet_binding import _bind_independent_attendance_document
from backend.core.attendance.sheet_browser import (
    _lookup_registration_orders_with_attendance_browser,
    _lookup_registration_users_with_attendance_browser,
)
from backend.core.attendance.sheet_job_state import (
    NOTE_SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE,
    NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH,
    NOTE_SHEET_CELL_ACTION_REGISTRATION_USER_MATCH,
    finish_registration_match_run as _finish_registration_match_run,
    is_registration_match_run_current as _is_registration_match_run_current,
    update_registration_match_run as _update_registration_match_run,
)
from backend.core.attendance.sheet_normalization import (
    _format_registration_match_cell,
    _parse_number_sort_value,
)
from backend.core.notes.sheet_access import (
    _get_note_sheet_or_404,
    _get_sheet_by_numeric_id_or_404,
    _get_workbooks_for_sheet,
    _require_sheet_numeric_id,
    _resolve_sheet_resource_access,
)
from backend.core.notes.sheet_defined_names import _get_effective_defined_name_literal
from backend.core.notes.sheet_document import (
    _append_document_extra_columns_for_excel_import,
    _find_column_index,
    _normalize_document_json,
    _normalize_sheet_row,
    _normalize_sheet_text,
    _strip_legacy_text_prefix,
    extract_document_rows as _extract_document_rows,
    normalize_document_columns as _normalize_document_columns,
    replace_document_data_rows as _replace_document_data_rows,
)
from backend.core.notes.sheet_events import _broadcast_sheet_resource_update
from backend.core.notes.sheet_serialization import (
    NoteSheetDetailResponse,
    _serialize_note_sheet_action_detail,
)
from backend.core.resources.sheet_refs import (
    load_sheets_by_refs,
    workbook_ref_aliases,
)
from backend.db import engine
from backend.models import (
    SheetDocument,
    User,
    WorkbookDocument,
    WorkbookSheetLink,
)
from datetime import (
    date,
    timedelta,
)
from fastapi import HTTPException
from pydantic import BaseModel
from sqlmodel import (
    Session,
    select,
)
from typing import Any

ensure_attendance_engine_importable()
from xlsln.kq5034.engine.monthly_template_rules import NOTE_SHEET_REGISTRATION_ORDER_REQUIRED_COLUMNS


NOTE_SHEET_REGISTRATION_ORDER_OPTIONAL_COLUMNS = ["已返款"]


NOTE_SHEET_REGISTRATION_ORDER_ACTION_OPTIONAL_COLUMNS = [*NOTE_SHEET_REGISTRATION_ORDER_OPTIONAL_COLUMNS, "备注"]


NOTE_SHEET_REGISTRATION_ORDER_COLUMNS = [
    *NOTE_SHEET_REGISTRATION_ORDER_REQUIRED_COLUMNS,
    *NOTE_SHEET_REGISTRATION_ORDER_OPTIONAL_COLUMNS,
]


NOTE_SHEET_REGISTRATION_USER_LOOKUP_COLUMNS = ["姓名", "微信昵称", "手机号", "错误手机号", "用户ID", "匹配得分"]


NOTE_SHEET_REGISTRATION_DEFAULT_SHOP_ID = 1


NOTE_SHEET_REGISTRATION_ORDER_LOOKUP_MODE = os.environ.get("CODEYUN_NOTE_SHEET_ORDER_LOOKUP_MODE", "db_only")


class NoteSheetRegistrationMatchResponse(BaseModel):
    sheet: NoteSheetDetailResponse
    action: str
    updated_count: int = 0
    skipped_count: int = 0
    error_count: int = 0
    warning_count: int = 0
    message: str = ""


def _load_attendance_order_lookup_provider():
    try:
        from backend.core.attendance.master_data import lookup_payment_order

        return lookup_payment_order
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"无法加载订单匹配工具：{exc}") from exc


def _load_attendance_user_lookup_provider():
    try:
        from backend.core.attendance.master_data import lookup_registration_user

        return lookup_registration_user
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"无法加载用户匹配工具：{exc}") from exc


def _is_valid_registration_user_id(value: Any) -> bool:
    """Return whether a registration identity is a Xiaoe user id.

    Questionnaire response numbers and other imported source identifiers must
    not block the standard user matching action merely because the cell is
    non-empty.
    """

    return _strip_legacy_text_prefix(_normalize_sheet_text(value)).startswith("u_")


def _find_required_registration_column_indexes(columns: list[str], required_columns: list[str]) -> dict[str, int]:
    indexes: dict[str, int] = {}
    missing: list[str] = []
    for header in required_columns:
        index = _find_column_index(columns, header)
        if index is None:
            missing.append(header)
        else:
            indexes[header] = index
    if missing:
        raise HTTPException(status_code=400, detail=f"报名表缺少字段：{', '.join(missing)}")
    return indexes


def _find_registration_column_indexes(
    columns: list[str],
    required_columns: list[str],
    *,
    optional_columns: list[str] | tuple[str, ...] = (),
) -> dict[str, int]:
    indexes = _find_required_registration_column_indexes(columns, required_columns)
    for header in optional_columns:
        index = _find_column_index(columns, header)
        if index is not None:
            indexes[header] = index
    return indexes


def _normalize_registration_order_lookup_mode() -> str:
    value = str(NOTE_SHEET_REGISTRATION_ORDER_LOOKUP_MODE or "").strip().lower()
    return value if value in {"hybrid", "db_only", "browser_only"} else "db_only"


def _format_registration_match_clause(
    label: str,
    action: str,
    summary: dict[str, int],
    *,
    zero_text: str,
    unmatched_text: str,
) -> str:
    target_count = int(summary.get("target_count") or 0)
    matched_count = int(summary.get("matched_count") or 0)
    updated_count = int(summary.get("updated_count") or 0)
    if target_count <= 0:
        return f"{label}：{zero_text}"

    details: list[str] = []
    unmatched_count = int(summary.get("unmatched_count") or 0)
    error_count = int(summary.get("error_count") or 0)
    if unmatched_count:
        details.append(f"{unmatched_count} 条{unmatched_text}")
    if error_count:
        details.append(f"{error_count} 条异常")
    suffix = f"（{'，'.join(details)}）" if details else ""
    if matched_count:
        return f"{label}：{action} {matched_count}/{target_count}{suffix}"
    return f"{label}：{action} 0/{target_count}，更新 {updated_count} 行{suffix}"


def _format_registration_order_match_message(summary: dict[str, int]) -> str:
    return _format_registration_match_clause(
        "订单匹配",
        "补全",
        summary,
        zero_text="没有待补全订单",
        unmatched_text="本地订单库未命中",
    )


def _format_registration_user_match_message(summary: dict[str, int]) -> str:
    return _format_registration_match_clause(
        "用户匹配",
        "命中",
        summary,
        zero_text="没有待匹配用户",
        unmatched_text="未命中用户",
    )


def _format_registration_attendance_sync_message(summary: dict[str, int]) -> str:
    updated_count = int(summary.get("updated_count") or 0)
    inserted_count = int(summary.get("inserted_count") if "inserted_count" in summary else updated_count)
    repaired_count = int(summary.get("repaired_count") or 0)
    skipped_count = int(summary.get("skipped_count") or 0)
    error_count = int(summary.get("error_count") or 0)
    details: list[str] = []
    if skipped_count:
        details.append(f"{skipped_count} 条已存在或缺少用户ID")
    if error_count:
        details.append(f"{error_count} 条异常")
    suffix = f"（{'，'.join(details)}）" if details else ""
    if repaired_count:
        return f"考勤同步：新增 {inserted_count} 行，修复 {repaired_count} 行{suffix}"
    return f"考勤新增 {inserted_count} 行{suffix}"


def _format_registration_composite_update_message(
    order_summary: dict[str, int],
    user_summary: dict[str, int],
    attendance_summary: dict[str, int],
) -> str:
    return "综合更新完成：" + "；".join([
        _format_registration_order_match_message(order_summary),
        _format_registration_user_match_message(user_summary),
        _format_registration_attendance_sync_message(attendance_summary),
    ])


def _order_info_has_fill_values(order_info: Any, fill_columns: list[str] | None = None) -> bool:
    if not isinstance(order_info, dict):
        return False
    return any(
        _normalize_sheet_text(order_info.get(column))
        for column in (fill_columns or NOTE_SHEET_REGISTRATION_ORDER_COLUMNS[1:])
    )


def _derive_registration_order_month(order_id: Any) -> str:
    normalized = _strip_legacy_text_prefix(order_id)
    if not normalized:
        return ""
    merchant_timestamp_match = re.search(r"\bMA(20\d{2})(\d{2})(\d{2})", normalized, re.I)
    if merchant_timestamp_match:
        year = int(merchant_timestamp_match.group(1))
        month = int(merchant_timestamp_match.group(2))
        day = int(merchant_timestamp_match.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            with contextlib.suppress(ValueError):
                candidate = date(year, month, day)
                if date(2010, 1, 1) <= candidate <= date.today() + timedelta(days=1):
                    return candidate.strftime("%Y%m%d")

    def parse_date_token(value: str) -> date | None:
        with contextlib.suppress(ValueError):
            candidate = date(int(value[:4]), int(value[4:6]), int(value[6:8]))
            if date(2010, 1, 1) <= candidate <= date.today() + timedelta(days=1):
                return candidate
        return None

    # 微信支付交易单号的支付日期位于第 11–18 位。优先使用协议位置，
    # 避免把前缀与流水号拼出的 20320920 一类“伪日期”识别为订单日期。
    if normalized.isdigit() and len(normalized) >= 18:
        protocol_date = parse_date_token(normalized[10:18])
        if protocol_date is not None:
            return protocol_date.strftime("%Y%m%d")

    # 非标准/历史单号兜底时使用重叠匹配，并优先最后一个有效日期片段。
    candidates = [
        candidate
        for match in re.finditer(r"(?=(20\d{6}))", normalized)
        if (candidate := parse_date_token(match.group(1))) is not None
    ]
    if candidates:
        return candidates[-1].strftime("%Y%m%d")
    return ""


def _normalize_registration_order_month_value(value: Any, order_id: Any = "") -> str:
    current = _normalize_sheet_text(value)
    derived = _derive_registration_order_month(order_id)
    if re.fullmatch(r"20\d{6}", current):
        with contextlib.suppress(ValueError):
            current_date = date(int(current[:4]), int(current[4:6]), int(current[6:8]))
            if date(2010, 1, 1) <= current_date <= date.today() + timedelta(days=1):
                return current_date.strftime("%Y%m%d")
    if re.fullmatch(r"20\d{2}(0[1-9]|1[0-2])", current):
        with contextlib.suppress(ValueError):
            current_month = date(int(current[:4]), int(current[4:6]), 1)
            future_limit = date.today().replace(day=1) + timedelta(days=32)
            future_limit = future_limit.replace(day=1)
            if current_month > future_limit and derived:
                return derived
            if derived.startswith(current):
                return derived
        return current

    date_match = re.search(
        r"\b(20\d{2})\s*[-/.年]\s*(0?[1-9]|1[0-2])(?:\s*[-/.月]\s*(0?[1-9]|[12]\d|3[01]))?",
        current,
    )
    if date_match:
        year = int(date_match.group(1))
        month = int(date_match.group(2))
        day_text = date_match.group(3)
        if day_text:
            with contextlib.suppress(ValueError):
                candidate = date(year, month, int(day_text))
                if date(2010, 1, 1) <= candidate <= date.today() + timedelta(days=1):
                    return candidate.strftime("%Y%m%d")
        if derived.startswith(f"{year:04d}{month:02d}"):
            return derived
        return f"{year:04d}{month:02d}"

    return derived


def _normalize_registration_order_month_cell(row: list[Any], indexes: dict[str, int], order_id: Any = "") -> bool:
    order_date_index = indexes.get("订单日期")
    if order_date_index is None or order_date_index >= len(row):
        return False
    normalized = _normalize_registration_order_month_value(row[order_date_index], order_id)
    if not normalized or _normalize_sheet_text(row[order_date_index]) == normalized:
        return False
    row[order_date_index] = normalized
    return True


def _registration_order_lookup_id(row: list[Any], indexes: dict[str, int]) -> str:
    for column in ("微信支付订单号", "商户订单号"):
        index = indexes.get(column)
        if index is None or index >= len(row):
            continue
        value = _strip_legacy_text_prefix(row[index])
        if value:
            return value
    return ""


def _registration_row_has_completed_refund_remark(row: list[Any], indexes: dict[str, int]) -> bool:
    remark_index = indexes.get("备注")
    if remark_index is None or remark_index >= len(row):
        return False
    remark = _normalize_sheet_text(row[remark_index])
    if not remark:
        return False
    return bool(re.search(r"(?:已\s*退\s*(?:费|款|课)|退款\s*成功|退费\s*完成|退款\s*完成)", remark))


def _registration_order_amount_from_row_or_info(
    row: list[Any],
    indexes: dict[str, int],
    order_info: Any = None,
) -> float | None:
    if isinstance(order_info, dict):
        amount = _parse_number_sort_value(order_info.get("订单金额"))
        if amount is not None:
            return amount
    amount_index = indexes.get("订单金额")
    if amount_index is not None and amount_index < len(row):
        return _parse_number_sort_value(row[amount_index])
    return None


def _registration_refunded_amount_from_row_or_info(
    row: list[Any],
    indexes: dict[str, int],
    order_info: Any = None,
) -> float | None:
    if isinstance(order_info, dict):
        refunded = _parse_number_sort_value(order_info.get("已返款"))
        if refunded is not None:
            return refunded
    refunded_index = indexes.get("已返款")
    if refunded_index is not None and refunded_index < len(row):
        return _parse_number_sort_value(row[refunded_index])
    return None


def _registration_row_needs_refund_payment_audit(
    row: list[Any],
    indexes: dict[str, int],
    *,
    order_info: Any = None,
) -> bool:
    if not _registration_row_has_completed_refund_remark(row, indexes):
        return False
    refunded = _registration_refunded_amount_from_row_or_info(row, indexes, order_info)
    amount = _registration_order_amount_from_row_or_info(row, indexes, order_info)
    if refunded is None:
        return True
    if amount is not None and amount > 0:
        return refunded + 1e-9 < amount
    return refunded <= 0


_REGISTRATION_REFUND_AUDIT_NOTE_PREFIXES = (
    "支付复核异常：",
    "支付复核待确认：",
)


def _set_registration_refund_audit_note(row: list[Any], indexes: dict[str, int], note: str | None) -> bool:
    remark_index = indexes.get("备注")
    if remark_index is None or remark_index >= len(row):
        return False
    current = _normalize_sheet_text(row[remark_index])
    parts = [
        part.strip()
        for part in re.split(r"[;；]", current)
        if part.strip() and not part.strip().startswith(_REGISTRATION_REFUND_AUDIT_NOTE_PREFIXES)
    ]
    if note:
        parts.append(note)
    next_value = "；".join(parts)
    if next_value == current:
        return False
    row[remark_index] = next_value
    return True


def _format_registration_refund_audit_note(row: list[Any], indexes: dict[str, int], *, prefix: str) -> str:
    refunded = _registration_refunded_amount_from_row_or_info(row, indexes)
    amount = _registration_order_amount_from_row_or_info(row, indexes)
    if refunded is not None and amount is not None and amount > 0:
        refunded_text = _format_registration_match_cell(refunded)
        amount_text = _format_registration_match_cell(amount)
        return f"{prefix}源表标退费完成，但支付侧已返款{refunded_text}/{amount_text}"
    if refunded is not None:
        return f"{prefix}源表标退费完成，但支付侧已返款{_format_registration_match_cell(refunded)}"
    return f"{prefix}源表标退费完成，但支付侧未确认已返款"


def _apply_registration_order_info_to_row(
    row: list[Any],
    indexes: dict[str, int],
    order_info: dict[str, Any],
) -> None:
    for column in NOTE_SHEET_REGISTRATION_ORDER_COLUMNS:
        if column not in indexes:
            continue
        value = order_info.get(column) if isinstance(order_info, dict) else ""
        if value is not None and value != "":
            formatted_value = _format_registration_match_cell(value)
            if column == "微信支付订单号":
                formatted_value = _strip_legacy_text_prefix(formatted_value)
            row[indexes[column]] = formatted_value
    _normalize_registration_order_month_cell(row, indexes, row[indexes["微信支付订单号"]])


def _clear_registration_order_optional_refund_value(row: list[Any], indexes: dict[str, int]) -> None:
    refunded_index = indexes.get("已返款")
    if refunded_index is not None:
        row[refunded_index] = ""


def _clear_registration_order_lookup_error_value(row: list[Any], indexes: dict[str, int]) -> bool:
    amount_index = indexes.get("订单金额")
    if amount_index is None or amount_index >= len(row):
        return False
    current = _normalize_sheet_text(row[amount_index])
    if not current or not any(
        token in current
        for token in (
            "调用 codepc_",
            "实时查单失败",
            "HTTPConnectionPool(",
            "ConnectTimeoutError(",
        )
    ):
        return False
    row[amount_index] = ""
    return True


def _update_registration_order_match_document(
    document_json: dict[str, Any],
    *,
    session: Session | None = None,
    current_user: User | None = None,
    use_browser_fallback: bool = False,
    lookup_provider: Any = None,
) -> tuple[dict[str, Any], dict[str, int]]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    if "已返款" not in columns:
        normalized, _ = _append_document_extra_columns_for_excel_import(normalized, ["已返款"])
        column_configs = dict(normalized.get("column_configs") or {})
        refunded_config = dict(column_configs.get("已返款") or {})
        refunded_config["hidden"] = True
        refunded_config.setdefault("note", "订单匹配衍生字段；隐藏保存并同步到考勤表")
        column_configs["已返款"] = refunded_config
        normalized["column_configs"] = column_configs
    columns = _normalize_document_columns(normalized)
    indexes = _find_registration_column_indexes(
        columns,
        NOTE_SHEET_REGISTRATION_ORDER_REQUIRED_COLUMNS,
        optional_columns=NOTE_SHEET_REGISTRATION_ORDER_ACTION_OPTIONAL_COLUMNS,
    )
    rows = [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(normalized)]
    if not rows:
        return normalized, _build_registration_match_summary()

    lookup_order = lookup_provider or _load_attendance_order_lookup_provider()
    lookup_mode = _normalize_registration_order_lookup_mode()

    updated_count = 0
    skipped_count = 0
    error_count = 0
    warning_count = 0
    target_count = 0
    matched_count = 0
    unmatched_count = 0
    invalid_count = 0
    already_complete_count = 0
    next_rows: list[list[Any]] = []
    browser_candidates: list[dict[str, Any]] = []
    fill_columns = [column for column in NOTE_SHEET_REGISTRATION_ORDER_COLUMNS if column in indexes]
    required_completeness_columns = [column for column in NOTE_SHEET_REGISTRATION_ORDER_COLUMNS[1:] if column in indexes]
    completeness_columns = fill_columns[1:]

    for source_row in rows:
        row = list(source_row)
        if not _registration_row_has_identity_payload(row, columns):
            skipped_count += 1
            invalid_count += 1
            next_rows.append(row)
            continue
        order_id = _registration_order_lookup_id(row, indexes)
        if len(order_id) < 8:
            skipped_count += 1
            invalid_count += 1
            next_rows.append(row)
            continue

        needs_refund_audit = _registration_row_needs_refund_payment_audit(row, indexes)
        before_order_month_normalize = list(row)
        normalized_order_month = _normalize_registration_order_month_cell(row, indexes, order_id)
        has_complete_order_info = all(_normalize_sheet_text(row[indexes[column]]) for column in required_completeness_columns)
        if has_complete_order_info and not needs_refund_audit:
            if normalized_order_month:
                target_count += 1
                updated_count += 1
                matched_count += 1
            else:
                skipped_count += 1
                already_complete_count += 1
            next_rows.append(row)
            continue

        target_count += 1
        before = before_order_month_normalize
        if (
            not _normalize_sheet_text(row[indexes["订单日期"]])
            and all(_normalize_sheet_text(row[indexes[column]]) for column in completeness_columns if column != "订单日期")
            and not needs_refund_audit
        ):
            derived_order_month = _derive_registration_order_month(order_id)
            if derived_order_month:
                row[indexes["订单日期"]] = derived_order_month
                updated_count += 1
                matched_count += 1
                next_rows.append(row)
                continue

        try:
            order_info = lookup_order(
                order_id,
                session=session,
                lookup_mode=lookup_mode,
                use_browser=lookup_mode != "db_only",
            )
        except Exception:
            _clear_registration_order_lookup_error_value(row, indexes)
            _clear_registration_order_optional_refund_value(row, indexes)
            error_count += 1
            next_rows.append(row)
            if row != before:
                updated_count += 1
            continue

        if not order_info:
            _clear_registration_order_lookup_error_value(row, indexes)
            if use_browser_fallback and session is not None and current_user is not None:
                browser_candidates.append({
                    "row_position": len(next_rows),
                    "order_id": order_id,
                    "audit": needs_refund_audit,
                    "already_matched": False,
                })
            else:
                skipped_count += 1
                unmatched_count += 1
                warning_count += 1
                if needs_refund_audit:
                    if _set_registration_refund_audit_note(
                        row,
                        indexes,
                        _format_registration_refund_audit_note(row, indexes, prefix="支付复核待确认："),
                    ):
                        updated_count += 1
            next_rows.append(row)
            continue
        if isinstance(order_info, dict) and "error" in order_info:
            row[indexes["订单金额"]] = _format_registration_match_cell(order_info.get("error") or "订单不存在")
            _clear_registration_order_optional_refund_value(row, indexes)
            error_count += 1
            next_rows.append(row)
            if row != before:
                updated_count += 1
            continue

        _apply_registration_order_info_to_row(row, indexes, order_info)
        matched_count += 1
        needs_refund_audit = _registration_row_needs_refund_payment_audit(row, indexes, order_info=order_info)
        if needs_refund_audit:
            if use_browser_fallback and session is not None and current_user is not None:
                browser_candidates.append({
                    "row_position": len(next_rows),
                    "order_id": order_id,
                    "audit": True,
                    "already_matched": True,
                })
            else:
                warning_count += 1
                _set_registration_refund_audit_note(
                    row,
                    indexes,
                    _format_registration_refund_audit_note(row, indexes, prefix="支付复核异常："),
                )
        elif _registration_row_has_completed_refund_remark(row, indexes):
            _set_registration_refund_audit_note(row, indexes, None)
        if row != before:
            updated_count += 1
        next_rows.append(row)

    if browser_candidates:
        try:
            browser_rows = _lookup_registration_orders_with_attendance_browser(
                session,
                current_user,
                order_ids=[str(candidate["order_id"]) for candidate in browser_candidates],
            )
        except Exception as exc:
            error_text = str(exc.detail if isinstance(exc, HTTPException) else exc)
            for candidate in browser_candidates:
                row = next_rows[int(candidate["row_position"])]
                before = list(row)
                if candidate.get("audit"):
                    _set_registration_refund_audit_note(
                        row,
                        indexes,
                        _format_registration_refund_audit_note(row, indexes, prefix="支付复核待确认："),
                    )
                    warning_count += 1
                    if row != before:
                        updated_count += 1
                    continue
                row[indexes["订单金额"]] = error_text
                _clear_registration_order_optional_refund_value(row, indexes)
                error_count += 1
                if row != before:
                    updated_count += 1
        else:
            for candidate, order_info in zip(browser_candidates, browser_rows, strict=False):
                row = next_rows[int(candidate["row_position"])]
                before = list(row)
                if isinstance(order_info, dict) and _normalize_sheet_text(order_info.get("error")):
                    if candidate.get("audit"):
                        _set_registration_refund_audit_note(
                            row,
                            indexes,
                            _format_registration_refund_audit_note(row, indexes, prefix="支付复核待确认："),
                        )
                        warning_count += 1
                        if row != before:
                            updated_count += 1
                        continue
                    row[indexes["订单金额"]] = _normalize_sheet_text(order_info.get("error"))
                    _clear_registration_order_optional_refund_value(row, indexes)
                    error_count += 1
                    if row != before:
                        updated_count += 1
                    continue
                if not _order_info_has_fill_values(order_info, completeness_columns):
                    if candidate.get("audit"):
                        _set_registration_refund_audit_note(
                            row,
                            indexes,
                            _format_registration_refund_audit_note(row, indexes, prefix="支付复核待确认："),
                        )
                        warning_count += 1
                        if row != before:
                            updated_count += 1
                    else:
                        skipped_count += 1
                        unmatched_count += 1
                        warning_count += 1
                    continue

                _apply_registration_order_info_to_row(row, indexes, order_info)
                if not candidate.get("already_matched"):
                    matched_count += 1
                if _registration_row_needs_refund_payment_audit(row, indexes, order_info=order_info):
                    warning_count += 1
                    _set_registration_refund_audit_note(
                        row,
                        indexes,
                        _format_registration_refund_audit_note(row, indexes, prefix="支付复核异常："),
                    )
                elif _registration_row_has_completed_refund_remark(row, indexes):
                    _set_registration_refund_audit_note(row, indexes, None)
                if row != before:
                    updated_count += 1

    return _replace_document_data_rows(normalized, next_rows), _build_registration_match_summary(
        target_count=target_count,
        updated_count=updated_count,
        skipped_count=skipped_count,
        error_count=error_count,
        warning_count=warning_count,
        matched_count=matched_count,
        unmatched_count=unmatched_count,
        invalid_count=invalid_count,
        already_complete_count=already_complete_count,
    )


def _count_registration_order_match_targets(document_json: dict[str, Any]) -> int:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    indexes = _find_registration_column_indexes(
        columns,
        NOTE_SHEET_REGISTRATION_ORDER_REQUIRED_COLUMNS,
        optional_columns=NOTE_SHEET_REGISTRATION_ORDER_ACTION_OPTIONAL_COLUMNS,
    )
    rows = [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(normalized)]
    count = 0
    completeness_columns = [
        column
        for column in NOTE_SHEET_REGISTRATION_ORDER_COLUMNS[1:]
        if column in indexes
    ]
    for row in rows:
        order_id = _registration_order_lookup_id(row, indexes)
        if len(order_id) < 8:
            continue
        has_complete_order_info = all(_normalize_sheet_text(row[indexes[column]]) for column in completeness_columns)
        if has_complete_order_info and not _registration_row_needs_refund_payment_audit(row, indexes):
            continue
        count += 1
    return count


def _get_registration_course_name(document: SheetDocument, workbook: WorkbookDocument | None) -> str:
    def normalize_course_name(value: str) -> str:
        text = _normalize_sheet_text(value)
        text = re.sub(r"\.[^.]+$", "", text)
        text = re.sub(r"^\d{2}(\d{6})", r"d\1", text)
        return text.replace(".", "点").replace(",", "")

    if workbook is not None and _normalize_sheet_text(workbook.title):
        return normalize_course_name(workbook.title)
    return normalize_course_name(document.title)


def _resolve_registration_shop_id(
    session: Session,
    document: SheetDocument,
    workbook: WorkbookDocument | None,
) -> int:
    for name in ("店铺ID", "店铺编号", "shop_id"):
        raw_value = _get_effective_defined_name_literal(session, document, workbook, name)
        if raw_value:
            try:
                shop_id = int(float(raw_value))
            except (TypeError, ValueError):
                continue
            if shop_id in {1, 2}:
                return shop_id

    shop_name = _get_effective_defined_name_literal(session, document, workbook, "店铺名")
    if shop_name == "宗门学府":
        return 2
    if shop_name == "5034山中薪":
        return 1

    text = " ".join(
        item
        for item in [
            _get_registration_course_name(document, workbook),
            _normalize_sheet_text(workbook.title if workbook is not None else ""),
            _normalize_sheet_text(document.title),
        ]
        if item
    )
    if "禅宗" in text or "修道班" in text:
        return 2
    return NOTE_SHEET_REGISTRATION_DEFAULT_SHOP_ID


def _update_registration_user_match_document(
    document_json: dict[str, Any],
    *,
    session: Session,
    current_user: User,
    course_name: str,
    shop_id: int,
    use_browser_fallback: bool,
    lookup_provider: Any = None,
) -> tuple[dict[str, Any], dict[str, int]]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    indexes = _find_required_registration_column_indexes(columns, NOTE_SHEET_REGISTRATION_USER_LOOKUP_COLUMNS)
    rows = [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(normalized)]
    if not rows:
        return normalized, _build_registration_match_summary()

    lookup_user = lookup_provider or _load_attendance_user_lookup_provider()

    updated_count = 0
    skipped_count = 0
    error_count = 0
    warning_count = 0
    target_count = 0
    matched_count = 0
    unmatched_count = 0
    already_complete_count = 0
    invalid_count = 0
    next_rows: list[list[Any]] = []
    browser_candidates: list[dict[str, Any]] = []
    updated_row_positions: set[int] = set()

    def mark_updated(row_position: int) -> None:
        nonlocal updated_count
        if row_position in updated_row_positions:
            return
        updated_row_positions.add(row_position)
        updated_count += 1

    for source_row in rows:
        row = list(source_row)
        if _is_valid_registration_user_id(row[indexes["用户ID"]]):
            skipped_count += 1
            already_complete_count += 1
            next_rows.append(row)
            continue
        row[indexes["用户ID"]] = ""
        row[indexes["匹配得分"]] = ""

        names = [
            _normalize_sheet_text(row[indexes["姓名"]]),
            _normalize_sheet_text(row[indexes["微信昵称"]]),
        ]
        phones = [
            _strip_legacy_text_prefix(row[indexes["手机号"]]),
            _strip_legacy_text_prefix(row[indexes["错误手机号"]]),
        ]
        names = [item for item in names if item]
        phones = [item for item in phones if item and item.lower() != "none"]
        if not names and not phones:
            skipped_count += 1
            invalid_count += 1
            next_rows.append(row)
            continue

        target_count += 1
        before = list(row)
        try:
            user_id, weight = lookup_user(
                names,
                phones,
                course_name=course_name,
                course_product_name="",
                shop_id=shop_id,
                return_mode=1,
                session=session,
            )
        except Exception as exc:
            row[indexes["匹配得分"]] = str(exc)
            error_count += 1
            next_rows.append(row)
            if row != before:
                updated_count += 1
            continue

        row[indexes["用户ID"]] = _format_registration_match_cell(user_id)
        row[indexes["匹配得分"]] = _format_registration_match_cell(weight) if weight is not None else ""
        row_position = len(next_rows)
        initial_changed = row != before
        if initial_changed and (user_id or not use_browser_fallback):
            mark_updated(row_position)
        if user_id:
            matched_count += 1
        elif not use_browser_fallback:
            unmatched_count += 1
            warning_count += 1
        next_rows.append(row)
        if not user_id and use_browser_fallback:
            browser_candidates.append(
                {
                    "key": str(len(browser_candidates)),
                    "row_position": row_position,
                    "initial_changed": initial_changed,
                    "names": names,
                    "phones": phones,
                }
            )

    if use_browser_fallback and browser_candidates:
        try:
            browser_results = _lookup_registration_users_with_attendance_browser(
                session,
                current_user,
                course_name=course_name,
                shop_id=shop_id,
                items=[
                    {
                        "key": candidate["key"],
                        "names": candidate["names"],
                        "phones": candidate["phones"],
                    }
                    for candidate in browser_candidates
                ],
            )
        except Exception as exc:
            if isinstance(exc, HTTPException):
                error_text = str(exc.detail)
            else:
                error_text = str(exc)
            for candidate in browser_candidates:
                row = next_rows[int(candidate["row_position"])]
                before = list(row)
                row[indexes["匹配得分"]] = error_text
                error_count += 1
                if row != before:
                    mark_updated(int(candidate["row_position"]))
        else:
            for candidate in browser_candidates:
                result = browser_results.get(str(candidate["key"]), {})
                row = next_rows[int(candidate["row_position"])]
                before = list(row)
                result_error = _normalize_sheet_text(result.get("error"))
                remote_user_id = _normalize_sheet_text(result.get("user_id"))
                if result_error:
                    row[indexes["匹配得分"]] = result_error
                    error_count += 1
                elif remote_user_id:
                    row[indexes["用户ID"]] = remote_user_id
                    row[indexes["匹配得分"]] = "95"
                    matched_count += 1
                else:
                    unmatched_count += 1
                    warning_count += 1
                if row != before or bool(candidate.get("initial_changed")):
                    mark_updated(int(candidate["row_position"]))

    return _replace_document_data_rows(normalized, next_rows), _build_registration_match_summary(
        target_count=target_count,
        updated_count=updated_count,
        skipped_count=skipped_count,
        error_count=error_count,
        warning_count=warning_count,
        matched_count=matched_count,
        unmatched_count=unmatched_count,
        invalid_count=invalid_count,
        already_complete_count=already_complete_count,
    )


def _get_workbook_sheet_by_key_or_title(
    session: Session,
    workbook: WorkbookDocument,
    *,
    sheet_key: str,
    title: str,
) -> SheetDocument | None:
    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
        .order_by(WorkbookSheetLink.order_index, WorkbookSheetLink.created_at)
    ).all()
    if not links:
        return None
    sheet_map = load_sheets_by_refs(session, [link.sheet_id for link in links])
    for link in links:
        sheet = sheet_map.get(str(link.sheet_id))
        if sheet is None or sheet.scope != "notes":
            continue
        if _normalize_sheet_text(sheet.sheet_key) == sheet_key or _normalize_sheet_text(sheet.title) == title:
            return sheet
    return None


def _resolve_registration_attendance_sheet(
    session: Session,
    registration_document: SheetDocument,
    workbook: WorkbookDocument | None,
) -> tuple[SheetDocument | None, WorkbookDocument | None]:
    target_workbook = workbook
    if target_workbook is None:
        workbooks = _get_workbooks_for_sheet(session, registration_document)
        target_workbook = workbooks[0] if workbooks else None
    if target_workbook is None:
        return None, None
    return (
        _get_workbook_sheet_by_key_or_title(
            session,
            target_workbook,
            sheet_key="attendance",
            title="考勤表",
        ),
        target_workbook,
    )


def _run_registration_match_action(
    *,
    sheet_id: int,
    action: str,
    workbook_id: int | None,
    session: Session,
    current_user: User,
    use_browser_fallback: bool = False,
) -> NoteSheetRegistrationMatchResponse:
    document, access, workbook = _get_note_sheet_or_404(
        session,
        current_user,
        sheet_id,
        required_role="editor",
        workbook_id=workbook_id,
    )
    result = run_independent_registration_action(
        session=session, current_user=current_user, document=document, access=access,
        workbook=workbook, workbook_id=workbook_id, action=action,
        use_browser_fallback=use_browser_fallback,
    )
    if result is not None:
        return NoteSheetRegistrationMatchResponse(
            sheet=_serialize_note_sheet_action_detail(session, document, access, current_user),
            action=action, **{k: result[k] for k in
                ("updated_count", "skipped_count", "error_count", "warning_count", "message")},
        )
    if not access.capabilities.can_edit_data or not access.capabilities.can_run_sheet_actions:
        raise HTTPException(status_code=403, detail="没有执行报名表动作的权限")

    current_document = _normalize_document_json(dict(document.document_json or {}))
    if action == NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH:
        next_document, summary = _update_registration_order_match_document(
            current_document,
            session=session,
            current_user=current_user,
            use_browser_fallback=use_browser_fallback,
        )
        message = _format_registration_order_match_message(summary)
    elif action == NOTE_SHEET_CELL_ACTION_REGISTRATION_USER_MATCH:
        registration_shop_id = _resolve_registration_shop_id(session, document, workbook)
        next_document, summary = _update_registration_user_match_document(
            current_document,
            session=session,
            current_user=current_user,
            course_name=_get_registration_course_name(document, workbook),
            shop_id=registration_shop_id,
            use_browser_fallback=use_browser_fallback,
        )
        message = _format_registration_user_match_message(summary)
    else:
        raise HTTPException(status_code=400, detail="不支持的报名表动作")

    if current_document != next_document:
        document.document_json = next_document
        document.version = max(int(document.version or 1), 1) + 1
        document.updated_by_user_id = current_user.id
        document.updated_at = time.time()
        session.add(document)
        session.commit()
        session.refresh(document)
        _broadcast_sheet_resource_update(document)

    return NoteSheetRegistrationMatchResponse(
        sheet=_serialize_note_sheet_action_detail(session, document, access, current_user),
        action=action,
        updated_count=summary["updated_count"],
        skipped_count=summary["skipped_count"],
        error_count=summary["error_count"],
        warning_count=summary["warning_count"],
        message=message,
    )


def _count_registration_user_match_targets(document_json: dict[str, Any]) -> int:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    indexes = _find_required_registration_column_indexes(columns, NOTE_SHEET_REGISTRATION_USER_LOOKUP_COLUMNS)
    rows = [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(normalized)]
    count = 0
    for row in rows:
        if _is_valid_registration_user_id(row[indexes["用户ID"]]):
            continue
        names = [
            _normalize_sheet_text(row[indexes["姓名"]]),
            _normalize_sheet_text(row[indexes["微信昵称"]]),
        ]
        phones = [
            _strip_legacy_text_prefix(row[indexes["手机号"]]),
            _strip_legacy_text_prefix(row[indexes["错误手机号"]]),
        ]
        if any(names) or any(phone and phone.lower() != "none" for phone in phones):
            count += 1
    return count


def _save_registration_match_row(
    *,
    session: Session,
    sheet_id: int,
    row_position: int,
    row: list[Any],
    current_user_id: int | None,
    run_id: str,
) -> bool:
    if not _is_registration_match_run_current(run_id):
        return False
    document = _get_sheet_by_numeric_id_or_404(session, sheet_id)
    current_document = _normalize_document_json(dict(document.document_json or {}))
    columns = _normalize_document_columns(current_document)
    current_rows = [_normalize_sheet_row(item, len(columns)) for item in _extract_document_rows(current_document)]
    if row_position < 0 or row_position >= len(current_rows):
        return False
    next_row = _normalize_sheet_row(row, len(columns))
    if current_rows[row_position] == next_row:
        return False
    current_rows[row_position] = next_row
    document.document_json = _replace_document_data_rows(current_document, current_rows)
    document.version = max(int(document.version or 1), 1) + 1
    document.updated_by_user_id = current_user_id
    document.updated_at = time.time()
    session.add(document)
    session.commit()
    session.refresh(document)
    _broadcast_sheet_resource_update(document)
    return True


def _run_independent_registration_background(*, run_id: str, **kwargs: Any) -> bool:
    """Keep the existing job protocol while dispatching storage on the server."""
    result = run_independent_registration_action(
        **kwargs, is_current=lambda: _is_registration_match_run_current(run_id),
    )
    if result is None:
        return False
    if result["cancelled"]:
        _finish_registration_match_run(run_id, "cancelled", message="匹配任务已停止，未写入")
    else:
        _update_registration_match_run(
            run_id, processed_count=1, total_count=1,
            **{k: result[k] for k in ("updated_count", "skipped_count", "error_count", "warning_count")},
        )
        _finish_registration_match_run(run_id, "completed", message=result["message"])
    return True


def _run_registration_order_match_background(
    *,
    run_id: str,
    sheet_id: int,
    workbook_id: int | None,
    current_user_snapshot: dict[str, Any],
    use_browser_fallback: bool,
) -> None:
    _ = use_browser_fallback
    try:
        _update_registration_match_run(
            run_id,
            status="running",
            phase=NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH,
            started_at=time.time(),
            message="正在更新订单匹配",
        )
        with Session(engine) as session:
            current_user = User(
                id=int(current_user_snapshot.get("id") or 0),
                username=str(current_user_snapshot.get("username") or ""),
                hashed_password="",
                is_active=True,
                is_superuser=bool(current_user_snapshot.get("is_superuser")),
            )
            document, access, workbook = _get_note_sheet_or_404(
                session,
                current_user,
                sheet_id,
                required_role="editor",
                workbook_id=workbook_id,
            )
            if _run_independent_registration_background(
                run_id=run_id, session=session, current_user=current_user,
                document=document, access=access, workbook=workbook, workbook_id=workbook_id,
                action=NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH,
                use_browser_fallback=use_browser_fallback, sync_attendance=True,
            ):
                return
            if not access.capabilities.can_edit_data or not access.capabilities.can_run_sheet_actions:
                raise HTTPException(status_code=403, detail="没有执行报名表动作的权限")

            current_document = _normalize_document_json(dict(document.document_json or {}))
            total_count = _count_registration_order_match_targets(current_document)
            _update_registration_match_run(run_id, total_count=total_count)
            if not _is_registration_match_run_current(run_id):
                _finish_registration_match_run(run_id, "cancelled", message="订单匹配已停止")
                return

            next_document, summary = _update_registration_order_match_document(
                current_document,
                session=session,
                current_user=current_user,
                use_browser_fallback=use_browser_fallback,
            )
            if current_document != next_document:
                document.document_json = next_document
                document.version = max(int(document.version or 1), 1) + 1
                document.updated_by_user_id = current_user.id
                document.updated_at = time.time()
                session.add(document)
                session.commit()
                _broadcast_sheet_resource_update(document)
            attendance_summary = _build_registration_match_summary()
            attendance, _attendance_workbook = _resolve_registration_attendance_sheet(session, document, workbook)
            if attendance is not None:
                registration_document = _normalize_document_json(dict(document.document_json or {}))
                attendance_document = _normalize_document_json(dict(attendance.document_json or {}))
                next_attendance_document, attendance_summary = _sync_registration_rows_to_attendance_document(
                    registration_document,
                    attendance_document,
                )
                if attendance_document != next_attendance_document:
                    attendance.document_json = next_attendance_document
                    attendance.version = max(int(attendance.version or 1), 1) + 1
                    attendance.updated_by_user_id = current_user.id
                    attendance.updated_at = time.time()
                    session.add(attendance)
                    session.commit()
            _update_registration_match_run(
                run_id,
                processed_count=total_count,
                updated_count=summary["updated_count"] + attendance_summary["updated_count"],
                skipped_count=summary["skipped_count"] + attendance_summary["skipped_count"],
                error_count=summary["error_count"] + attendance_summary["error_count"],
                warning_count=summary["warning_count"] + attendance_summary["warning_count"],
            )
            _finish_registration_match_run(
                run_id,
                "completed",
                message=(
                    f"{_format_registration_order_match_message(summary)}；"
                    f"{_format_registration_attendance_sync_message(attendance_summary)}"
                ),
            )
    except Exception as exc:
        _finish_registration_match_run(
            run_id,
            "failed",
            message="订单匹配任务失败",
            error_message=str(exc.detail if isinstance(exc, HTTPException) else exc),
        )


def _run_registration_user_match_background(
    *,
    run_id: str,
    sheet_id: int,
    workbook_id: int | None,
    current_user_snapshot: dict[str, Any],
    use_browser_fallback: bool,
) -> None:
    updated_positions: set[int] = set()
    try:
        _update_registration_match_run(
            run_id,
            status="running",
            phase=NOTE_SHEET_CELL_ACTION_REGISTRATION_USER_MATCH,
            started_at=time.time(),
            message="正在匹配用户",
        )
        with Session(engine) as session:
            current_user_id = int(current_user_snapshot.get("id") or 0)
            current_user = User(
                id=current_user_id,
                username=str(current_user_snapshot.get("username") or ""),
                hashed_password="",
                is_active=True,
                is_superuser=bool(current_user_snapshot.get("is_superuser")),
            )
            document, access, workbook = _get_note_sheet_or_404(
                session,
                current_user,
                sheet_id,
                required_role="editor",
                workbook_id=workbook_id,
            )
            if _run_independent_registration_background(
                run_id=run_id, session=session, current_user=current_user,
                document=document, access=access, workbook=workbook, workbook_id=workbook_id,
                action=NOTE_SHEET_CELL_ACTION_REGISTRATION_USER_MATCH,
                use_browser_fallback=use_browser_fallback, sync_attendance=False,
            ):
                return
            if not access.capabilities.can_edit_data or not access.capabilities.can_run_sheet_actions:
                raise HTTPException(status_code=403, detail="没有执行报名表动作的权限")

            normalized = _normalize_document_json(dict(document.document_json or {}))
            columns = _normalize_document_columns(normalized)
            indexes = _find_required_registration_column_indexes(columns, NOTE_SHEET_REGISTRATION_USER_LOOKUP_COLUMNS)
            rows = [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(normalized)]
            course_name = _get_registration_course_name(document, workbook)
            registration_shop_id = _resolve_registration_shop_id(session, document, workbook)
            total_count = _count_registration_user_match_targets(normalized)
            _update_registration_match_run(run_id, total_count=total_count)

            lookup_user = _load_attendance_user_lookup_provider()

            processed_count = 0
            skipped_count = 0
            error_count = 0
            warning_count = 0
            matched_count = 0
            unmatched_count = 0

            def mark_updated(row_position: int) -> None:
                updated_positions.add(row_position)
                _update_registration_match_run(run_id, updated_count=len(updated_positions))

            for row_position, source_row in enumerate(rows):
                if not _is_registration_match_run_current(run_id):
                    _finish_registration_match_run(run_id, "cancelled", message="用户匹配已停止")
                    return

                row = list(source_row)
                if _is_valid_registration_user_id(row[indexes["用户ID"]]):
                    skipped_count += 1
                    _update_registration_match_run(run_id, skipped_count=skipped_count)
                    continue
                row[indexes["用户ID"]] = ""
                row[indexes["匹配得分"]] = ""

                names = [
                    _normalize_sheet_text(row[indexes["姓名"]]),
                    _normalize_sheet_text(row[indexes["微信昵称"]]),
                ]
                phones = [
                    _strip_legacy_text_prefix(row[indexes["手机号"]]),
                    _strip_legacy_text_prefix(row[indexes["错误手机号"]]),
                ]
                names = [item for item in names if item]
                phones = [item for item in phones if item and item.lower() != "none"]
                if not names and not phones:
                    skipped_count += 1
                    _update_registration_match_run(run_id, skipped_count=skipped_count)
                    continue

                before = list(row)
                try:
                    user_id, weight = lookup_user(
                        names,
                        phones,
                        course_name=course_name,
                        course_product_name="",
                        shop_id=registration_shop_id,
                        return_mode=1,
                        session=session,
                    )
                    row[indexes["用户ID"]] = _format_registration_match_cell(user_id)
                    row[indexes["匹配得分"]] = _format_registration_match_cell(weight) if weight is not None else ""
                    if user_id:
                        matched_count += 1
                    elif not use_browser_fallback:
                        unmatched_count += 1
                        warning_count += 1
                    if _save_registration_match_row(
                        session=session,
                        sheet_id=sheet_id,
                        row_position=row_position,
                        row=row,
                        current_user_id=current_user_id,
                        run_id=run_id,
                    ) or row != before:
                        mark_updated(row_position)

                    if not user_id and use_browser_fallback:
                        result_map = _lookup_registration_users_with_attendance_browser(
                            session,
                            current_user,
                            course_name=course_name,
                            shop_id=registration_shop_id,
                            items=[{"key": "0", "names": names, "phones": phones}],
                        )
                        result = result_map.get("0", {})
                        row_before_remote = list(row)
                        result_error = _normalize_sheet_text(result.get("error"))
                        remote_user_id = _normalize_sheet_text(result.get("user_id"))
                        if result_error:
                            row[indexes["匹配得分"]] = result_error
                            error_count += 1
                        elif remote_user_id:
                            row[indexes["用户ID"]] = remote_user_id
                            row[indexes["匹配得分"]] = "95"
                            matched_count += 1
                        else:
                            unmatched_count += 1
                            warning_count += 1
                        if _save_registration_match_row(
                            session=session,
                            sheet_id=sheet_id,
                            row_position=row_position,
                            row=row,
                            current_user_id=current_user_id,
                            run_id=run_id,
                        ) or row != row_before_remote:
                            mark_updated(row_position)
                except Exception as exc:
                    row[indexes["匹配得分"]] = str(exc.detail if isinstance(exc, HTTPException) else exc)
                    error_count += 1
                    if _save_registration_match_row(
                        session=session,
                        sheet_id=sheet_id,
                        row_position=row_position,
                        row=row,
                        current_user_id=current_user_id,
                        run_id=run_id,
                    ) or row != before:
                        mark_updated(row_position)
                finally:
                    processed_count += 1
                    _update_registration_match_run(
                        run_id,
                        processed_count=processed_count,
                        skipped_count=skipped_count,
                        error_count=error_count,
                        warning_count=warning_count,
                        message=f"已处理 {processed_count}/{total_count} 行用户匹配",
                    )

            summary = _build_registration_match_summary(
                target_count=total_count,
                updated_count=len(updated_positions),
                skipped_count=skipped_count,
                error_count=error_count,
                warning_count=warning_count,
                matched_count=matched_count,
                unmatched_count=unmatched_count,
            )
            _finish_registration_match_run(
                run_id,
                "completed",
                message=_format_registration_user_match_message(summary),
            )
    except Exception as exc:
        _finish_registration_match_run(
            run_id,
            "failed",
            message="用户匹配任务失败",
            error_message=str(exc.detail if isinstance(exc, HTTPException) else exc),
        )


def _run_registration_composite_update_background(
    *,
    run_id: str,
    sheet_id: int,
    workbook_id: int | None,
    current_user_snapshot: dict[str, Any],
    use_browser_fallback: bool,
) -> None:
    try:
        _update_registration_match_run(
            run_id,
            status="running",
            phase=NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH,
            started_at=time.time(),
            total_count=3,
            processed_count=0,
            message="正在更新订单匹配",
        )
        with Session(engine) as session:
            current_user = User(
                id=int(current_user_snapshot.get("id") or 0),
                username=str(current_user_snapshot.get("username") or ""),
                hashed_password="",
                is_active=True,
                is_superuser=bool(current_user_snapshot.get("is_superuser")),
            )
            document, access, workbook = _get_note_sheet_or_404(
                session,
                current_user,
                sheet_id,
                required_role="editor",
                workbook_id=workbook_id,
            )
            if _run_independent_registration_background(
                run_id=run_id, session=session, current_user=current_user,
                document=document, access=access, workbook=workbook, workbook_id=workbook_id,
                action=NOTE_SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE,
                use_browser_fallback=use_browser_fallback, sync_attendance=True,
            ):
                return
            if not access.capabilities.can_edit_data or not access.capabilities.can_run_sheet_actions:
                raise HTTPException(status_code=403, detail="没有执行报名表动作的权限")

            updated_count = 0
            skipped_count = 0
            error_count = 0
            warning_count = 0
            attendance_summary = _build_registration_match_summary()

            if not _is_registration_match_run_current(run_id):
                _finish_registration_match_run(run_id, "cancelled", message="综合更新已停止")
                return
            current_document = _normalize_document_json(dict(document.document_json or {}))
            next_document, order_summary = _update_registration_order_match_document(
                current_document,
                session=session,
                current_user=current_user,
                use_browser_fallback=use_browser_fallback,
            )
            if current_document != next_document:
                document.document_json = next_document
                document.version = max(int(document.version or 1), 1) + 1
                document.updated_by_user_id = current_user.id
                document.updated_at = time.time()
                session.add(document)
                session.commit()
                session.refresh(document)
                _broadcast_sheet_resource_update(document)
            updated_count += order_summary["updated_count"]
            skipped_count += order_summary["skipped_count"]
            error_count += order_summary["error_count"]
            warning_count += order_summary.get("warning_count", 0)
            _update_registration_match_run(
                run_id,
                processed_count=1,
                updated_count=updated_count,
                skipped_count=skipped_count,
                error_count=error_count,
                warning_count=warning_count,
                phase=NOTE_SHEET_CELL_ACTION_REGISTRATION_USER_MATCH,
                message="正在更新用户匹配",
            )

            if not _is_registration_match_run_current(run_id):
                _finish_registration_match_run(run_id, "cancelled", message="综合更新已停止")
                return
            current_document = _normalize_document_json(dict(document.document_json or {}))
            next_document, user_summary = _update_registration_user_match_document(
                current_document,
                session=session,
                current_user=current_user,
                course_name=_get_registration_course_name(document, workbook),
                shop_id=_resolve_registration_shop_id(session, document, workbook),
                use_browser_fallback=use_browser_fallback,
            )
            if current_document != next_document:
                document.document_json = next_document
                document.version = max(int(document.version or 1), 1) + 1
                document.updated_by_user_id = current_user.id
                document.updated_at = time.time()
                session.add(document)
                session.commit()
                session.refresh(document)
                _broadcast_sheet_resource_update(document)
            updated_count += user_summary["updated_count"]
            skipped_count += user_summary["skipped_count"]
            error_count += user_summary["error_count"]
            warning_count += user_summary.get("warning_count", 0)
            _update_registration_match_run(
                run_id,
                processed_count=2,
                updated_count=updated_count,
                skipped_count=skipped_count,
                error_count=error_count,
                warning_count=warning_count,
                phase="registration_attendance_sync",
                message="正在同步考勤表",
            )

            if not _is_registration_match_run_current(run_id):
                _finish_registration_match_run(run_id, "cancelled", message="综合更新已停止")
                return
            attendance, attendance_workbook = _resolve_registration_attendance_sheet(session, document, workbook)
            if attendance is None:
                skipped_count += 1
                error_count += 1
                attendance_summary = _build_registration_match_summary(
                    skipped_count=1,
                    error_count=1,
                )
                _update_registration_match_run(
                    run_id,
                    processed_count=3,
                    updated_count=updated_count,
                    skipped_count=skipped_count,
                    error_count=error_count,
                    warning_count=warning_count,
                    message="未找到同工作簿的考勤表",
                )
            else:
                attendance_access = _resolve_sheet_resource_access(
                    session,
                    attendance,
                    current_user,
                    workbook=attendance_workbook,
                )
                if not attendance_access.capabilities.can_edit_data:
                    raise HTTPException(status_code=403, detail="没有编辑考勤表的权限")
                registration_document = _normalize_document_json(dict(document.document_json or {}))
                attendance_document = _normalize_document_json(dict(attendance.document_json or {}))
                next_attendance_document, attendance_summary = _sync_registration_rows_to_attendance_document(
                    registration_document,
                    attendance_document,
                )
                if attendance_document != next_attendance_document:
                    attendance.document_json = next_attendance_document
                    attendance.version = max(int(attendance.version or 1), 1) + 1
                    attendance.updated_by_user_id = current_user.id
                    attendance.updated_at = time.time()
                    session.add(attendance)
                    session.commit()
                updated_count += attendance_summary["updated_count"]
                skipped_count += attendance_summary["skipped_count"]
                error_count += attendance_summary["error_count"]
                warning_count += attendance_summary.get("warning_count", 0)
                _update_registration_match_run(
                    run_id,
                    processed_count=3,
                    updated_count=updated_count,
                    skipped_count=skipped_count,
                    error_count=error_count,
                    warning_count=warning_count,
                )

            _finish_registration_match_run(
                run_id,
                "completed",
                message=_format_registration_composite_update_message(order_summary, user_summary, attendance_summary),
            )
    except Exception as exc:
        _finish_registration_match_run(
            run_id,
            "failed",
            message="综合更新任务失败",
            error_message=str(exc.detail if isinstance(exc, HTTPException) else exc),
        )


def run_independent_registration_action(*, session, current_user, document, access,
                                        workbook, workbook_id, action,
                                        use_browser_fallback, sync_attendance=False,
                                        is_current=lambda: True):
    """Return None for a legacy sheet, otherwise execute the existing action."""

    sheet_id = _require_sheet_numeric_id(document)
    source = _bind_independent_attendance_document(document, sheet_id=sheet_id, workbook_id=workbook_id)
    if source is None:
        return None
    from xlsln.kq5034.engine.client import LocalAttendanceSheetClient, AttendanceVersionConflict
    if not access.capabilities.can_edit_data or not access.capabilities.can_run_sheet_actions:
        raise HTTPException(status_code=403, detail="没有执行报名表动作的权限")
    client = LocalAttendanceSheetClient()
    current = _normalize_document_json(dict(source["document_json"]))
    summaries = []
    next_document = current
    if action in (NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH,
                  NOTE_SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE):
        next_document, summary = _update_registration_order_match_document(
            next_document, session=session, current_user=current_user,
            use_browser_fallback=use_browser_fallback, lookup_provider=client.lookup_payment_order)
        summaries.append(summary)
    if action in (NOTE_SHEET_CELL_ACTION_REGISTRATION_USER_MATCH,
                  NOTE_SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE):
        next_document, summary = _update_registration_user_match_document(
            next_document, session=session, current_user=current_user,
            course_name=_get_registration_course_name(document, workbook),
            shop_id=_resolve_registration_shop_id(session, document, workbook),
            use_browser_fallback=use_browser_fallback, lookup_provider=client.lookup_registration_user)
        summaries.append(summary)
    if not summaries:
        raise HTTPException(status_code=400, detail="不支持的报名表动作")
    changes = [dict(sheet_id=sheet_id, expected_version=source["version"], document_json=next_document)]
    affected = [(document, sheet_id)]
    if sync_attendance:
        attendance, attendance_workbook = _resolve_registration_attendance_sheet(session, document, workbook)
        if attendance is None:
            raise HTTPException(status_code=404, detail="未找到同工作簿的考勤表")
        attendance_access = _resolve_sheet_resource_access(session, attendance, current_user, workbook=attendance_workbook)
        if not attendance_access.capabilities.can_edit_data:
            raise HTTPException(status_code=403, detail="没有编辑考勤表的权限")
        att_id = _require_sheet_numeric_id(attendance)
        att_source = _bind_independent_attendance_document(attendance, sheet_id=att_id, workbook_id=workbook_id)
        if att_source is None:
            raise HTTPException(status_code=409, detail="报名表与考勤表必须属于同一存储运行时")
        next_attendance, summary = _sync_registration_rows_to_attendance_document(next_document, att_source["document_json"])
        summaries.append(summary)
        changes.append(dict(sheet_id=att_id, expected_version=att_source["version"], document_json=next_attendance))
        affected.append((attendance, att_id))
    if not is_current():
        return {"cancelled": True}
    try:
        results = client.replace_documents(changes)
    except AttendanceVersionConflict as exc:
        raise HTTPException(status_code=409, detail="工作表数据已更新，整个匹配操作未写入，请重试") from exc
    for (shell, sid), result in zip(affected, results):
        _bind_independent_attendance_document(shell, sheet_id=sid, workbook_id=workbook_id)
        if result["changed"]:
            _broadcast_sheet_resource_update(shell)
    totals = {key: sum(s.get(key, 0) for s in summaries)
              for key in ("updated_count", "skipped_count", "error_count", "warning_count")}
    if action == NOTE_SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE:
        message = _format_registration_composite_update_message(*summaries)
    else:
        formatter = (_format_registration_order_match_message if action == NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH
                     else _format_registration_user_match_message)
        message = formatter(summaries[0])
        if sync_attendance:
            message += "；" + _format_registration_attendance_sync_message(summaries[-1])
    return {**totals, "message": message, "cancelled": False}


# Public application entry points; legacy underscore exports remain the same objects.
run_registration_match_action = _run_registration_match_action
run_registration_order_match_job = _run_registration_order_match_background
run_registration_user_match_job = _run_registration_user_match_background
run_registration_composite_update_job = _run_registration_composite_update_background
