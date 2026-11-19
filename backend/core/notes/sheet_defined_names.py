"""Workbook and sheet formula names, including attendance refund name compatibility."""
from __future__ import annotations

import re
from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
from backend.core.notes.sheet_access import (
    _require_sheet_numeric_id,
    _require_workbook_numeric_id,
)
from backend.core.notes.sheet_document import _normalize_sheet_text
from backend.models import (
    AppSetting,
    SheetDocument,
    WorkbookDocument,
)
from fastapi import HTTPException
from pydantic import BaseModel
from sqlmodel import Session
from typing import (
    Any,
    Literal,
)

ensure_attendance_engine_importable()
from xlsln.kq5034.engine.monthly_template_rules import (
    A1_CELL_REFERENCE_RE,
    NOTE_SHEET_ATTENDANCE_REFUND_PERIOD_NAME,
    NOTE_SHEET_DEFINED_NAMES_KEY,
    _unquote_formula_string,
)


NOTE_SHEET_WORKBOOK_DEFINED_NAMES_SETTING_PREFIX = "note_sheets.workbook.defined_names."


R1C1_REFERENCE_RE = re.compile(r"^[Rr]\d*[Cc]\d*$")


class NoteSheetDefinedNameItem(BaseModel):
    name: str = ""
    formula: str = ""
    comment: str = ""
    scope: Literal["workbook", "worksheet"] | None = None


def _is_defined_name_valid(name: str) -> bool:
    text = str(name or "").strip()
    if not text:
        return False
    first_char = text[0]
    if not (first_char == "_" or first_char.isalpha()):
        return False
    if not all(char == "_" or char == "." or char.isalnum() for char in text[1:]):
        return False
    if A1_CELL_REFERENCE_RE.match(text):
        return False
    return not R1C1_REFERENCE_RE.match(text)


def _normalize_defined_name_formula(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return text if text.startswith("=") else f"={text}"


def _normalize_defined_names(
    value: Any,
    *,
    scope: Literal["workbook", "worksheet"] | None = None,
    strict: bool = False,
) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        if strict and value not in (None, ""):
            raise HTTPException(status_code=400, detail="名称管理器数据必须是列表")
        return []

    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_item in value:
        if isinstance(raw_item, NoteSheetDefinedNameItem):
            raw = raw_item.model_dump()
        elif isinstance(raw_item, dict):
            raw = raw_item
        else:
            if strict:
                raise HTTPException(status_code=400, detail="名称管理器条目必须是对象")
            continue

        name = str(raw.get("name") or "").strip()
        formula = _normalize_defined_name_formula(raw.get("formula"))
        comment = str(raw.get("comment") or "").strip()
        if not name and not formula and not comment:
            continue
        if not name:
            if strict:
                raise HTTPException(status_code=400, detail="名称不能为空")
            continue
        if not _is_defined_name_valid(name):
            if strict:
                raise HTTPException(status_code=400, detail=f"名称不合法: {name}")
            continue
        key = name.lower()
        if key in seen:
            if strict:
                raise HTTPException(status_code=400, detail=f"名称重复: {name}")
            continue
        seen.add(key)
        item = {
            "name": name,
            "formula": formula,
            "comment": comment,
        }
        if scope is not None:
            item["scope"] = scope
        normalized.append(item)
    return normalized


def _workbook_defined_names_setting_key(workbook: WorkbookDocument | int) -> str:
    workbook_id = workbook if isinstance(workbook, int) else _require_workbook_numeric_id(workbook)
    return f"{NOTE_SHEET_WORKBOOK_DEFINED_NAMES_SETTING_PREFIX}{int(workbook_id)}"


def _get_workbook_defined_names(session: Session, workbook: WorkbookDocument | None) -> list[dict[str, Any]]:
    if workbook is None:
        return []
    setting = session.get(AppSetting, _workbook_defined_names_setting_key(workbook))
    value = setting.value if setting is not None and isinstance(setting.value, dict) else {}
    return _normalize_attendance_refund_defined_names_for_context(
        _normalize_defined_names(value.get("names"), scope="workbook"),
        context_text=workbook.title,
    )


def _is_attendance_zen_stage_context(text: str) -> bool:
    normalized = _normalize_sheet_text(text)
    return "禅宗" in normalized or "修道班" in normalized


def _normalize_zen_stage_refund_name_formula(name: str, formula: str) -> str:
    normalized_name = name.lower()
    if normalized_name == NOTE_SHEET_ATTENDANCE_REFUND_PERIOD_NAME.lower():
        # 修道班在每个完整周期结束后才触发该周返款。
        # `第几周` 表示正在进行的自然周次，不能用作返款周期；
        # 例如开课后第 10 天正在第 2 周，但只完成了 1 个返款周期。
        return "=INT(第几天/7)"
    if normalized_name == "返款id后缀":
        return re.sub(r"_day", "_week", formula, flags=re.I)
    if normalized_name == "返款说明":
        return (
            formula
            .replace('天返款"', '周返款"')
            .replace('&"天"', '&"周"')
            .replace('&"天返款"', '&"周返款"')
        )
    return formula


def _normalize_attendance_refund_defined_names_for_context(
    names: list[dict[str, Any]],
    *,
    context_text: str,
) -> list[dict[str, Any]]:
    if not names or not _is_attendance_zen_stage_context(context_text):
        return names

    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    has_day_index_name = any(str(item.get("name") or "").strip() == "第几天" for item in names)
    has_week_index_name = any(str(item.get("name") or "").strip() == "第几周" for item in names)
    inserted_week_index_name = False

    for item in names:
        name = str(item.get("name") or "").strip()
        key = name.lower()

        next_item = dict(item)
        formula = _normalize_defined_name_formula(next_item.get("formula"))
        if formula:
            next_item["formula"] = _normalize_zen_stage_refund_name_formula(name, formula)
        normalized.append(next_item)
        seen.add(key)

        if name == "第几天" and not has_week_index_name:
            week_item = {
                "name": "第几周",
                "formula": "=INT((第几天-1)/7)+1",
                "comment": "禅宗修道班当前自然周次",
            }
            if item.get("scope"):
                week_item["scope"] = item.get("scope")
            normalized.append(week_item)
            seen.add("第几周".lower())
            inserted_week_index_name = True

    if has_day_index_name and not has_week_index_name and not inserted_week_index_name:
        normalized.append({
            "name": "第几周",
            "formula": "=INT((第几天-1)/7)+1",
            "comment": "禅宗修道班当前自然周次",
        })
    return normalized


def _get_sheet_defined_names(document_json: dict[str, Any]) -> list[dict[str, Any]]:
    return _normalize_defined_names(document_json.get(NOTE_SHEET_DEFINED_NAMES_KEY), scope="worksheet")


def _merge_effective_defined_names(
    workbook_names: list[dict[str, Any]],
    worksheet_names: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_key: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for item in [*workbook_names, *worksheet_names]:
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        key = name.lower()
        if key not in by_key:
            order.append(key)
        by_key[key] = dict(item)
    return [by_key[key] for key in order]


def _defined_name_literal_value(formula: Any) -> str:
    text = _normalize_defined_name_formula(formula)
    if text.startswith("="):
        text = text[1:].strip()
    return _unquote_formula_string(text).strip()


def _get_effective_defined_name_literal(
    session: Session,
    document: SheetDocument,
    workbook: WorkbookDocument | None,
    name: str,
) -> str:
    target_key = _normalize_sheet_text(name).lower()
    source = getattr(document, "_attendance_source", None)
    context = source.get("defined_names_context") if source else None
    names = context["effective"] if context else _merge_effective_defined_names(
        _get_workbook_defined_names(session, workbook),
        _get_sheet_defined_names(dict(document.document_json or {})),
    )
    for item in reversed(names):
        if _normalize_sheet_text(item.get("name")).lower() == target_key:
            return _defined_name_literal_value(item.get("formula"))
    return ""


def _build_sheet_defined_names_context(
    session: Session,
    document: SheetDocument,
    workbook: WorkbookDocument | None,
) -> dict[str, Any] | None:
    if workbook is None:
        return None
    workbook_names = _get_workbook_defined_names(session, workbook)
    worksheet_names = _get_sheet_defined_names(dict(document.document_json or {}))
    return {
        "workbook_id": _require_workbook_numeric_id(workbook),
        "sheet_id": _require_sheet_numeric_id(document),
        "sheet_version": int(document.version or 1),
        "workbook": workbook_names,
        "worksheet": worksheet_names,
        "worksheets": [{
            "sheet_id": _require_sheet_numeric_id(document),
            "sheet_title": document.title or "未命名工作表",
            "sheet_version": int(document.version or 1),
            "names": worksheet_names,
        }],
        "effective": _merge_effective_defined_names(workbook_names, worksheet_names),
    }
