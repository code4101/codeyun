"""Attendance browser dispatch: select the configured device and call its established runtime."""
from __future__ import annotations

import json
import os
import re
from backend.core.attendance.service import (
    get_attendance_course_data_flow_config,
    get_attendance_course_data_step_effective_device_entry_id,
    get_attendance_service_extra_config,
    get_or_create_attendance_service_config,
)
from backend.core.notes.sheet_document import _normalize_sheet_text
from backend.models import (
    User,
    UserDevice,
)
from fastapi import HTTPException
from pathlib import Path
from sqlmodel import (
    Session,
    select,
)
from typing import Any


NOTE_SHEET_REGISTRATION_USER_BROWSER_DEVICE_NAME = os.environ.get(
    "CODEYUN_NOTE_SHEET_USER_BROWSER_DEVICE_NAME",
    "codepc_mf",
)


NOTE_SHEET_REGISTRATION_USER_BROWSER_TIMEOUT_SECONDS = os.environ.get(
    "CODEYUN_NOTE_SHEET_USER_BROWSER_TIMEOUT_SECONDS",
    "900",
)


NOTE_SHEET_CLOCKIN_LINK_DETECTION_TIMEOUT_SECONDS = os.environ.get(
    "CODEYUN_NOTE_SHEET_CLOCKIN_LINK_TIMEOUT_SECONDS",
    "600",
)


def _registration_user_browser_timeout_seconds() -> float:
    try:
        return max(float(NOTE_SHEET_REGISTRATION_USER_BROWSER_TIMEOUT_SECONDS), 1.0)
    except (TypeError, ValueError):
        return 900.0


def _build_remote_device_headers(entry: UserDevice) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {entry.token}",
        "X-Device-Token": entry.token,
    }


def _resolve_registration_browser_device(
    session: Session,
    current_user: User,
) -> UserDevice:
    config = get_or_create_attendance_service_config(session)
    data_flow_config = get_attendance_course_data_flow_config(session)
    configured_entry_id = _normalize_sheet_text(
        get_attendance_course_data_step_effective_device_entry_id(
            config,
            data_flow_config,
            1,
        )
    )
    if configured_entry_id:
        entry = session.get(UserDevice, configured_entry_id)
        if entry is None:
            raise HTTPException(status_code=400, detail="考勤配置的执行设备不存在，请在考勤配置页重新选择")
        if not entry.is_active:
            raise HTTPException(status_code=400, detail="考勤配置的执行设备已停用，请在考勤配置页重新选择")
    else:
        target_name = _normalize_sheet_text(NOTE_SHEET_REGISTRATION_USER_BROWSER_DEVICE_NAME)
        statement = select(UserDevice).where(
            UserDevice.user_id == current_user.id,
            UserDevice.is_active == True,  # noqa: E712
        )
        entry = next(
            (
                item
                for item in session.exec(statement).all()
                if item.name == target_name or item.device_id == target_name
            ),
            None,
        )
        if entry is None:
            raise HTTPException(status_code=400, detail=f"未找到可用的考勤浏览器设备：{target_name}")

    if entry.mode not in {"local", "remote"} or not _normalize_sheet_text(entry.server_url):
        raise HTTPException(status_code=400, detail="考勤浏览器设备缺少可调用的 CodeYun 地址，请选择 codepc_mf")
    if not _normalize_sheet_text(entry.token):
        raise HTTPException(status_code=400, detail="考勤浏览器设备缺少访问令牌，请检查设备清单配置")
    return entry


def _lookup_registration_users_with_attendance_browser(
    session: Session,
    current_user: User,
    *,
    course_name: str,
    shop_id: int,
    items: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    if not items:
        return {}

    entry = _resolve_registration_browser_device(session, current_user)
    server_url = _normalize_sheet_text(entry.server_url).rstrip("/")
    payload = {
        "course_name": course_name,
        "course_product_name": "",
        "shop_id": shop_id,
        "close_browser": True,
        "items": [
            {
                "key": _normalize_sheet_text(item.get("key")),
                "names": [text for text in item.get("names", []) if _normalize_sheet_text(text)],
                "phones": [text for text in item.get("phones", []) if _normalize_sheet_text(text)],
            }
            for item in items
        ],
    }

    try:
        import requests

        with requests.Session() as request_session:
            request_session.trust_env = False
            response = request_session.post(
                f"{server_url}/api/device-control/attendance/user-match/lookup",
                json=payload,
                headers=_build_remote_device_headers(entry),
                timeout=_registration_user_browser_timeout_seconds(),
            )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"调用 {entry.name} 小鹅通回查失败：{exc}") from exc

    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except Exception:
            detail = response.text.strip()
        raise HTTPException(status_code=502, detail=detail or f"{entry.name} 小鹅通回查失败，HTTP {response.status_code}")

    try:
        data = response.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"{entry.name} 小鹅通回查返回了无法解析的响应") from exc

    result_map: dict[str, dict[str, Any]] = {}
    result_items = data.get("results") if isinstance(data, dict) else []
    if not isinstance(result_items, list):
        result_items = []
    for item in result_items:
        if not isinstance(item, dict):
            continue
        key = _normalize_sheet_text(item.get("key"))
        if key:
            result_map[key] = item
    return result_map


def _lookup_registration_orders_with_attendance_browser(
    session: Session,
    current_user: User,
    *,
    order_ids: list[str],
) -> list[dict[str, Any]]:
    if not order_ids:
        return []

    entry = _resolve_registration_browser_device(session, current_user)
    server_url = _normalize_sheet_text(entry.server_url).rstrip("/")
    extra_config = get_attendance_service_extra_config(session)
    payload = {
        "action": "inspect",
        "rows": [{"微信支付订单号": order_id, "商户订单号": order_id} for order_id in order_ids],
        "login_users": list(extra_config.get("scan_reminder_users") or []),
        "lookup_mode": "browser_only",
    }

    try:
        import requests

        with requests.Session() as request_session:
            request_session.trust_env = False
            response = request_session.post(
                f"{server_url}/api/device-control/attendance/order/execute",
                json=payload,
                headers=_build_remote_device_headers(entry),
                timeout=600,
            )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"调用 {entry.name} 实时查单失败：{exc}") from exc

    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except Exception:
            detail = response.text.strip()
        raise HTTPException(status_code=502, detail=detail or f"{entry.name} 实时查单失败，HTTP {response.status_code}")

    try:
        data = response.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"{entry.name} 实时查单返回了无法解析的响应") from exc

    rows = data.get("rows") if isinstance(data, dict) else []
    if not isinstance(rows, list):
        rows = []
    result_rows: list[dict[str, Any]] = []
    for index in range(len(order_ids)):
        row = rows[index] if index < len(rows) else {}
        result_rows.append(dict(row) if isinstance(row, dict) else {})
    return result_rows


def _clockin_link_detection_timeout_seconds() -> float:
    try:
        return max(float(NOTE_SHEET_CLOCKIN_LINK_DETECTION_TIMEOUT_SECONDS), 30.0)
    except (TypeError, ValueError):
        return 600.0


def _detect_clockin_links_with_attendance_browser(
    session: Session,
    current_user: User,
    *,
    root_url: str,
    targets: list[str],
    provider_id: str,
    model: str,
) -> dict[str, Any]:
    entry = _resolve_registration_browser_device(session, current_user)
    server_url = _normalize_sheet_text(entry.server_url).rstrip("/")
    payload = {
        "root_url": root_url,
        "targets": targets,
        "provider_id": provider_id,
        "model": model,
        "close_tabs": True,
    }
    try:
        import requests

        with requests.Session() as request_session:
            request_session.trust_env = False
            response = request_session.post(
                f"{server_url}/api/device-control/attendance/clockin-links/detect",
                json=payload,
                headers=_build_remote_device_headers(entry),
                timeout=_clockin_link_detection_timeout_seconds(),
            )
    except Exception as exc:
        try:
            return _detect_clockin_links_with_remote_python_run(
                entry,
                root_url=root_url,
                targets=targets,
                provider_id=provider_id,
                model=model,
            )
        except HTTPException as fallback_exc:
            raise HTTPException(
                status_code=502,
                detail=f"调用 {entry.name} 自动检测打卡链接失败：{exc}；python-run 兜底也失败：{fallback_exc.detail}",
            ) from exc

    if response.status_code in {404, 405}:
        return _detect_clockin_links_with_remote_python_run(
            entry,
            root_url=root_url,
            targets=targets,
            provider_id=provider_id,
            model=model,
        )

    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except Exception:
            detail = response.text.strip()
        raise HTTPException(status_code=502, detail=detail or f"{entry.name} 自动检测打卡链接失败，HTTP {response.status_code}")

    try:
        data = response.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"{entry.name} 自动检测打卡链接返回了无法解析的响应") from exc
    return dict(data) if isinstance(data, dict) else {}


def _detect_clockin_links_with_remote_python_run(
    entry: UserDevice,
    *,
    root_url: str,
    targets: list[str],
    provider_id: str,
    model: str,
) -> dict[str, Any]:
    detector_path = Path(__file__).resolve().parents[1] / "core" / "clockin_link_detector.py"
    try:
        detector_source = detector_path.read_text(encoding="utf-8")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"无法读取打卡链接探测脚本：{exc}") from exc

    script = (
        "import json\n"
        f"_source = {json.dumps(detector_source)}\n"
        "_ns = {}\n"
        "exec(_source, _ns)\n"
        "result = _ns['detect_clockin_links_browser'](\n"
        f"    root_url={json.dumps(root_url, ensure_ascii=False)},\n"
        f"    targets={json.dumps(targets, ensure_ascii=False)},\n"
        f"    provider_id={json.dumps(provider_id, ensure_ascii=False)},\n"
        f"    model={json.dumps(model, ensure_ascii=False)},\n"
        "    close_tabs=True,\n"
        ")\n"
        "print(json.dumps(result, ensure_ascii=False))\n"
    )
    server_url = _normalize_sheet_text(entry.server_url).rstrip("/")
    try:
        import requests

        with requests.Session() as request_session:
            request_session.trust_env = False
            response = request_session.post(
                f"{server_url}/api/device-control/python-runs",
                json={
                    "mode": "script",
                    "script": script,
                    "timeout": int(_clockin_link_detection_timeout_seconds()),
                },
                headers=_build_remote_device_headers(entry),
                timeout=_clockin_link_detection_timeout_seconds() + 30,
            )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"调用 {entry.name} python-run 检测打卡链接失败：{exc}") from exc

    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except Exception:
            detail = response.text.strip()
        raise HTTPException(status_code=502, detail=detail or f"{entry.name} python-run 检测打卡链接失败，HTTP {response.status_code}")

    try:
        payload = response.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"{entry.name} python-run 返回了无法解析的响应") from exc
    if payload.get("status") != "completed" or payload.get("returncode") not in (0, None):
        error = _normalize_sheet_text(payload.get("error")) or _normalize_sheet_text(payload.get("stderr"))
        raise HTTPException(status_code=502, detail=error or f"{entry.name} python-run 检测打卡链接未成功")
    stdout = _normalize_sheet_text(payload.get("stdout"))
    try:
        return json.loads(stdout)
    except Exception as exc:
        match = re.search(r"\{.*\}", stdout, re.S)
        if match:
            try:
                return json.loads(match.group(0))
            except Exception:
                pass
        raise HTTPException(status_code=502, detail=f"{entry.name} python-run 检测结果不是有效 JSON") from exc
