"""Clock-in link detection application job. Runtime inference and persistent sheet storage retain their owners."""
from __future__ import annotations

import re
import time
from backend.core.attendance.sheet_binding import (
    _bind_independent_attendance_document,
    _replace_independent_attendance_summary_document,
)
from backend.core.attendance.sheet_browser import _detect_clockin_links_with_attendance_browser
from backend.core.attendance.sheet_job_state import (
    finish_clockin_link_detection_run as _finish_clockin_link_detection_run,
    is_clockin_link_detection_run_current as _is_clockin_link_detection_run_current,
    update_clockin_link_detection_run as _update_clockin_link_detection_run,
)
from backend.core.notes.sheet_access import _get_note_sheet_or_404
from backend.core.notes.sheet_defined_names import _get_effective_defined_name_literal
from backend.core.notes.sheet_document import (
    _find_column_index,
    _normalize_document_json,
    _normalize_sheet_row,
    _normalize_sheet_text,
    extract_document_rows as _extract_document_rows,
    normalize_document_columns as _normalize_document_columns,
    replace_document_data_rows as _replace_document_data_rows,
)
from backend.core.notes.sheet_events import _broadcast_sheet_resource_update
from backend.db import engine
from backend.models import User
from fastapi import HTTPException
from sqlmodel import Session
from typing import Any


def _normalize_clockin_target_name(value: Any) -> str:
    text = re.sub(r"\s+", "", _normalize_sheet_text(value))
    for suffix in ("打卡链接", "打卡数据", "打卡"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    return text


def _clockin_config_column_indexes(columns: list[str]) -> dict[str, int]:
    required = ["name", "url"]
    missing: list[str] = []
    indexes: dict[str, int] = {}
    for header in required:
        index = _find_column_index(columns, header)
        if index is None:
            missing.append(header)
        else:
            indexes[header] = index
    if missing:
        raise HTTPException(status_code=400, detail=f"打卡配置缺少字段：{', '.join(missing)}")
    for optional in ("start_date", "end_date", "days", "clockin_user_num", "total_user_num"):
        index = _find_column_index(columns, optional)
        if index is not None:
            indexes[optional] = index
    return indexes


def _extract_clockin_detection_targets(document_json: dict[str, Any]) -> list[dict[str, Any]]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    indexes = _clockin_config_column_indexes(columns)
    rows = [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(normalized)]
    result: list[dict[str, Any]] = []
    for row_index, row in enumerate(rows):
        name = _normalize_sheet_text(row[indexes["name"]])
        target = _normalize_clockin_target_name(name)
        if not target:
            continue
        result.append({
            "row_index": row_index,
            "name": name,
            "target": target,
        })
    return result


def _apply_clockin_link_detection_results(
    document_json: dict[str, Any],
    targets: list[dict[str, Any]],
    detection_result: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    indexes = _clockin_config_column_indexes(columns)
    rows = [_normalize_sheet_row(row, len(columns)) for row in _extract_document_rows(normalized)]
    result_items = detection_result.get("results") if isinstance(detection_result.get("results"), list) else []
    result_by_target = {
        _normalize_clockin_target_name(item.get("target")): item
        for item in result_items
        if isinstance(item, dict) and _normalize_clockin_target_name(item.get("target"))
    }

    updated_count = 0
    skipped_count = 0
    error_count = 0
    warnings: list[str] = []
    written: list[dict[str, Any]] = []

    for target in targets:
        row_index = int(target["row_index"])
        row = rows[row_index] if 0 <= row_index < len(rows) else None
        if row is None:
            skipped_count += 1
            continue
        target_name = _normalize_clockin_target_name(target.get("target"))
        item = result_by_target.get(target_name)
        if not item:
            error_count += 1
            warnings.append(f"未检测到 {target.get('name') or target_name} 的打卡链接")
            continue
        url = _normalize_sheet_text(item.get("url"))
        if not url:
            error_count += 1
            warnings.append(f"{target.get('name') or target_name} 的检测结果没有 URL")
            continue

        before = list(row)
        row[indexes["url"]] = url
        for field in ("start_date", "end_date", "days"):
            if field in indexes and item.get(field) not in (None, ""):
                row[indexes[field]] = item.get(field)
        if row != before:
            updated_count += 1
            rows[row_index] = row
        else:
            skipped_count += 1
        written.append({
            "row_index": row_index,
            "name": target.get("name"),
            "target": target_name,
            "url": url,
        })

    next_document = _replace_document_data_rows(normalized, rows)
    remote_warnings = [str(item) for item in (detection_result.get("warnings") or [])]
    return next_document, {
        "updated_count": updated_count,
        "skipped_count": skipped_count,
        "error_count": error_count,
        "warning_count": len(warnings) + len(remote_warnings),
        "warnings": [*warnings, *remote_warnings],
        "written": written,
    }


def _run_clockin_link_detection_background(
    *,
    run_id: str,
    sheet_id: int,
    workbook_id: int | None,
    current_user_snapshot: dict[str, Any],
    provider_id: str,
    model: str,
) -> None:
    try:
        _update_clockin_link_detection_run(
            run_id,
            status="running",
            phase="read_config",
            started_at=time.time(),
            message="正在读取打卡配置",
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
            if not access.capabilities.can_edit_data or not access.capabilities.can_run_sheet_actions:
                raise HTTPException(status_code=403, detail="没有执行打卡链接检测的权限")

            independent_source = _bind_independent_attendance_document(
                document, sheet_id=sheet_id, workbook_id=workbook_id,
            )
            current_document = _normalize_document_json(dict(document.document_json or {}))
            root_url = _get_effective_defined_name_literal(session, document, workbook, "打卡根目录")
            if not root_url:
                raise HTTPException(status_code=400, detail="名称管理器缺少“打卡根目录”")
            if not root_url.startswith(("http://", "https://")):
                raise HTTPException(status_code=400, detail="“打卡根目录”不是有效 URL")

            targets = _extract_clockin_detection_targets(current_document)
            if not targets:
                raise HTTPException(status_code=400, detail="打卡配置表没有可检测的打卡行")
            _update_clockin_link_detection_run(
                run_id,
                total_count=len(targets),
                phase="browser_detect",
                message=f"正在调用 codepc_mf 检测 {len(targets)} 个打卡链接",
            )
            if not _is_clockin_link_detection_run_current(run_id):
                _finish_clockin_link_detection_run(run_id, "cancelled", message="自动检测打卡链接已停止")
                return

            detection_result = _detect_clockin_links_with_attendance_browser(
                session,
                current_user,
                root_url=root_url,
                targets=[str(item["target"]) for item in targets],
                provider_id=provider_id,
                model=model,
            )
            result_items = detection_result.get("results") if isinstance(detection_result.get("results"), list) else []
            _update_clockin_link_detection_run(
                run_id,
                processed_count=len(result_items),
                results=[dict(item) for item in result_items if isinstance(item, dict)],
                warnings=[str(item) for item in (detection_result.get("warnings") or [])],
                phase="write_sheet",
                message="正在写回打卡配置",
            )
            if not _is_clockin_link_detection_run_current(run_id):
                _finish_clockin_link_detection_run(run_id, "cancelled", message="自动检测打卡链接已停止")
                return

            next_document, summary = _apply_clockin_link_detection_results(
                current_document,
                targets,
                detection_result,
            )
            if independent_source is not None:
                _replace_independent_attendance_summary_document(
                    document, independent_source, next_document,
                    sheet_id=sheet_id, workbook_id=workbook_id,
                )
            elif next_document != current_document:
                document.document_json = next_document
                document.version = max(int(document.version or 1), 1) + 1
                document.updated_by_user_id = current_user.id
                document.updated_at = time.time()
                session.add(document)
                session.commit()
                _broadcast_sheet_resource_update(document)
            _update_clockin_link_detection_run(
                run_id,
                processed_count=len(targets),
                updated_count=summary["updated_count"],
                skipped_count=summary["skipped_count"],
                error_count=summary["error_count"],
                warning_count=summary["warning_count"],
                warnings=summary["warnings"],
            )
            message = f"自动检测打卡链接完成：写入 {summary['updated_count']} 条"
            if summary["error_count"]:
                message += f"，{summary['error_count']} 条异常"
            _finish_clockin_link_detection_run(run_id, "completed", message=message)
    except Exception as exc:
        _finish_clockin_link_detection_run(
            run_id,
            "failed",
            message="自动检测打卡链接失败",
            error_message=str(exc.detail if isinstance(exc, HTTPException) else exc),
        )

# Local Job calls the same application used by the legacy HTTP export.
run_clockin_link_detection_job = _run_clockin_link_detection_background
