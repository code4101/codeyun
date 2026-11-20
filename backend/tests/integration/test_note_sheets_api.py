from __future__ import annotations

import io
import json
import pytest
import sys
import time
from datetime import date
from pathlib import Path
from urllib.parse import unquote

from openpyxl import Workbook, load_workbook
from sqlmodel import Session, select

from backend.api.routes.notes import note_sheets as note_sheets_api
from backend.core.attendance import registration_detection, registration_matching
from backend.app import app
from backend.core.access.auth import get_current_user_from_token, get_optional_current_user_from_token
from backend.core.access.feature_access import FEATURE_ACCESS_SUBJECT_USER, save_feature_access_policy_overrides
from backend.core.ai.chat_user_config import save_user_ai_chat_provider_config
from backend.core.attendance.service import update_attendance_course_data_flow_config
from backend.migrations.manager import (
    v29_migrate_attendance_course_sheets_to_notes_workbook,
    v30_add_numeric_sheet_and_workbook_ids,
)
from backend.core.resources.sheet_identity import allocate_new_sheet_identity
from backend.models import AttendanceWjxDataEntry, ResourceAccessGrant, SheetDocument, SheetPageSnapshot, User, UserDevice, WorkbookDocument, WorkbookSheetLink


def _override_user(user: User) -> None:
    app.dependency_overrides[get_current_user_from_token] = lambda: user
    app.dependency_overrides[get_optional_current_user_from_token] = lambda: user


def _clear_user_override() -> None:
    app.dependency_overrides.pop(get_current_user_from_token, None)
    app.dependency_overrides.pop(get_optional_current_user_from_token, None)


def _create_user(session: Session, *, username: str, nickname: str = "", is_superuser: bool = False) -> User:
    user = User(
        username=username,
        nickname=nickname,
        email=f"{username}@example.com",
        hashed_password="pw",
        is_active=True,
        is_superuser=is_superuser,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def test_registration_browser_device_prefers_mf_data_flow_over_legacy_execution_device(session):
    user = _create_user(session, username="note-sheet-mf-browser-device-user")
    mf = UserDevice(
        user_id=user.id,
        device_id="mf-device",
        name="codepc_mf",
        mode="local",
        server_url="http://localhost:8000",
        token="mf-token",
    )
    mi15 = UserDevice(
        user_id=user.id,
        device_id="mi15-device",
        name="codepc_mi15",
        mode="remote",
        server_url="http://192.168.31.15:8000",
        token="mi15-token",
    )
    session.add(mf)
    session.add(mi15)
    session.commit()
    session.refresh(mf)
    session.refresh(mi15)

    service_config = note_sheets_api.get_or_create_attendance_service_config(session, actor=user)
    service_config.execution_device_entry_id = mi15.entry_id
    session.add(service_config)
    session.commit()
    update_attendance_course_data_flow_config(
        session,
        browser_device_entry_id=mf.entry_id,
        data_device_entry_id=mf.entry_id,
    )

    resolved = note_sheets_api._resolve_registration_browser_device(session, user)

    assert resolved.entry_id == mf.entry_id
    assert resolved.mode == "local"


def _configure_system_deepseek(session: Session) -> None:
    system_account = session.exec(
        select(User).where(User.username == "code4101")
    ).first()
    if system_account is None:
        system_account = _create_user(
            session,
            username="code4101",
            is_superuser=True,
        )
    save_user_ai_chat_provider_config(
        session,
        system_account.id,
        "deepseek",
        api_key="sk-system-deepseek-test",
    )


def test_attendance_course_script_dir_candidates_include_formal_xlproject_course_dir(monkeypatch, tmp_path: Path):
    course_dir = tmp_path / "xlproject" / "src" / "xlsln" / "kq5034" / "courses"
    course_dir.mkdir(parents=True)

    legacy_default = tmp_path / "legacy-kq5034" / "courses"
    monkeypatch.setattr(note_sheets_api, "ATTENDANCE_COURSE_SCRIPT_DIR_DEFAULT", legacy_default)
    monkeypatch.setattr(note_sheets_api, "ATTENDANCE_COURSE_SCRIPT_DIR", legacy_default)
    monkeypatch.setattr(note_sheets_api, "ATTENDANCE_XLPROJECT_SRC_DIR", tmp_path / "xlproject" / "src")

    candidates = note_sheets_api._attendance_course_script_dir_candidates()

    assert course_dir in candidates
    assert legacy_default not in candidates


def _grant_feature_access(session: Session, *, user_id: int, feature_key: str) -> None:
    save_feature_access_policy_overrides(
        session,
        subject_type=FEATURE_ACCESS_SUBJECT_USER,
        subject_user_id=user_id,
        overrides={feature_key: "allow"},
    )


def test_sheet_summary_serializes_legacy_datetime_string_timestamp():
    document = SheetDocument(
        numeric_id=1001,
        scope="test",
        sheet_key="timestamp-string",
        title="时间戳兼容",
        document_json={"columns": [], "rows": []},
        created_at="2026-06-30 13:53:24",
        updated_at="2026-06-30 13:53:24",
    )

    payload = note_sheets_api._serialize_sheet_summary(document)

    assert payload["created_at"] > 0
    assert payload["updated_at"] > 0


def _assert_pagination_contains(actual: dict, expected: dict) -> None:
    for key, value in expected.items():
        assert actual[key] == value


def test_registration_sheet_header_normalizer_clears_merged_header_state() -> None:
    document_json = {
        "schema_version": 1,
        "columns": ["分组", "序号", "备注", "提交时间", "姓名", "微信昵称"],
        "rows": [["一组", "1_01", "", "2026/07/01", "甲", "甲甲"]],
        "grid_rows": [
            ["", "", "分组", "", "", "序号"],
            ["", "", "导入excel", "", "新增学员", ""],
            ["一组", "1_01", "", "2026/07/01", "甲", "甲甲"],
        ],
        "data_start_row": 2,
        "field_row_index": 0,
        "header_groups": [[{"label": "分组", "colspan": 5}, {"label": "序号", "colspan": 2}]],
        "merged_cells": [{"row": 0, "col": 0, "rowspan": 1, "colspan": 5}],
    }

    normalized, changed = note_sheets_api._normalize_registration_sheet_header_document(document_json)

    assert changed is True
    assert normalized["header_groups"] == []
    assert normalized["merged_cells"] == []
    assert normalized["grid_rows"][0] == normalized["columns"]
    assert normalized["columns"][:5] == ["分组", "序号", "备注", "海外", "提交时间"]
    assert normalized["grid_rows"][1][normalized["columns"].index("备注")] == "导入excel"
    assert normalized["data_start_row"] == 2
    assert normalized["field_row_index"] == 0


def test_registration_sheet_header_normalizer_upgrades_legacy_one_row_protocol() -> None:
    columns = [
        "组号", "序号", "备注", "提交时间", "姓名", "微信昵称", "手机号", "错误手机号",
        "微信支付订单号", "订单日期", "商户订单号", "订单金额", "已返款", "用户ID", "匹配得分", "参考信息",
    ]
    document_json = {
        "schema_version": 1,
        "columns": columns,
        "rows": [["1组", "1_01", "", "2026/07/01", "甲", "甲甲", "13800000000", "", "420001", "202607", "", "939", "0", "u1", "90", ""]],
        "grid_rows": [columns, ["1组", "1_01", "", "2026/07/01", "甲", "甲甲", "13800000000", "", "420001", "202607", "", "939", "0", "u1", "90", ""]],
        "data_start_row": 1,
        "field_row_index": 0,
        "cell_meta": {},
        "column_configs": {"手机号": {"text_rule": "phone"}},
        "view_settings": {"column_note_display": "hover", "row_marker_origin": "data"},
    }

    normalized, changed = note_sheets_api._normalize_registration_sheet_protocol_document(document_json)

    assert changed is True
    assert normalized["data_start_row"] == 2
    assert normalized["columns"][:5] == ["分组", "序号", "备注", "海外", "提交时间"]
    assert normalized["columns"].index("关联用户ID") == normalized["columns"].index("参考信息") + 1
    assert normalized["columns"][-1] == "已返款"
    assert normalized["rows"][0][normalized["columns"].index("姓名")] == "甲"
    assert normalized["rows"][0][-1] == "0"
    assert normalized["grid_rows"][1][normalized["columns"].index("参考信息")] == "其他备注"
    assert normalized["cell_meta"][f'1:{normalized["columns"].index("微信支付订单号")}']["action"]["type"] == "registration_order_match"
    assert normalized["column_configs"]["已返款"]["hidden"] is True
    assert normalized["view_settings"]["column_note_display"] == "row"
    assert normalized["view_settings"]["row_marker_origin"] == "sheet"

    stable, stable_changed = note_sheets_api._normalize_registration_sheet_protocol_document(normalized)
    assert stable_changed is False
    assert stable == normalized


def test_normalize_attendance_refund_note_removes_duplicate_period_label() -> None:
    assert note_sheets_api._normalize_attendance_current_refund_note(
        "第3天返款\n最近运行更新时间：\n2026/06/03 07:18:34,6"
    ) == "2026/06/03 07:18:34,6"
    assert note_sheets_api._normalize_attendance_current_refund_note(
        "第6天返款最近运行更新时间： 2026/06/06 07:40:41,6"
    ) == "2026/06/06 07:40:41,6"
    assert note_sheets_api._normalize_attendance_current_refund_note(
        "网课第6天返款 最近运行更新时间：\n2026/06/06 07:40:41,6"
    ) == "2026/06/06 07:40:41,6"
    assert note_sheets_api._normalize_attendance_current_refund_note(
        "念住闯关每日返款\n最近运行更新时间：\n2026/06/03 07:11:38,6"
    ) == "2026/06/03 07:11:38,6"
    assert note_sheets_api._normalize_attendance_current_refund_note(
        "最近运行更新时间：\n待首次同步"
    ) == "待首次同步"


def test_attendance_formula_normalizer_does_not_touch_non_dual_clockin_config_row() -> None:
    columns = ["视频应返款", "打卡应返款", "总应返款", "已返款", "订单金额", "当前应返款", "打卡数"]
    document = {
        "schema_version": 1,
        "columns": columns,
        "rows": [[0, 0, 0, 620, 0, 0, ""]],
        "grid_rows": [
            [""] * len(columns),
            columns,
            ["", "", "", '="第"&返款周期&"天"', 620, "2026/06/04 11:00:46,6", ""],
            [0, 0, 0, 620, 0, 0, ""],
        ],
        "data_start_row": 3,
        "field_row_index": 1,
    }

    normalized, changed_count = note_sheets_api._normalize_attendance_dual_clockin_refund_formulas(document)

    assert changed_count == 0
    assert normalized["grid_rows"][2][columns.index("已返款")] == '="第"&返款周期&"天"'
    assert normalized["grid_rows"][2][columns.index("订单金额")] == 620


def test_attendance_formula_normalizer_removes_refund_label_from_config_row() -> None:
    columns = ["共学打卡", "共修打卡", "打卡应返款", "总应返款", "已返款", "订单金额", "当前应返款"]
    document = {
        "schema_version": 1,
        "columns": columns,
        "rows": [[1, 1, "=IF(AND(A4>0,B4>0),30,0)", "=C4", 110, 499, 0]],
        "grid_rows": [
            [""] * len(columns),
            columns,
            ["", "", "", "", '="第"&返款周期&"天"', 499, "第6天返款最近运行更新时间： 2026/06/06 07:40:41,6"],
            [1, 1, "=IF(AND(A4>0,B4>0),30,0)", "=C4", 110, 499, 0],
        ],
        "data_start_row": 3,
        "field_row_index": 1,
    }

    normalized, changed_count = note_sheets_api._normalize_attendance_dual_clockin_refund_formulas(document)

    assert changed_count >= 1
    assert normalized["grid_rows"][2][columns.index("已返款")] == '="第"&返款周期&"周"'
    assert normalized["grid_rows"][2][columns.index("当前应返款")] == "2026/06/06 07:40:41,6"


def test_attendance_formula_normalizer_caps_only_colearn_by_current_refund_period() -> None:
    columns = ["视频应返款", "打卡应返款", "总应返款", "已返款", "订单金额", "当前应返款", "共学打卡", "共修打卡"]
    document = {
        "schema_version": 1,
        "columns": columns,
        "rows": [[450, "=MIN(G4,$E$3)*5+MIN(H4,$E$3)*5", "=A4+B4", 640, 895, -85, 11, 10]],
        "grid_rows": [
            [""] * len(columns),
            columns,
            ["49课*15元=735元", "", "", "第9周", 895, "", "16次*每次5元=80元", "16周*每周5元=80元"],
            [450, "=MIN(G4,$E$3)*5+MIN(H4,$E$3)*5", "=A4+B4", 640, 895, -85, 11, 10],
        ],
        "data_start_row": 3,
        "field_row_index": 1,
        "formula_reference_origin": "sheet_v2",
    }

    normalized, changed_count = note_sheets_api._normalize_attendance_dual_clockin_refund_formulas(document)

    assert changed_count >= 1
    assert normalized["rows"][0][1] == (
        "=MIN(IFERROR(VALUE(G4),0),16,IFERROR(VALUE(MID($D$3,2,LEN($D$3)-2)),0))*5"
        "+MIN(IFERROR(VALUE(H4),0),16)*5"
    )


def test_attendance_formula_normalizer_removes_refund_label_without_dual_clockin_columns() -> None:
    columns = ["完成视频数", "视频应返款", "打卡应返款", "总应返款", "已返款", "订单金额", "当前应返款"]
    document = {
        "schema_version": 1,
        "columns": columns,
        "rows": [[5, 80, 30, 110, 110, 499, 0]],
        "grid_rows": [
            [""] * len(columns),
            columns,
            ["", "", "", "", "第6天", 499, "第6天返款最近运行更新时间： 2026/06/06 07:40:41,6"],
            [5, 80, 30, 110, 110, 499, 0],
        ],
        "data_start_row": 3,
        "field_row_index": 1,
    }

    normalized, changed_count = note_sheets_api._normalize_attendance_dual_clockin_refund_formulas(document)

    assert changed_count == 1
    assert normalized["grid_rows"][2][columns.index("当前应返款")] == "2026/06/06 07:40:41,6"


def test_attendance_managed_refund_formula_normalizer_keeps_video_refund_materialized() -> None:
    columns = ["姓名", "完成视频数", "视频应返款", "打卡应返款", "总应返款", "已返款", "订单金额", "当前应返款", "打卡数", "第01课"]
    document = {
        "schema_version": 1,
        "columns": columns,
        "rows": [["甲", 1, 19, 0, 0, 0, 499, 0, 0, "当堂完成"]],
        "grid_rows": [
            [""] * len(columns),
            columns,
            ["", "", "", "", "", 0, 499, "", "", ""],
            ["甲", 1, 19, 0, 0, 0, 499, 0, 0, "当堂完成"],
        ],
        "data_start_row": 3,
        "field_row_index": 1,
        "formula_reference_origin": "sheet_v2",
    }

    normalized, changed_count = note_sheets_api._normalize_attendance_managed_refund_formulas(document)

    assert changed_count >= 1
    row = normalized["rows"][0]
    assert row[columns.index("完成视频数")] == '=COUNTIF(J4,"*完成*")+COUNTIF(J4,"*回放*")'
    assert row[columns.index("视频应返款")] == 19
    assert row[columns.index("总应返款")] == "=IF(G4>0,MIN(MAX(IFERROR(C4+D4+G4-IF($G$3>0,$G$3,G4),0),0),G4),0)"


def test_course_template_runtime_header_values_reset_entity_and_defined_names() -> None:
    columns = ["已返款", "订单金额", "当前应返款"]
    document = {
        "schema_version": 1,
        "columns": columns,
        "grid_rows": [
            ["", "", ""],
            columns,
            ["第29天", "499", "2026/06/26 07:34:52,6"],
        ],
        "data_start_row": 3,
        "field_row_index": 1,
        "defined_names": [
            {
                "name": "返款周期",
                "formula": "=INT(TODAY()-DATE(2026,5,31))",
            },
        ],
        "column_configs": {
            "当前应返款": {
                "value_type": "number",
                "note": "2026/06/26 07:34:52,6",
            },
        },
        "entity_columns": [
            {"id": "col_refunded", "header": "已返款"},
            {"id": "col_amount", "header": "订单金额"},
            {"id": "col_current", "header": "当前应返款"},
        ],
        "entity_rows": [
            {"id": "header_group", "kind": "header_group"},
            {"id": "field", "kind": "field"},
            {"id": "field_note", "kind": "field_note"},
        ],
        "entity_cells": {
            "field_note": {
                "col_refunded": {"value": "第29天", "style": {"background_color": "#D9D9D9"}},
                "col_current": {"value": "2026/06/26 07:34:52,6", "style": {"background_color": "#D8D8D8"}},
            },
        },
    }

    adapted = note_sheets_api._adapt_course_template_header_dates(
        document,
        source_owner_key="20260601-jueguan-47",
        target_owner_key="20260701-jueguan-48",
    )
    reset = note_sheets_api._reset_course_template_runtime_header_values(adapted)

    assert reset["defined_names"][0]["formula"] == "=INT(TODAY()-DATE(2026,6,30))"
    assert reset["grid_rows"][2][0] == '="第"&返款周期&"天"'
    assert reset["grid_rows"][2][2] == ""
    assert reset["column_configs"]["已返款"] == {"value_type": "number"}
    assert reset["column_configs"]["当前应返款"] == {"value_type": "number"}
    assert reset["entity_cells"]["field_note"]["col_refunded"]["value"] == '="第"&返款周期&"天"'
    assert reset["entity_cells"]["field_note"]["col_current"]["value"] == ""


def test_course_template_refund_header_styles_include_current_refund_entity_cells() -> None:
    columns = ["完成视频数", "视频应返款", "订单金额", "当前应返款", "打卡数"]
    document = {
        "columns": columns,
        "grid_rows": [
            ["返款总计", "", "", "", "打卡"],
            columns,
            ["", "", "620", "", "只统计正课的打卡次数！！！"],
        ],
        "data_start_row": 3,
        "field_row_index": 1,
        "cell_meta": {
            "0:3": {"style": {"background_color": "#FFE699"}},
            "1:3": {"style": {"background_color": "#FFF2CC", "text_color": "#0000FF"}},
            "2:3": {"style": {"background_color": "#D8D8D8", "text_color": "#FF0000"}},
        },
        "entity_columns": [
            {"id": "col_video_count", "header": "完成视频数"},
            {"id": "col_video_refund", "header": "视频应返款"},
            {"id": "col_amount", "header": "订单金额"},
            {"id": "col_current", "header": "当前应返款"},
            {"id": "col_clockin", "header": "打卡数"},
        ],
        "entity_rows": [
            {"id": "header_group", "kind": "header_group"},
            {"id": "field", "kind": "field"},
            {"id": "field_note", "kind": "field_note"},
        ],
        "entity_cells": {
            "header_group": {
                "col_current": {"value": "", "style": {"background_color": "#FFE699"}},
            },
            "field": {
                "col_current": {"value": "当前应返款", "style": {"background_color": "#FFF2CC", "text_color": "#0000FF"}},
            },
            "field_note": {
                "col_current": {"value": "", "style": {"background_color": "#D8D8D8", "text_color": "#FF0000"}},
            },
        },
    }

    normalized = note_sheets_api._normalize_course_template_refund_header_styles(document)

    assert normalized["cell_meta"]["0:3"]["style"] == {"background_color": "#FFBA84"}
    assert normalized["cell_meta"]["1:3"]["style"] == {"background_color": "#FFDCC4"}
    assert normalized["cell_meta"]["2:3"]["style"] == {"background_color": "#D8D8D8"}
    assert normalized["entity_cells"]["header_group"]["col_current"]["style"] == {"background_color": "#FFBA84"}
    assert normalized["entity_cells"]["field"]["col_current"]["style"] == {"background_color": "#FFDCC4"}
    assert normalized["entity_cells"]["field_note"]["col_current"]["style"] == {"background_color": "#D8D8D8"}


def test_attendance_public_finance_ui_is_hidden_without_removing_internal_columns() -> None:
    columns = [
        "分组",
        "学号",
        "姓名",
        "完成视频数",
        "视频应返款",
        "打卡应返款",
        "总应返款",
        "已返款",
        "订单金额",
        "当前应返款",
        "打卡数",
    ]
    document = {
        "columns": columns,
        "grid_rows": [
            ["用户信息", "", "", "返款总计（每天更新）", "", "", "", "", "", "", "打卡"],
            columns,
            ["", "考勤返款常见问题解答", "", "视频返款规则", "", "", "反馈问题", "返款周期", "620", "", "只统计正课"],
        ],
        "data_start_row": 3,
        "field_row_index": 1,
        "header_groups": [[
            {"label": "用户信息", "colspan": 3},
            {"label": "返款总计（每天更新）", "colspan": 7},
            {"label": "打卡", "colspan": 1},
        ]],
        "column_configs": {
            "学号": {"note": "考勤返款常见问题解答"},
            "完成视频数": {"value_type": "number", "note": "视频返款规则"},
            "已返款": {"value_type": "number", "note": "返款周期"},
        },
        "merged_cells": [
            {"row": 0, "col": 3, "rowspan": 1, "colspan": 7},
            {"row": 2, "col": 1, "rowspan": 1, "colspan": 2},
            {"row": 2, "col": 3, "rowspan": 1, "colspan": 2},
        ],
        "entity_columns": [
            {"id": f"col_{index}", "header": header}
            for index, header in enumerate(columns)
        ],
        "entity_rows": [
            {"id": "header_group", "kind": "header_group"},
            {"id": "field", "kind": "field"},
            {"id": "field_note", "kind": "field_note"},
        ],
        "entity_cells": {
            "header_group": {"col_3": {"value": "返款总计（每天更新）"}},
            "field_note": {
                "col_1": {"value": "考勤返款常见问题解答"},
                "col_3": {"value": "视频返款规则"},
            },
        },
    }

    normalized = note_sheets_api._hide_attendance_public_finance_ui(document)

    assert note_sheets_api._attendance_public_finance_ui_hidden(normalized)
    assert normalized["columns"] == columns
    for header in note_sheets_api.NOTE_SHEET_ATTENDANCE_PUBLIC_FINANCE_COLUMNS:
        assert normalized["column_configs"][header]["hidden"] is True
    assert normalized["column_configs"].get("学号", {}).get("note") is None
    assert normalized["column_configs"]["完成视频数"]["note"] == "完成视频数按各课视频完成标准累计。"
    assert normalized["column_configs"]["打卡数"]["note"] == "按课程规则累计有效打卡次数。"
    assert normalized["grid_rows"][0][3] == "学习完成情况"
    assert normalized["grid_rows"][2][1] == ""
    assert normalized["grid_rows"][2][3] == "完成视频数按各课视频完成标准累计。"
    assert normalized["grid_rows"][2][10] == "按课程规则累计有效打卡次数。"
    assert normalized["header_groups"][0][1]["label"] == "学习完成情况"
    assert normalized["entity_cells"]["header_group"]["col_3"]["value"] == "学习完成情况"
    assert normalized["entity_cells"]["field_note"]["col_1"]["value"] == ""
    assert not any(
        (merged["row"], merged["col"]) in {(0, 3), (2, 1), (2, 3)}
        for merged in normalized["merged_cells"]
    )


def test_fanbei_course_clones_always_hide_public_finance_ui() -> None:
    assert note_sheets_api._course_attendance_public_finance_ui_hidden(
        {},
        course_title="20260809梵呗初阶",
        owner_key="20260809-fanbei",
    )
    assert not note_sheets_api._course_attendance_public_finance_ui_hidden(
        {},
        course_title="第49届觉观",
        owner_key="20260801-jueguan-49",
    )


def test_attendance_week_header_layout_follows_current_week_spans_and_titles() -> None:
    columns = ["分组", "第1课", "止观资粮道 3.1-3.5（合并）", "佛教史·世界史 2", "佛教史·世界史 3", "止观前行方便 4.1安般法（上）"]
    document = {
        "columns": columns,
        "grid_rows": [
            ["用户信息", "第1周", "", "", "第2周", ""],
            columns,
            ["", "", "", "", "", ""],
        ],
        "data_start_row": 3,
        "field_row_index": 1,
        "merged_cells": [
            {"row": 0, "col": 1, "rowspan": 1, "colspan": 3},
            {"row": 0, "col": 4, "rowspan": 1, "colspan": 2},
        ],
        "column_widths": [88, 88, 88, 88, 88, 88],
        "column_configs": {
            columns[2]: {"header_background_color": "#E2F0D9"},
            columns[3]: {"header_background_color": "#E2F0D9"},
        },
        "cell_meta": {
            "0:1": {"style": {"background_color": "#ED7D31"}},
            "0:4": {"style": {"background_color": "#4472C4"}},
            "1:1": {"style": {"background_color": "#F4B183", "text_color": "#0000FF"}},
            "1:2": {"style": {"background_color": "#F4B183", "text_color": "#0000FF"}},
            "1:3": {"style": {"background_color": "#8EA9DB", "text_color": "#0000FF"}},
            "1:4": {"style": {"background_color": "#8EA9DB", "text_color": "#0000FF"}},
        },
        "entity_columns": [
            {"id": f"col_{index}", "header": header}
            for index, header in enumerate(columns)
        ],
        "entity_rows": [
            {"id": "header_group", "kind": "header_group"},
            {"id": "field", "kind": "field"},
            {"id": "field_note", "kind": "field_note"},
        ],
        "entity_cells": {
            "header_group": {
                "col_1": {"value": "第1周", "style": {"background_color": "#ED7D31"}},
                "col_4": {"value": "第2周", "style": {"background_color": "#4472C4"}},
            },
            "field": {
                "col_1": {"value": columns[1], "style": {"background_color": "#F4B183", "text_color": "#0000FF"}},
                "col_2": {"value": columns[2], "style": {"background_color": "#F4B183", "text_color": "#0000FF"}},
                "col_3": {"value": columns[3], "style": {"background_color": "#8EA9DB", "text_color": "#0000FF"}},
                "col_4": {"value": columns[4], "style": {"background_color": "#8EA9DB", "text_color": "#0000FF"}},
            },
        },
    }

    normalized, summary = note_sheets_api._normalize_attendance_week_header_layout(document)

    assert summary == {"week_groups": 2, "lesson_columns": 5, "expanded_columns": 4}
    assert normalized["column_widths"][2] > 88
    assert normalized["column_widths"][5] > normalized["column_widths"][2]
    assert normalized["cell_meta"]["1:3"]["style"]["background_color"] == "#F4B183"
    assert normalized["entity_cells"]["field"]["col_3"]["style"]["background_color"] == "#F4B183"
    assert normalized["column_configs"][columns[3]]["header_background_color"] == "#F4B183"
    assert normalized["cell_meta"]["1:5"]["style"]["background_color"] == "#8EA9DB"


def test_attendance_refund_faq_cell_gets_standard_link() -> None:
    document = {
        "columns": ["分组", "学号", "姓名"],
        "grid_rows": [
            ["用户信息", "", ""],
            ["分组", "学号", "姓名"],
            ["", "考勤返款常见问题解答", ""],
        ],
        "data_start_row": 3,
        "field_row_index": 1,
        "entity_columns": [
            {"id": "col_group", "header": "分组"},
            {"id": "col_student_id", "header": "学号"},
            {"id": "col_name", "header": "姓名"},
        ],
        "entity_rows": [
            {"id": "header_group", "kind": "header_group"},
            {"id": "field", "kind": "field"},
            {"id": "field_note", "kind": "field_note"},
        ],
        "entity_cells": {
            "field_note": {
                "col_student_id": {
                    "value": "考勤返款常见问题解答",
                    "style": {"background_color": "#D9D9D9"},
                },
            },
        },
    }

    normalized = note_sheets_api._normalize_attendance_refund_faq_link(document)

    assert normalized["grid_rows"][2][1] == {
        "value": "考勤返款常见问题解答",
        "link": {"url": "https://kdocs.cn/l/cmMznDf1i3ye"},
        "style": {"text_color": "#FF0000", "underline": True},
    }
    assert normalized["entity_cells"]["field_note"]["col_student_id"]["value"] == "考勤返款常见问题解答"
    assert normalized["entity_cells"]["field_note"]["col_student_id"]["link"] == {
        "url": "https://kdocs.cn/l/cmMznDf1i3ye",
    }
    assert normalized["entity_cells"]["field_note"]["col_student_id"]["style"] == {
        "background_color": "#D9D9D9",
        "text_color": "#FF0000",
        "underline": True,
    }


def test_attendance_note_row_removes_legacy_export_button() -> None:
    document = {
        "columns": ["分组", "学号", "姓名"],
        "grid_rows": [
            ["用户信息", "", ""],
            ["分组", "学号", "姓名"],
            ["导出excel", "考勤返款常见问题解答", ""],
        ],
        "data_start_row": 3,
        "cell_meta": {
            "2:0": {
                "action": {"type": "attendance_export", "label": "导出excel"},
                "style": {"background_color": "#D8D8D8"},
            },
        },
    }

    normalized = note_sheets_api._repair_attendance_note_row_style(document)

    assert normalized["grid_rows"][2][0] == ""
    assert "action" not in normalized["cell_meta"]["2:0"]
    assert normalized["cell_meta"]["2:0"]["style"]["background_color"] == "#D8D8D8"


def test_attendance_total_refund_note_gets_feedback_link() -> None:
    document = {
        "columns": ["视频应返款", "打卡应返款", "总应返款", "已返款"],
        "grid_rows": [
            ["返款总计", "", "", ""],
            ["视频应返款", "打卡应返款", "总应返款", "已返款"],
            ["视频说明", "打卡说明", "点击我-反馈考勤返款数据问题。义工会在下个返款周期前统一处理。", "第1天"],
        ],
        "data_start_row": 3,
        "field_row_index": 1,
        "entity_columns": [
            {"id": "col_video", "header": "视频应返款"},
            {"id": "col_clockin", "header": "打卡应返款"},
            {"id": "col_total", "header": "总应返款"},
            {"id": "col_refunded", "header": "已返款"},
        ],
        "entity_rows": [
            {"id": "header_group", "kind": "header_group"},
            {"id": "field", "kind": "field"},
            {"id": "field_note", "kind": "field_note"},
        ],
        "entity_cells": {
            "field_note": {
                "col_total": {
                    "value": "点击我-反馈考勤返款数据问题。义工会在下个返款周期前统一处理。",
                    "style": {"background_color": "#D8D8D8"},
                },
            },
        },
    }

    normalized = note_sheets_api._normalize_attendance_feedback_link(document)

    assert normalized["grid_rows"][2][2] == {
        "value": "反馈问题",
        "link": {"url": "/attendance-feedback"},
        "style": {"text_color": "#0000FF", "underline": True},
    }
    assert normalized["entity_cells"]["field_note"]["col_total"]["value"] == "反馈问题"
    assert normalized["entity_cells"]["field_note"]["col_total"]["link"] == {"url": "/attendance-feedback"}
    assert normalized["entity_cells"]["field_note"]["col_total"]["style"] == {
        "background_color": "#D8D8D8",
        "text_color": "#0000FF",
        "underline": True,
    }


def test_attendance_template_source_uses_nearest_previous_same_course_type() -> None:
    columns = ["课程类型", "课程名称", "在线考勤表", "课程开始日期"]
    rows = [
        ["念住", "第41届念住", {"value": "第41届念住", "link": {"url": "/workbook/10?sheet=54605"}}, "2026-06-01"],
        ["觉观", "第48届觉观", {"value": "第48届觉观", "link": {"url": "/workbook/14?sheet=58855"}}, "2026-07-01"],
        ["念住", "第42届念住", {"value": "第42届念住", "link": {"url": "/workbook/13?sheet=58848"}}, "2026-07-01"],
    ]

    source = note_sheets_api._find_attendance_template_source_row(
        rows,
        columns=columns,
        course_type="念住",
        target_date=date(2026, 8, 1),
    )

    assert source is not None
    row_index, row, info = source
    assert row_index == 2
    assert row[1] == "第42届念住"
    assert info["date"] == date(2026, 7, 1)


def test_note_sheet_access_user_options_searches_username_and_nickname(client, session):
    manager = _create_user(session, username="sheet-manager", nickname="表格负责人")
    alice = _create_user(session, username="alice", nickname="陈坤泽")
    bob = _create_user(session, username="bob", nickname="momo酱")
    inactive_user = _create_user(session, username="hidden-user", nickname="陈隐藏")
    inactive_user.is_active = False
    session.add(inactive_user)
    session.commit()
    _grant_feature_access(session, user_id=manager.id, feature_key="notes.sheets")
    _override_user(manager)

    try:
        response = client.get("/api/note-sheets/access-users", params={"q": "陈"})
        assert response.status_code == 200
        users = response.json()["users"]
        assert users == [{"id": alice.id, "username": "alice", "nickname": "陈坤泽"}]

        username_response = client.get("/api/note-sheets/access-users", params={"q": "bob"})
        assert username_response.status_code == 200
        assert username_response.json()["users"] == [{"id": bob.id, "username": "bob", "nickname": "momo酱"}]
    finally:
        _clear_user_override()


def test_note_sheet_workbook_mvp_flow(client, session):
    user = _create_user(session, username="note-sheet-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_workbook_response = client.post(
            "/api/note-sheets/workbooks",
            json={"title": "禅宗工作簿"},
        )
        assert create_workbook_response.status_code == 200
        workbook = create_workbook_response.json()
        assert isinstance(workbook["id"], int) and workbook["id"] > 0
        assert workbook["title"] == "禅宗工作簿"
        assert workbook["sheet_count"] == 0

        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook["id"],
                "document_json": {
                    "schema_version": 1,
                    "columns": ["姓名", "手机号"],
                    "rows": [["时秋菊", "15641363033"]],
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet = create_sheet_response.json()
        assert isinstance(sheet["id"], int) and sheet["id"] > 0
        assert sheet["scope"] == "notes"
        assert sheet["title"] == "报名表"
        assert sheet["owner_user_id"] == user.id
        assert sheet["document_json"]["rows"] == [["时秋菊", "15641363033"]]
        assert sheet["workbook_items"] == [{"id": workbook["id"], "title": "禅宗工作簿"}]

        list_workbooks_response = client.get("/api/note-sheets/workbooks")
        assert list_workbooks_response.status_code == 200
        assert list_workbooks_response.json()[0]["sheet_count"] == 1

        list_sheets_response = client.get("/api/note-sheets/sheets")
        assert list_sheets_response.status_code == 200
        assert list_sheets_response.json()[0]["workbook_items"] == [{"id": workbook["id"], "title": "禅宗工作簿"}]
        assert list_sheets_response.json()[0]["version"] == sheet["version"]

        detail_workbook_response = client.get(f"/api/note-sheets/workbooks/{workbook['id']}")
        assert detail_workbook_response.status_code == 200
        assert detail_workbook_response.json()["sheets"][0]["id"] == sheet["id"]
        assert detail_workbook_response.json()["sheets"][0]["version"] == sheet["version"]

        rename_workbook_response = client.put(
            f"/api/note-sheets/workbooks/{workbook['id']}",
            json={"title": "禅宗工作簿-更新"},
        )
        assert rename_workbook_response.status_code == 200
        renamed_workbook = rename_workbook_response.json()
        assert renamed_workbook["title"] == "禅宗工作簿-更新"
        assert renamed_workbook["sheets"][0]["workbook_items"] == [
            {"id": workbook["id"], "title": "禅宗工作簿-更新"},
        ]

        list_sheets_after_rename_response = client.get("/api/note-sheets/sheets")
        assert list_sheets_after_rename_response.status_code == 200
        assert list_sheets_after_rename_response.json()[0]["workbook_items"] == [
            {"id": workbook["id"], "title": "禅宗工作簿-更新"},
        ]

        update_sheet_response = client.put(
            f"/api/note-sheets/sheets/{sheet['id']}",
            json={
                "title": "报名表-更新",
                "base_version": sheet["version"],
                "document_json": {
                    "schema_version": 1,
                    "columns": ["姓名", "手机号", "组号"],
                    "rows": [["时秋菊", "15641363033", "1"]],
                },
            },
        )
        assert update_sheet_response.status_code == 200
        updated_sheet = update_sheet_response.json()
        assert updated_sheet["title"] == "报名表-更新"
        assert updated_sheet["version"] == 2
        assert updated_sheet["document_json"]["columns"] == ["姓名", "手机号", "组号"]

        stale_rename_sheet_response = client.put(
            f"/api/note-sheets/sheets/{sheet['id']}",
            json={
                "title": "报名表-过期重命名",
                "base_version": sheet["version"],
            },
        )
        assert stale_rename_sheet_response.status_code == 409
        latest_sheet_response = client.get(f"/api/note-sheets/sheets/{sheet['id']}")
        assert latest_sheet_response.status_code == 200
        assert latest_sheet_response.json()["title"] == "报名表-更新"
        assert latest_sheet_response.json()["version"] == 2

        workbook_record = session.exec(
            select(WorkbookDocument).where(WorkbookDocument.numeric_id == workbook["id"])
        ).first()
        sheet_record = session.exec(
            select(SheetDocument).where(SheetDocument.numeric_id == sheet["id"])
        ).first()
        assert workbook_record is not None
        assert sheet_record is not None
        session.add(ResourceAccessGrant(
            resource_type="workbook",
            resource_id=str(workbook_record.numeric_id),
            subject_key="anonymous",
            subject_type="anonymous",
            role="viewer",
        ))
        session.add(ResourceAccessGrant(
            resource_type="sheet",
            resource_id=str(sheet_record.numeric_id),
            subject_key="anonymous",
            subject_type="anonymous",
            role="viewer",
        ))
        session.commit()

        delete_workbook_response = client.delete(f"/api/note-sheets/workbooks/{workbook['id']}")
        assert delete_workbook_response.status_code == 200

        session.refresh(workbook_record)
        session.refresh(sheet_record)
        workbook_count = len(session.exec(select(WorkbookDocument).where(note_sheets_api._active_workbook_condition())).all())
        sheet_count = len(session.exec(
            select(SheetDocument)
            .where(SheetDocument.scope == "notes")
            .where(note_sheets_api._active_sheet_condition())
        ).all())
        link_count = len(session.exec(select(WorkbookSheetLink)).all())
        grant_count = len(session.exec(select(ResourceAccessGrant)).all())
        assert workbook_record.deleted_at and workbook_record.deleted_at > 0
        assert sheet_record.deleted_at and sheet_record.deleted_at > 0
        assert workbook_count == 0
        assert sheet_count == 0
        assert link_count == 1
        assert grant_count == 2
    finally:
        _clear_user_override()


def test_abc_attendance_reads_preserve_step3_static_cell_styles(client, session):
    user = _create_user(session, username="attendance-static-style-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        for workbook_title in ("第42届念住", "禅宗六阶", "梵呗初阶"):
            workbook_response = client.post(
                "/api/note-sheets/workbooks",
                json={"title": workbook_title},
            )
            assert workbook_response.status_code == 200
            workbook_id = workbook_response.json()["id"]
            document_json = {
                "schema_version": 1,
                "columns": ["姓名", "视频应返款", "第01课", "第02课"],
                "rows": [["学员", 20, "当堂完成/90%", "学习中/10%"]],
                "grid_rows": [
                    ["用户信息", "退款总计", "第01课", "第02课"],
                    ["姓名", "视频应返款", "第01课", "第02课"],
                    ["", '视频在"当堂/回放"看完，对应返回"20/0"元', "", ""],
                    ["学员", 20, "当堂完成/90%", "学习中/10%"],
                ],
                "data_start_row": 3,
                "field_row_index": 1,
                "cell_meta": {
                    "3:2": {"style": {"background_color": "#123456"}},
                    "3:3": {"style": {"background_color": "#ABCDEF"}},
                },
            }
            sheet_response = client.post(
                "/api/note-sheets/sheets",
                json={
                    "title": "考勤表",
                    "workbook_id": workbook_id,
                    "document_json": document_json,
                },
            )
            assert sheet_response.status_code == 200
            sheet_id = sheet_response.json()["id"]

            detail_response = client.get(
                f"/api/note-sheets/sheets/{sheet_id}",
                params={"workbook_id": workbook_id, "paginate": False},
            )
            query_response = client.post(
                f"/api/note-sheets/sheets/{sheet_id}/query",
                params={"workbook_id": workbook_id},
                json={"paginate": False},
            )

            for response in (detail_response, query_response):
                assert response.status_code == 200
                cell_meta = response.json()["document_json"]["cell_meta"]
                assert cell_meta["3:2"]["style"]["background_color"] == "#123456"
                assert cell_meta["3:3"]["style"]["background_color"] == "#ABCDEF"
    finally:
        _clear_user_override()


def test_note_sheet_workbook_reorders_sheets(client, session):
    user = _create_user(session, username="note-sheet-reorder-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "可排序工作簿"})
        assert workbook_response.status_code == 200
        workbook_id = workbook_response.json()["id"]

        created_sheets = []
        for title in ["报名表", "考勤表", "速查表"]:
            response = client.post(
                "/api/note-sheets/sheets",
                json={
                    "title": title,
                    "workbook_id": workbook_id,
                    "document_json": {"columns": ["列1"], "rows": []},
                },
            )
            assert response.status_code == 200
            created_sheets.append(response.json())

        target_order = [
            created_sheets[2]["id"],
            created_sheets[0]["id"],
            created_sheets[1]["id"],
        ]
        reorder_response = client.post(
            f"/api/note-sheets/workbooks/{workbook_id}/sheets/reorder",
            json={"sheet_ids": target_order},
        )

        assert reorder_response.status_code == 200
        assert [sheet["id"] for sheet in reorder_response.json()["sheets"]] == target_order

        workbook_record = session.exec(
            select(WorkbookDocument).where(WorkbookDocument.numeric_id == workbook_id)
        ).one()
        links = session.exec(
            select(WorkbookSheetLink)
            .where(WorkbookSheetLink.workbook_id == str(workbook_record.numeric_id))
            .order_by(WorkbookSheetLink.order_index)
        ).all()
        sheets = session.exec(
            select(SheetDocument).where(SheetDocument.numeric_id.in_([int(link.sheet_id) for link in links]))
        ).all()
        numeric_id_by_sheet_id = {str(sheet.numeric_id): sheet.numeric_id for sheet in sheets}
        assert [numeric_id_by_sheet_id[link.sheet_id] for link in links] == target_order
        assert [link.order_index for link in links] == [10, 20, 30]

        duplicate_response = client.post(
            f"/api/note-sheets/workbooks/{workbook_id}/sheets/reorder",
            json={"sheet_ids": [created_sheets[0]["id"], created_sheets[0]["id"]]},
        )
        assert duplicate_response.status_code == 400
    finally:
        _clear_user_override()


def test_course_workbook_sheet_order_places_attendance_before_registration() -> None:
    assert note_sheets_api._course_workbook_sheet_order("attendance", 99) == 10
    assert note_sheets_api._course_workbook_sheet_order("registration", 1) == 20
    assert note_sheets_api._course_workbook_sheet_order("video_config", 1) == 30
    assert note_sheets_api._course_workbook_sheet_order("unknown", 77) == 77


def test_note_sheet_defined_names_check_sheet_versions(client, session):
    user = _create_user(session, username="note-sheet-defined-name-version-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "名称管理器工作簿"})
        assert workbook_response.status_code == 200
        workbook_id = workbook_response.json()["id"]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "名称管理器表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": ["A"],
                    "rows": [["1"]],
                },
            },
        )
        assert sheet_response.status_code == 200
        sheet_id = sheet_response.json()["id"]
        initial_version = sheet_response.json()["version"]

        update_response = client.put(
            f"/api/note-sheets/sheets/{sheet_id}/defined-names",
            json={
                "base_version": initial_version,
                "names": [{"name": "LocalValue", "formula": "=A1"}],
            },
            params={"workbook_id": workbook_id},
        )
        assert update_response.status_code == 200, update_response.text
        assert update_response.json()["sheet_version"] == initial_version + 1

        stale_sheet_response = client.put(
            f"/api/note-sheets/sheets/{sheet_id}/defined-names",
            json={
                "base_version": initial_version,
                "names": [{"name": "StaleLocalValue", "formula": "=A1"}],
            },
            params={"workbook_id": workbook_id},
        )
        assert stale_sheet_response.status_code == 409

        stale_workbook_response = client.put(
            f"/api/note-sheets/workbooks/{workbook_id}/defined-names",
            json={
                "names": [{"name": "GlobalValue", "formula": "=1"}],
                "worksheets": [{
                    "sheet_id": sheet_id,
                    "sheet_title": "名称管理器表",
                    "sheet_version": initial_version,
                    "names": [{"name": "StaleScopedValue", "formula": "=A1"}],
                }],
            },
        )
        assert stale_workbook_response.status_code == 409

        persisted = session.exec(select(SheetDocument).where(SheetDocument.numeric_id == sheet_id)).one()
        assert persisted.document_json["defined_names"] == [{"name": "LocalValue", "formula": "=A1", "comment": ""}]
    finally:
        _clear_user_override()


def test_note_sheet_unpack_workbook_preserves_sheets(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-unpack-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "待解包工作簿"})
        assert workbook_response.status_code == 200
        workbook_id = workbook_response.json()["id"]

        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={"title": "解包后保留的表", "workbook_id": workbook_id},
        )
        assert sheet_response.status_code == 200
        sheet_id = sheet_response.json()["id"]
        sheet_version = sheet_response.json()["version"]

        workbook_record = session.exec(
            select(WorkbookDocument).where(WorkbookDocument.numeric_id == workbook_id)
        ).first()
        assert workbook_record is not None
        session.add(ResourceAccessGrant(
            resource_type="workbook",
            resource_id=str(workbook_record.numeric_id),
            subject_key="anonymous",
            subject_type="anonymous",
            role="viewer",
        ))
        session.commit()

        unpack_response = client.post(f"/api/note-sheets/workbooks/{workbook_id}/unpack")
        assert unpack_response.status_code == 200

        workbooks = session.exec(select(WorkbookDocument)).all()
        sheets = session.exec(select(SheetDocument).where(SheetDocument.scope == "notes")).all()
        links = session.exec(select(WorkbookSheetLink)).all()
        workbook_grants = session.exec(
            select(ResourceAccessGrant).where(ResourceAccessGrant.resource_type == "workbook")
        ).all()
        assert workbooks == []
        assert [item.numeric_id for item in sheets] == [sheet_id]
        assert links == []
        assert workbook_grants == []

        broadcasts: list[tuple[str, dict]] = []

        async def fake_broadcast(room: str, message: dict) -> None:
            broadcasts.append((room, message))

        monkeypatch.setattr(note_sheets_api.ws_manager, "broadcast", fake_broadcast)

        delete_sheet_response = client.delete(f"/api/note-sheets/sheets/{sheet_id}")
        assert delete_sheet_response.status_code == 200
        active_sheets = session.exec(
            select(SheetDocument)
            .where(SheetDocument.scope == "notes")
            .where(note_sheets_api._active_sheet_condition())
        ).all()
        deleted_sheet = session.exec(select(SheetDocument).where(SheetDocument.numeric_id == sheet_id)).one()
        assert active_sheets == []
        assert deleted_sheet.deleted_at and deleted_sheet.deleted_at > 0
        assert deleted_sheet.version == sheet_version + 1
        assert broadcasts[-1][0] == f"resource:sheet:{sheet_id}"
        assert broadcasts[-1][1]["version"] == deleted_sheet.version

        restore_sheet_response = client.post(f"/api/note-sheets/sheets/{sheet_id}/restore")
        assert restore_sheet_response.status_code == 200
        restored_sheet = session.exec(select(SheetDocument).where(SheetDocument.numeric_id == sheet_id)).one()
        assert not restored_sheet.deleted_at
        assert restored_sheet.version == sheet_version + 2
        assert broadcasts[-1][0] == f"resource:sheet:{sheet_id}"
        assert broadcasts[-1][1]["version"] == restored_sheet.version
    finally:
        _clear_user_override()


def test_note_sheet_attach_existing_sheet_to_workbook(client, session):
    user = _create_user(session, username="note-sheet-link-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "工作簿A"})
        assert workbook_response.status_code == 200
        workbook_id = workbook_response.json()["id"]

        first_sheet_response = client.post("/api/note-sheets/sheets", json={"title": "表格A"})
        assert first_sheet_response.status_code == 200
        sheet_id = first_sheet_response.json()["id"]

        attach_response = client.post(
            f"/api/note-sheets/workbooks/{workbook_id}/sheets",
            json={"sheet_id": sheet_id},
        )
        assert attach_response.status_code == 200
        detail = attach_response.json()
        assert [item["id"] for item in detail["sheets"]] == [sheet_id]
    finally:
        _clear_user_override()


def test_delete_workbook_preserves_sheets_linked_from_other_workbooks(client, session):
    user = _create_user(session, username="note-sheet-shared-delete-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        first_workbook = client.post("/api/note-sheets/workbooks", json={"title": "工作簿A"}).json()
        second_workbook = client.post("/api/note-sheets/workbooks", json={"title": "工作簿B"}).json()
        sheet = client.post(
            "/api/note-sheets/sheets",
            json={"title": "共享表", "workbook_id": first_workbook["id"]},
        ).json()
        attach_response = client.post(
            f"/api/note-sheets/workbooks/{second_workbook['id']}/sheets",
            json={"sheet_id": sheet["id"]},
        )
        assert attach_response.status_code == 200

        sheet_record = session.exec(
            select(SheetDocument).where(SheetDocument.numeric_id == sheet["id"])
        ).first()
        assert sheet_record is not None
        session.add(ResourceAccessGrant(
            resource_type="sheet",
            resource_id=str(sheet_record.numeric_id),
            subject_key="anonymous",
            subject_type="anonymous",
            role="viewer",
        ))
        session.commit()

        delete_first_response = client.delete(f"/api/note-sheets/workbooks/{first_workbook['id']}")
        assert delete_first_response.status_code == 200
        first_record = session.exec(select(WorkbookDocument).where(WorkbookDocument.numeric_id == first_workbook["id"])).one()
        session.refresh(sheet_record)
        assert first_record.deleted_at and first_record.deleted_at > 0
        assert not sheet_record.deleted_at
        assert len(session.exec(select(WorkbookSheetLink).where(WorkbookSheetLink.workbook_id == str(second_workbook["id"]))).all()) == 1
        assert len(session.exec(select(ResourceAccessGrant)).all()) == 1

        delete_second_response = client.delete(f"/api/note-sheets/workbooks/{second_workbook['id']}")
        assert delete_second_response.status_code == 200
        session.refresh(sheet_record)
        assert sheet_record.deleted_at and sheet_record.deleted_at > 0
        assert len(session.exec(select(ResourceAccessGrant)).all()) == 1
    finally:
        _clear_user_override()


def test_note_sheet_workbook_library_lists_owned_shared_and_superuser_items(client, session):
    owner = _create_user(session, username="workbook-library-owner")
    viewer = _create_user(session, username="workbook-library-viewer")
    outsider = _create_user(session, username="workbook-library-outsider")
    superuser = _create_user(session, username="workbook-library-superuser", is_superuser=True)
    for user in [viewer, superuser]:
        _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")

    owned_by_viewer = WorkbookDocument(
        numeric_id=11,
        title="查看者自己的工作簿",
        owner_user_id=viewer.id,
        created_by_user_id=viewer.id,
        updated_by_user_id=viewer.id,
        created_at=10,
        updated_at=10,
    )
    shared_to_viewer = WorkbookDocument(
        numeric_id=12,
        title="共享给查看者的工作簿",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        created_at=20,
        updated_at=20,
    )
    outsider_only = WorkbookDocument(
        numeric_id=13,
        title="其他人的工作簿",
        owner_user_id=outsider.id,
        created_by_user_id=outsider.id,
        updated_by_user_id=outsider.id,
        created_at=30,
        updated_at=30,
    )
    session.add(owned_by_viewer)
    session.add(shared_to_viewer)
    session.add(outsider_only)
    session.commit()
    session.refresh(shared_to_viewer)

    session.add(ResourceAccessGrant(
        resource_type="workbook",
        resource_id=str(shared_to_viewer.numeric_id),
        subject_key=f"user:{viewer.id}",
        subject_type="user",
        subject_user_id=viewer.id,
        role="viewer",
    ))
    session.commit()

    _override_user(viewer)
    try:
        viewer_response = client.get("/api/note-sheets/workbooks")
        assert viewer_response.status_code == 200
        assert [item["id"] for item in viewer_response.json()] == [12, 11]
    finally:
        _clear_user_override()

    _override_user(superuser)
    try:
        superuser_response = client.get("/api/note-sheets/workbooks")
        assert superuser_response.status_code == 200
        assert {item["id"] for item in superuser_response.json()} == {11, 12, 13}
    finally:
        _clear_user_override()


def test_note_sheet_blank_create_uses_sheet_address_defaults(client, session):
    user = _create_user(session, username="note-sheet-default-address-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        response = client.post("/api/note-sheets/sheets", json={"title": "默认地址表"})
        assert response.status_code == 200
        document = response.json()["document_json"]
        assert document["formula_reference_origin"] == "sheet_v2"
        assert document["data_start_row"] == 1
        assert document["field_row_index"] == 0
        assert document["grid_rows"] == [["列1", "列2", "列3"]]
        assert document["view_settings"]["row_marker_numbering"] == "global"
        assert document["view_settings"]["row_marker_origin"] == "sheet"
        assert document["view_settings"]["column_marker_style"] == "letters"
    finally:
        _clear_user_override()


def test_note_sheet_excel_import_reset_preserves_action_row(client, session, monkeypatch):
    monkeypatch.delenv("CODEYUN_NOTE_SHEET_EXCEL_IMPORT_MODEL", raising=False)
    _configure_system_deepseek(session)
    user = _create_user(session, username="note-sheet-excel-import-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    target_columns = [
        "分组",
        "序号",
        "备注",
        "提交时间",
        "姓名",
        "微信昵称",
        "手机号",
        "错误手机号",
        "微信支付订单号",
        "订单日期",
        "商户订单号",
        "订单金额",
        "已退款",
        "用户ID",
        "匹配得分",
        "参考信息",
    ]
    action_row = ["", "", "导入报名", "", "", "", "数字加前缀", "", "更新订单匹配", "", "", "", "仅参考，有延迟", "", "", "其他备注"]

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "报名源表"
    worksheet.append(["序号", "促学金选择", "交易单号", "姓名", "微信昵称", "手机", "微信号"])
    worksheet.append(["", "1组", "", "", "", "", ""])
    worksheet.append([1, "自觉自律完成学修（无需支付促学金）", "", "阿丹", "阿丹", "15326693765", "adan-wx"])
    buffer = io.BytesIO()
    workbook.save(buffer)

    def fake_chat_with_provider(**kwargs):
        prompt = kwargs["messages"][0]["content"]
        assert "只导入报名学员" in prompt
        assert "excel_import_reset" in prompt
        assert "导入报名" in prompt
        assert "不要选择明显是系统生成的数字字母代码" in kwargs["system_prompt"]
        assert "真实昵称" in kwargs["system_prompt"]
        assert "不要把无法匹配的普通源字段塞进“备注”" in kwargs["system_prompt"]
        assert kwargs["provider_id"] == "deepseek"
        assert kwargs["model"] == "deepseek-v4-pro"
        assert kwargs["api_key"] == "sk-system-deepseek-test"
        assert kwargs["response_format"] == "json"
        return {
            "content": json.dumps(
                {
                    "extra_columns": ["促学金模式", "微信号"],
                    "rows": [
                        {
                            "分组": "1组",
                            "序号": "1",
                            "促学金模式": "自觉自律完成学修（无需支付促学金）",
                            "姓名": "阿丹",
                            "微信昵称": "阿丹",
                            "手机号": "15326693765",
                            "微信号": "adan-wx",
                        },
                    ],
                    "warnings": [],
                    "mapping_notes": ["按分组标题填充分组；未匹配字段追加为扩展列"],
                },
                ensure_ascii=False,
            ),
        }

    monkeypatch.setattr(note_sheets_api, "chat_with_provider", fake_chat_with_provider)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "报名工作簿"})
        workbook_id = workbook_response.json()["id"]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": target_columns,
                    "rows": [
                        ["旧组", "99", "旧数据", "", "旧姓名", "", "", "", "", "", "", "", "", "", "", ""],
                    ],
                    "grid_rows": [
                        target_columns,
                        action_row,
                        ["旧组", "99", "旧数据", "", "旧姓名", "", "", "", "", "", "", "", "", "", "", ""],
                    ],
                    "data_start_row": 2,
                    "field_row_index": 0,
                    "cell_meta": {
                        "1:2": {
                            "action": {"type": "excel_import_reset", "label": "导入excel"},
                            "style": {"background_color": "#eeeeee"},
                        },
                        "2:4": {"style": {"background_color": "#ff0000"}},
                    },
                    "entity_columns": [
                        {"id": f"col_{index}", "header": header}
                        for index, header in enumerate(target_columns)
                    ],
                    "entity_rows": [
                        {"id": "field-row", "kind": "field"},
                        {"id": "action-row", "kind": "field_note"},
                        {"id": "old-data-row", "kind": "data"},
                    ],
                    "entity_cells": {
                        "action-row": {
                            "col_2": {
                                "value": "导入报名",
                                "action": {"type": "excel_import_reset", "label": "导入excel"},
                            },
                        },
                        "old-data-row": {
                            "col_4": {
                                "value": "旧姓名",
                                "style": {"background_color": "#ff0000"},
                            },
                        },
                    },
                },
            },
        )
        sheet_id = sheet_response.json()["id"]
        initial_version = sheet_response.json()["version"]

        stale_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/import-excel-reset",
            params={"workbook_id": workbook_id},
            data={"instruction": "旧版本导入", "base_version": str(initial_version + 1)},
            files={
                "file": (
                    "source.xlsx",
                    buffer.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            },
        )
        assert stale_response.status_code == 409

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/import-excel-reset",
            params={"workbook_id": workbook_id},
            data={
                "instruction": "只导入报名学员",
                "action_document_row": "1",
                "action_column": "2",
                "base_version": str(initial_version),
            },
            files={
                "file": (
                    "source.xlsx",
                    buffer.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["imported_count"] == 1
        assert payload["preserved_row_count"] == 0
        assert payload["extra_columns"] == ["促学金模式", "微信号"]
        document = payload["sheet"]["document_json"]
        assert document["columns"] == [*target_columns, "促学金模式", "微信号"]
        assert document["grid_rows"][0] == [*target_columns, "促学金模式", "微信号"]
        assert document["grid_rows"][1] == [*action_row, "", ""]
        assert document["rows"][0][target_columns.index("姓名")] == "阿丹"
        assert document["rows"][0][target_columns.index("手机号")] == "15326693765"
        assert document["rows"][0][target_columns.index("备注")] == ""
        assert document["rows"][0][target_columns.index("参考信息")] == ""
        assert document["rows"][0][len(target_columns)] == "自觉自律完成学修（无需支付促学金）"
        assert document["rows"][0][len(target_columns) + 1] == "adan-wx"
        assert document["column_configs"]["促学金模式"]["header_text_color"] == "#4B5563"
        assert document["column_configs"]["促学金模式"]["header_background_color"] == "#E5E7EB"
        assert document["column_widths"][-2:] == [132, 132]
        assert "1:2" in document["cell_meta"]
        assert document["cell_meta"]["1:2"]["action"]["type"] == "excel_import_reset"
        assert "2:4" not in document["cell_meta"]
        assert document["entity_rows"] == [
            {"id": "field-row", "kind": "field"},
            {"id": "action-row", "kind": "field_note"},
        ]
        assert set(document["entity_cells"]) == {"action-row"}
        assert "old-data-row" not in document["entity_cells"]
    finally:
        _clear_user_override()


def test_note_sheet_excel_import_append_keeps_existing_rows(client, session, monkeypatch):
    _configure_system_deepseek(session)
    user = _create_user(session, username="note-sheet-excel-import-append-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "增量源表"
    worksheet.append(["姓名", "手机", "来源备注"])
    worksheet.append(["新姓名", "13900000000", "新报名"])
    buffer = io.BytesIO()
    workbook.save(buffer)

    def fake_chat_with_provider(**kwargs):
        prompt = kwargs["messages"][0]["content"]
        assert "增量导入" in prompt
        return {
            "content": json.dumps(
                {
                    "extra_columns": ["来源备注"],
                    "rows": [
                        {
                            "姓名": "新姓名",
                            "手机号": "13900000000",
                            "来源备注": "新报名",
                        },
                    ],
                    "warnings": [],
                    "mapping_notes": [],
                },
                ensure_ascii=False,
            ),
        }

    monkeypatch.setattr(note_sheets_api, "chat_with_provider", fake_chat_with_provider)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "增量导入工作簿"})
        workbook_id = workbook_response.json()["id"]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "增量报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": ["姓名", "手机号"],
                    "rows": [["旧姓名", "13800000000"]],
                    "grid_rows": [["姓名", "手机号"], ["旧姓名", "13800000000"]],
                    "data_start_row": 1,
                    "field_row_index": 0,
                    "cell_meta": {
                        "1:0": {"style": {"background_color": "#ff0000"}},
                    },
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/import-excel-reset",
            params={"workbook_id": workbook_id},
            data={"instruction": "增量导入", "mode": "append"},
            files={
                "file": (
                    "append.xlsx",
                    buffer.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["imported_count"] == 1
        assert payload["preserved_row_count"] == 1
        assert payload["extra_columns"] == ["来源备注"]
        document = payload["sheet"]["document_json"]
        assert document["columns"] == ["姓名", "手机号", "来源备注"]
        assert document["rows"] == [
            ["旧姓名", "13800000000", ""],
            ["新姓名", "13900000000", "新报名"],
        ]
        assert document["grid_rows"] == [
            ["姓名", "手机号", "来源备注"],
            ["旧姓名", "13800000000", ""],
            ["新姓名", "13900000000", "新报名"],
        ]
        assert document["cell_meta"]["1:0"]["style"]["background_color"] == "#ff0000"
    finally:
        _clear_user_override()


def test_note_sheet_excel_import_sync_uses_uploaded_roster_as_authority(client, session, monkeypatch):
    _configure_system_deepseek(session)
    user = _create_user(session, username="note-sheet-excel-import-roster-sync-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "最新分组表"
    worksheet.append(["学号", "真实姓名", "微信昵称"])
    worksheet.append(["1-01", "学员甲", "甲昵称"])
    worksheet.append(["1-02", "学员乙", "乙昵称"])
    buffer = io.BytesIO()
    workbook.save(buffer)

    def fake_chat_with_provider(**kwargs):
        prompt = kwargs["messages"][0]["content"]
        assert '"import_mode": "sync"' in prompt
        return {
            "content": json.dumps(
                {
                    "rows": [
                        {"序号": "1_01", "姓名": "学员甲", "微信昵称": "甲昵称"},
                        {"序号": "1_02", "姓名": "学员乙", "微信昵称": "乙昵称"},
                    ],
                    "warnings": [],
                    "mapping_notes": ["使用最新分组表作为权威名单"],
                },
                ensure_ascii=False,
            ),
        }

    monkeypatch.setattr(note_sheets_api, "chat_with_provider", fake_chat_with_provider)

    try:
        columns = ["分组", "序号", "提交时间", "姓名", "微信昵称", "手机号", "用户ID"]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "document_json": {
                    "schema_version": 1,
                    "columns": columns,
                    "rows": [
                        ["1组", "1_01", "2026-08-01 08:00:00", "学员甲", "甲昵称", "13800000001", "1001"],
                        ["1组", "1_02", "2026-08-02 08:00:00", "学员乙", "乙昵称", "13800000002", "1002"],
                        ["", "", "", "班委丙", "班委昵称", "13800000003", "1003"],
                    ],
                    "grid_rows": [columns],
                    "data_start_row": 1,
                    "field_row_index": 0,
                },
            },
        )
        assert sheet_response.status_code == 200
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/import-excel-reset",
            data={"instruction": "以最新分组表为权威学员名单", "mode": "sync"},
            files={
                "file": (
                    "最新分组表.xlsx",
                    buffer.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["imported_count"] == 2
        assert payload["matched_existing_row_count"] == 2
        assert payload["removed_existing_row_count"] == 1
        assert payload["preserved_existing_cell_count"] == 6
        document = payload["sheet"]["document_json"]
        result_columns = document["columns"]
        assert [row[result_columns.index("姓名")] for row in document["rows"]] == ["学员甲", "学员乙"]
        assert [row[result_columns.index("序号")] for row in document["rows"]] == ["1_01", "1_02"]
        assert [row[result_columns.index("手机号")] for row in document["rows"]] == ["13800000001", "13800000002"]
        assert [row[result_columns.index("用户ID")] for row in document["rows"]] == ["1001", "1002"]
    finally:
        _clear_user_override()


def test_note_sheet_excel_import_prompt_rejects_auxiliary_roster_union():
    assert "禁止把多张表做人员并集" in note_sheets_api.NOTE_SHEET_EXCEL_IMPORT_SYSTEM_PROMPT
    assert "班委" in note_sheets_api.NOTE_SHEET_EXCEL_IMPORT_SYSTEM_PROMPT
    assert "未出现在权威学员名单中的人员不得导入" in note_sheets_api.NOTE_SHEET_EXCEL_IMPORT_SYSTEM_PROMPT


def test_note_sheet_excel_import_retries_ai_before_success(client, session, monkeypatch):
    monkeypatch.setenv("CODEYUN_NOTE_SHEET_EXCEL_IMPORT_MAX_ATTEMPTS", "2")
    _configure_system_deepseek(session)
    user = _create_user(session, username="note-sheet-excel-import-retry-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["姓名", "手机"])
    worksheet.append(["阿丹", "15326693765"])
    buffer = io.BytesIO()
    workbook.save(buffer)

    calls: list[str] = []

    def fake_chat_with_provider(**kwargs):
        calls.append(kwargs["messages"][0]["content"])
        if len(calls) == 1:
            return {"content": "not json"}
        assert "上一次 AI 导入失败" in kwargs["messages"][0]["content"]
        return {
            "content": json.dumps({
                "rows": [{"姓名": "阿丹", "手机号": "15326693765"}],
                "warnings": [],
                "mapping_notes": ["重试后返回合法 JSON"],
            }, ensure_ascii=False),
        }

    monkeypatch.setattr(note_sheets_api, "chat_with_provider", fake_chat_with_provider)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "AI 重试工作簿"})
        workbook_id = workbook_response.json()["id"]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": ["姓名", "手机号"],
                    "rows": [],
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/import-excel-reset",
            params={"workbook_id": workbook_id},
            data={"instruction": "只导入报名学员"},
            files={
                "file": (
                    "retry.xlsx",
                    buffer.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            },
        )

        assert response.status_code == 200
        assert len(calls) == 2
        payload = response.json()
        assert payload["imported_count"] == 1
        assert payload["mapping_notes"] == ["重试后返回合法 JSON"]
        assert payload["sheet"]["document_json"]["rows"] == [["阿丹", "15326693765"]]
    finally:
        _clear_user_override()


def test_note_sheet_excel_import_failure_reports_last_ai_error(client, session, monkeypatch):
    monkeypatch.setenv("CODEYUN_NOTE_SHEET_EXCEL_IMPORT_MAX_ATTEMPTS", "2")
    _configure_system_deepseek(session)
    user = _create_user(session, username="note-sheet-excel-import-error-detail-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["姓名", "手机"])
    worksheet.append(["阿丹", "15326693765"])
    buffer = io.BytesIO()
    workbook.save(buffer)

    def fake_chat_with_provider(**_kwargs):
        return {"content": "not json"}

    monkeypatch.setattr(note_sheets_api, "chat_with_provider", fake_chat_with_provider)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "AI 错误提示工作簿"})
        workbook_id = workbook_response.json()["id"]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": ["姓名", "手机号"],
                    "rows": [],
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/import-excel-reset",
            params={"workbook_id": workbook_id},
            data={"instruction": "只导入报名学员"},
            files={
                "file": (
                    "error-detail.xlsx",
                    buffer.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            },
        )

        assert response.status_code == 502
        detail = response.json()["detail"]
        assert "AI 导入未完成：已尝试 2 次" in detail
        assert "最后错误发生在第 2 次" in detail
        assert "deepseek/deepseek-v4-pro" in detail
        assert "AI 返回解析错误" in detail
        assert "DeepSeek 未返回 JSON 对象" in detail
    finally:
        _clear_user_override()


def test_note_sheet_stale_save_does_not_overwrite_excel_import(client, session, monkeypatch):
    _configure_system_deepseek(session)
    user = _create_user(session, username="note-sheet-stale-save-import-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["姓名", "手机号"])
    worksheet.append(["新姓名", "13900000000"])
    buffer = io.BytesIO()
    workbook.save(buffer)

    def fake_chat_with_provider(**kwargs):
        return {
            "content": json.dumps(
                {
                    "rows": [
                        {
                            "姓名": "新姓名",
                            "手机号": "13900000000",
                        },
                    ],
                    "warnings": [],
                    "mapping_notes": [],
                },
                ensure_ascii=False,
            ),
        }

    monkeypatch.setattr(note_sheets_api, "chat_with_provider", fake_chat_with_provider)

    try:
        create_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "导入竞态",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["姓名", "手机号"],
                    "rows": [["旧姓名", "13800000000"]],
                    "grid_rows": [["姓名", "手机号"], ["旧姓名", "13800000000"]],
                    "data_start_row": 1,
                    "field_row_index": 0,
                },
            },
        )
        assert create_response.status_code == 200
        stale_payload = create_response.json()
        sheet_id = stale_payload["id"]
        stale_version = stale_payload["version"]
        stale_document = stale_payload["document_json"]

        import_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/import-excel-reset",
            data={"instruction": "增量导入", "mode": "append"},
            files={
                "file": (
                    "append.xlsx",
                    buffer.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            },
        )
        assert import_response.status_code == 200
        assert import_response.json()["sheet"]["document_json"]["rows"] == [
            ["旧姓名", "13800000000"],
            ["新姓名", "13900000000"],
        ]

        stale_save_response = client.put(
            f"/api/note-sheets/sheets/{sheet_id}",
            json={
                "base_version": stale_version,
                "document_json": stale_document,
            },
        )
        assert stale_save_response.status_code == 409

        final_response = client.get(f"/api/note-sheets/sheets/{sheet_id}", params={"paginate": False})
        assert final_response.status_code == 200
        assert final_response.json()["document_json"]["rows"] == [
            ["旧姓名", "13800000000"],
            ["新姓名", "13900000000"],
        ]
    finally:
        _clear_user_override()


def test_note_sheet_update_prunes_orphan_entity_cells(client, session):
    user = _create_user(session, username="note-sheet-orphan-entity-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "孤立实体",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["姓名"],
                    "rows": [["旧姓名"]],
                    "grid_rows": [["姓名"], ["旧姓名"]],
                    "data_start_row": 1,
                    "field_row_index": 0,
                    "entity_columns": [{"id": "col_name", "header": "姓名"}],
                    "entity_rows": [
                        {"id": "field-row", "kind": "field"},
                        {"id": "row-old", "kind": "data"},
                    ],
                    "entity_cells": {
                        "field-row": {"col_name": {"value": "姓名"}},
                        "row-old": {"col_name": {"value": "旧姓名"}},
                        "row-orphan": {"col_name": {"value": "不应保留"}},
                    },
                },
            },
        )
        assert create_response.status_code == 200
        payload = create_response.json()
        sheet_id = payload["id"]

        save_response = client.put(
            f"/api/note-sheets/sheets/{sheet_id}",
            json={
                "base_version": payload["version"],
                "document_json": payload["document_json"],
            },
        )
        assert save_response.status_code == 200
        entity_cells = save_response.json()["document_json"]["entity_cells"]
        assert set(entity_cells) == {"field-row", "row-old"}
        assert "row-orphan" not in entity_cells
    finally:
        _clear_user_override()


def test_note_sheet_excel_import_append_inserts_registration_rows_before_archived_rows(client, session, monkeypatch):
    _configure_system_deepseek(session)
    user = _create_user(session, username="note-sheet-excel-import-registration-append-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "新增报名"
    worksheet.append(["序号", "姓名", "微信昵称", "手机号", "提交时间"])
    worksheet.append([1, "新学员", "新昵称", "13900000000", "2026/5/14 09:15"])
    buffer = io.BytesIO()
    workbook.save(buffer)

    def fake_chat_with_provider(**kwargs):
        return {
            "content": json.dumps(
                {
                    "rows": [
                        {
                            "分组": "",
                            "序号": "1",
                            "提交时间": "2026/5/14 09:15",
                            "姓名": "新学员",
                            "微信昵称": "新昵称",
                            "手机号": "13900000000",
                        },
                    ],
                    "warnings": [],
                    "mapping_notes": [],
                },
                ensure_ascii=False,
            ),
        }

    monkeypatch.setattr(note_sheets_api, "chat_with_provider", fake_chat_with_provider)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "念住闯关"})
        workbook_id = workbook_response.json()["id"]
        columns = ["分组", "序号", "备注", "提交时间", "姓名", "微信昵称", "手机号"]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": columns,
                    "rows": [
                        ["5月4日", "123", "", "2026/5/14 09:15", "旧有效", "旧有效", "13800000000"],
                        ["5月4日", "115", "", "2026/3/11 11:41", "已冻结", "已冻结", "13700000000"],
                    ],
                    "grid_rows": [
                        columns,
                        ["", "", "导入excel", "", "", "", ""],
                        ["5月4日", "123", "", "2026/5/14 09:15", "旧有效", "旧有效", "13800000000"],
                        ["5月4日", "115", "", "2026/3/11 11:41", "已冻结", "已冻结", "13700000000"],
                    ],
                    "data_start_row": 2,
                    "field_row_index": 0,
                    "cell_meta": {
                        "1:2": {"action": {"type": "excel_import_reset", "label": "导入excel"}},
                        "3:0": {"style": {"background_color": "#f2f2f2", "text_color": "#6b7280"}},
                    },
                    "entity_columns": [
                        {"id": f"col_{index}", "header": header}
                        for index, header in enumerate(columns)
                    ],
                    "entity_rows": [
                        {"id": "field-row", "kind": "field"},
                        {"id": "action-row", "kind": "field_note"},
                        {"id": "active-row", "kind": "data"},
                        {"id": "archived-row", "kind": "data"},
                    ],
                    "entity_cells": {
                        "action-row": {
                            "col_2": {
                                "value": "导入excel",
                                "action": {"type": "excel_import_reset", "label": "导入excel"},
                            },
                        },
                        "archived-row": {
                            "col_0": {
                                "value": "5月4日",
                                "style": {"background_color": "#f2f2f2", "text_color": "#6b7280"},
                            },
                        },
                    },
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/import-excel-reset",
            params={"workbook_id": workbook_id},
            data={"instruction": "新增报名", "mode": "append"},
            files={
                "file": (
                    "append-registration.xlsx",
                    buffer.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["preserved_row_count"] == 1
        document = payload["sheet"]["document_json"]
        assert document["rows"] == [
            ["5月4日", "123", "", "2026/5/14 09:15", "旧有效", "旧有效", "13800000000"],
            ["5月4日", "124", "", "2026/5/14 09:15", "新学员", "新昵称", "13900000000"],
            ["5月4日", "115", "", "2026/3/11 11:41", "已冻结", "已冻结", "13700000000"],
        ]
        assert "3:0" not in document["cell_meta"]
        assert document["cell_meta"]["4:0"]["style"] == {"background_color": "#F2F2F2", "text_color": "#6B7280"}
        assert document["entity_rows"] == [
            {"id": "field-row", "kind": "field"},
            {"id": "action-row", "kind": "field_note"},
        ]
        assert set(document["entity_cells"]) == {"action-row"}
    finally:
        _clear_user_override()


def test_note_sheet_registration_dynamic_expiration_orders_rows_and_ignores_stale_status():
    columns = ["分组", "序号", "提交时间", "姓名", "追踪状态"]
    document = {
        "schema_version": 1,
        "columns": columns,
        "data_start_row": 1,
        "field_row_index": 0,
        "rows": [
            ["5月4日", "123", "2026/5/14 09:15", "有效较晚但状态过期", "已冻结"],
            ["5月4日", "120", "2026/4/6 15:14", "有效较早", ""],
            ["第3批", "20", "2026/2/1 17:20", "过期较早", ""],
            ["第3批", "21", "2026年3月11日 11:41", "过期较晚", ""],
        ],
        "grid_rows": [
            columns,
            ["5月4日", "123", "2026/5/14 09:15", "有效较晚但状态过期", "已冻结"],
            ["5月4日", "120", "2026/4/6 15:14", "有效较早", ""],
            ["第3批", "20", "2026/2/1 17:20", "过期较早", ""],
            ["第3批", "21", "2026/3/11 11:41", "过期较晚", ""],
        ],
        "cell_meta": {
            "1:3": {"style": {"background_color": "#ffffff"}},
            "2:0": {"style": {"background_color": "#F2F2F2", "text_color": "#6B7280"}},
            "4:3": {"style": {"background_color": "#f2f2f2"}},
        },
        "entity_rows": [
            {"id": "field-row", "kind": "field"},
            {"id": "active-late", "kind": "data"},
            {"id": "active-early", "kind": "data"},
            {"id": "expired-old", "kind": "data"},
            {"id": "expired-new", "kind": "data"},
        ],
        "entity_columns": [{"id": f"col_{index}", "header": header} for index, header in enumerate(columns)],
        "entity_cells": {
            "active-late": {"col_3": {"value": "有效较晚但状态过期"}},
            "active-early": {"col_3": {"value": "有效较早"}},
            "expired-old": {"col_3": {"value": "过期较早"}},
            "expired-new": {"col_3": {"value": "过期较晚"}},
        },
    }

    ordered = note_sheets_api._order_registration_rows_by_dynamic_expiration(
        document,
        now=date(2026, 5, 21),
    )

    assert [
        row[columns.index("姓名")]
        for row in ordered["rows"]
    ] == ["有效较早", "有效较晚但状态过期", "过期较晚", "过期较早"]
    assert [
        row[columns.index("追踪状态")]
        for row in ordered["rows"]
    ] == ["追踪中", "追踪中", "已冻结", "已冻结"]
    assert not note_sheets_api._is_archived_registration_row(
        document["rows"][0],
        columns,
        now=date(2026, 5, 21),
    )
    assert note_sheets_api._is_archived_registration_row(
        document["rows"][3],
        columns,
        now=date(2026, 5, 21),
    )
    assert "1:0" not in ordered["cell_meta"]
    assert ordered["cell_meta"]["2:3"]["style"]["background_color"] == "#ffffff"
    for document_row in (3, 4):
        for column_index in range(len(columns)):
            style = ordered["cell_meta"][f"{document_row}:{column_index}"]["style"]
            assert style["background_color"] == "#F2F2F2"
            assert style["text_color"] == "#6B7280"
    assert [row["id"] for row in ordered["entity_rows"][1:]] == [
        "active-early",
        "active-late",
        "expired-new",
        "expired-old",
    ]


def test_note_sheet_excel_import_prefers_grouped_sequence_from_source_workbook(client, session, monkeypatch):
    _configure_system_deepseek(session)
    user = _create_user(session, username="note-sheet-excel-import-group-sequence-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    workbook = Workbook()
    grouped = workbook.active
    grouped.title = "考勤表"
    grouped.append(["组别", "备注", "学号", "姓名", "微信昵称", "提交日期", "手机号", "订单号", "", "订单金额"])
    grouped.append(["第1组", "", "1组组长：sand"])
    grouped.append(["", "", "1_01", "李媛", "李喵喵", "2026-05-07 12:35:09", "15923337197", "MA2026050712350910796457", "", "499"])
    grouped.append(["已退费", "已退费", "1_02", "陈秀银", "银子", "2026-05-08 13:43:37", "13705937742", "MA2026050813433772995767", "", "499"])
    grouped.append(["第2组", "", "2组组长：Yy"])
    grouped.append(["", "", "2_01", "周丽艳", "Julia", "2026-05-07 15:48:44", "17708888026", "MA2026050715484432032567", "", "499"])
    global_sheet = workbook.create_sheet("Sheet3")
    global_sheet.append(["序号", "备注", "提交时间", "真实姓名", "微信昵称", "手机号码", "商户订单号", "", "支付金额"])
    global_sheet.append([1, "", "2026-05-07 12:35:09", "李媛", "李喵喵", "15923337197", "MA2026050712350910796457", "", "499"])
    global_sheet.append([2, "已退费", "2026-05-08 13:43:37", "陈秀银", "银子", "13705937742", "MA2026050813433772995767", "", "499"])
    global_sheet.append([3, "", "2026-05-07 15:48:44", "周丽艳", "Julia", "17708888026", "MA2026050715484432032567", "", "499"])
    buffer = io.BytesIO()
    workbook.save(buffer)

    def fake_chat_with_provider(**_kwargs):
        return {
            "content": json.dumps(
                {
                    "rows": [
                        {"分组": "", "序号": "1", "姓名": "李媛", "微信昵称": "李喵喵", "手机号": "15923337197", "微信支付订单号": "MA2026050712350910796457"},
                        {"分组": "", "序号": "2", "备注": "已退费", "姓名": "陈秀银", "微信昵称": "银子", "手机号": "13705937742", "微信支付订单号": "MA2026050813433772995767"},
                        {"分组": "", "序号": "3", "姓名": "周丽艳", "微信昵称": "Julia", "手机号": "17708888026", "微信支付订单号": "MA2026050715484432032567"},
                    ],
                    "warnings": [],
                    "mapping_notes": ["AI 使用了全局流水源表"],
                },
                ensure_ascii=False,
            ),
        }

    monkeypatch.setattr(note_sheets_api, "chat_with_provider", fake_chat_with_provider)

    try:
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["分组", "序号", "备注", "提交时间", "姓名", "微信昵称", "手机号", "微信支付订单号", "商户订单号", "订单金额"],
                    "rows": [],
                    "grid_rows": [["分组", "序号", "备注", "提交时间", "姓名", "微信昵称", "手机号", "微信支付订单号", "商户订单号", "订单金额"]],
                    "data_start_row": 1,
                    "field_row_index": 0,
                    "column_configs": {"序号": {"value_type": "number", "header_background_color": "#9DC3E6"}},
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/import-excel-reset",
            data={"instruction": "导入 47 届中心教室学员报名表"},
            files={
                "file": (
                    "47届中心教室学员信息等表v1.xlsx",
                    buffer.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            },
        )

        assert response.status_code == 200
        payload = response.json()
        document = payload["sheet"]["document_json"]
        assert [row[1] for row in document["rows"]] == ["1_01", "1_02", "2_01"]
        assert [row[0] for row in document["rows"]] == ["第1组", "第1组", "第2组"]
        assert [row[3] for row in document["rows"]] == [
            "2026-05-07 12:35:09",
            "2026-05-08 13:43:37",
            "2026-05-07 15:48:44",
        ]
        assert [row[7] for row in document["rows"]] == ["", "", ""]
        assert [row[8] for row in document["rows"]] == [
            "MA2026050712350910796457",
            "MA2026050813433772995767",
            "MA2026050715484432032567",
        ]
        assert [row[9] for row in document["rows"]] == ["499", "499", "499"]
        assert document["column_configs"]["序号"] == {"header_background_color": "#9DC3E6"}
        assert any("分组序号" in note for note in payload["mapping_notes"])
        assert any("商户订单号" in note for note in payload["mapping_notes"])
    finally:
        _clear_user_override()


def test_registration_source_order_field_uses_value_shape_when_payment_header_contains_merchant_order():
    workbook_payload = {
        "sheets": [
            {
                "name": "Sheet1",
                "rows": [
                    {"values": ["序号", "真实姓名", "微信昵称", "手机号", "微信支付订单号"]},
                    {"values": ["1_01", "黄凌燕", "燕慈", "15959516658", "MA2026062711474080039197"]},
                ],
            }
        ]
    }
    rows = [["", "1", "", "", "黄凌燕", "燕慈", "15959516658", "MA2026060711181729284333", "", ""]]
    columns = ["分组", "序号", "备注", "提交时间", "姓名", "微信昵称", "手机号", "微信支付订单号", "商户订单号", "订单金额"]

    next_rows, grouped_count, source_field_count = note_sheets_api._prefer_registration_group_sequences_from_workbook(
        workbook_payload=workbook_payload,
        rows=rows,
        columns=columns,
    )

    assert grouped_count == 1
    assert source_field_count == 1
    assert next_rows[0][columns.index("微信支付订单号")] == ""
    assert next_rows[0][columns.index("商户订单号")] == "MA2026062711474080039197"


def test_registration_source_overseas_remark_becomes_standard_overseas_field():
    workbook_payload = {
        "sheets": [
            {
                "name": "Sheet1",
                "rows": [
                    {"values": ["组别", "序号", "真实姓名", "微信昵称", "手机号", "备注"]},
                    {"values": ["一组", "1_02", "吴茂芸", "天地一沙鸥", "17621820336", "海外"]},
                ],
            }
        ]
    }
    rows = [["", "2", "", "", "", "吴茂芸", "天地一沙鸥", "17621820336"]]
    columns = ["分组", "序号", "备注", "海外", "提交时间", "姓名", "微信昵称", "手机号"]

    next_rows, grouped_count, source_field_count = note_sheets_api._prefer_registration_group_sequences_from_workbook(
        workbook_payload=workbook_payload,
        rows=rows,
        columns=columns,
    )

    assert grouped_count == 1
    assert source_field_count == 1
    assert next_rows[0][columns.index("序号")] == "1_02"
    assert next_rows[0][columns.index("备注")] == ""
    assert next_rows[0][columns.index("海外")] == "是"


def test_registration_ai_import_overseas_remark_becomes_standard_overseas_field():
    columns = ["分组", "序号", "备注", "海外", "提交时间", "姓名"]
    rows, extra_columns = note_sheets_api._coerce_note_sheet_excel_import_rows(
        {
            "rows": [
                {"分组": "一组", "序号": "1_02", "备注": "海外", "姓名": "吴茂芸"},
            ],
        },
        columns,
    )

    assert extra_columns == []
    assert rows == [["一组", "1_02", "", "是", "", "吴茂芸"]]


def test_registration_import_plain_sequences_become_grouped_when_groups_reset():
    columns = ["分组", "序号", "备注", "提交时间", "姓名"]
    rows = note_sheets_api._coerce_registration_import_rows(
        [],
        [
            ["一组", "1", "", "2026-05-07 12:35:09", "一组一号"],
            ["一组", "2", "", "2026-05-07 12:36:09", "一组二号"],
            ["二组", "1", "", "2026-05-07 12:37:09", "二组一号"],
        ],
        columns,
    )

    assert [row[1] for row in rows] == ["1_01", "1_02", "2_01"]


def test_registration_import_normalizes_group_sequence_separators():
    columns = ["分组", "序号", "备注", "提交时间", "姓名"]
    rows = note_sheets_api._coerce_registration_import_rows(
        [],
        [
            ["一组", "1-02", "", "2026-05-07 12:35:09", "横线"],
            ["一组", "1－03", "", "2026-05-07 12:36:09", "全角横线"],
            ["二组", "2组04号", "", "2026-05-07 12:37:09", "组号写法"],
        ],
        columns,
    )

    assert [row[1] for row in rows] == ["1_02", "1_03", "2_04"]


def test_note_sheet_excel_import_append_skips_duplicate_registration_order_id(client, session, monkeypatch):
    _configure_system_deepseek(session)
    user = _create_user(session, username="note-sheet-excel-import-duplicate-order-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "重复报名"
    worksheet.append(["序号", "姓名", "微信支付订单号", "提交时间"])
    worksheet.append([1, "重复学员", "4200000000000000000000000000", "2026/5/21 09:46"])
    buffer = io.BytesIO()
    workbook.save(buffer)

    def fake_chat_with_provider(**kwargs):
        return {
            "content": json.dumps(
                {
                    "rows": [
                        {
                            "分组": "",
                            "序号": "1",
                            "提交时间": "2026/5/21 09:46",
                            "姓名": "重复学员",
                            "微信支付订单号": "4200000000000000000000000000",
                        },
                    ],
                    "warnings": [],
                    "mapping_notes": [],
                },
                ensure_ascii=False,
            ),
        }

    monkeypatch.setattr(note_sheets_api, "chat_with_provider", fake_chat_with_provider)

    try:
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["分组", "序号", "提交时间", "姓名", "微信支付订单号"],
                    "rows": [
                        ["5月4日", "123", "2026/5/14 09:15", "已有学员", "4200000000000000000000000000"],
                    ],
                    "grid_rows": [
                        ["分组", "序号", "提交时间", "姓名", "微信支付订单号"],
                        ["5月4日", "123", "2026/5/14 09:15", "已有学员", "4200000000000000000000000000"],
                    ],
                    "data_start_row": 1,
                    "field_row_index": 0,
                },
            },
        )
        assert sheet_response.status_code == 200
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/import-excel-reset",
            data={"instruction": "重复报名", "mode": "append"},
            files={
                "file": (
                    "duplicate.xlsx",
                    buffer.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["imported_count"] == 0
        assert payload["skipped_duplicate_count"] == 1
        assert payload["sheet"]["document_json"]["rows"] == [
            ["5月4日", "123", "2026/5/14 09:15", "已有学员", "4200000000000000000000000000"],
        ]
    finally:
        _clear_user_override()


def test_note_sheet_excel_import_append_skips_duplicate_payment_order_id_on_plain_sheet(client, session, monkeypatch):
    _configure_system_deepseek(session)
    user = _create_user(session, username="note-sheet-excel-import-plain-duplicate-order-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "订单源表"
    worksheet.append(["姓名", "微信支付订单号"])
    worksheet.append(["重复学员", "4200000000000000000000000000"])
    worksheet.append(["新学员", "4200000000000000000000000001"])
    buffer = io.BytesIO()
    workbook.save(buffer)

    def fake_chat_with_provider(**_kwargs):
        return {
            "content": json.dumps(
                {
                    "rows": [
                        {"姓名": "重复学员", "微信支付订单号": "4200000000000000000000000000"},
                        {"姓名": "新学员", "微信支付订单号": "4200000000000000000000000001"},
                    ],
                    "warnings": [],
                    "mapping_notes": [],
                },
                ensure_ascii=False,
            ),
        }

    monkeypatch.setattr(note_sheets_api, "chat_with_provider", fake_chat_with_provider)

    try:
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "普通订单表",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["姓名", "微信支付订单号"],
                    "rows": [["已有学员", "4200000000000000000000000000"]],
                },
            },
        )
        assert sheet_response.status_code == 200
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/import-excel-reset",
            data={"instruction": "普通增量导入", "mode": "append"},
            files={
                "file": (
                    "plain-duplicate.xlsx",
                    buffer.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["imported_count"] == 1
        assert payload["skipped_duplicate_count"] == 1
        assert payload["sheet"]["document_json"]["rows"] == [
            ["已有学员", "4200000000000000000000000000"],
            ["新学员", "4200000000000000000000000001"],
        ]
    finally:
        _clear_user_override()


def test_note_sheet_excel_import_extracts_sparse_rows_without_cell_row_attribute():
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "稀疏表"
    worksheet["B2"] = "1组"
    worksheet["D2"] = "阿丹"
    buffer = io.BytesIO()
    workbook.save(buffer)

    payload = note_sheets_api._extract_excel_workbook_payload(buffer.getvalue(), "sparse.xlsx")

    assert payload["sheets"][0]["rows"] == [
        {"row_number": 2, "values": ["", "1组", "", "阿丹"]},
    ]


def test_registration_standard_user_id_column_styles_include_linked_user_id():
    document, changed = note_sheets_api._apply_registration_standard_user_id_column_styles({
        "schema_version": 1,
        "columns": ["用户ID", "参考信息", "关联用户ID"],
        "rows": [],
        "grid_rows": [["用户ID", "参考信息", "关联用户ID"], ["", "", ""]],
        "data_start_row": 2,
        "field_row_index": 0,
        "column_configs": {
            "用户ID": {"width_mode": "fixed"},
            "关联用户ID": {"width_mode": "fixed"},
        },
        "cell_meta": {
            "0:2": {"style": {"background_color": "#F4B183"}},
        },
        "entity_columns": [
            {"id": "col_user_id", "header": "用户ID"},
            {"id": "col_ref", "header": "参考信息"},
            {"id": "col_linked_user_id", "header": "关联用户ID"},
        ],
        "entity_rows": [
            {"id": "field", "kind": "field"},
            {"id": "actions", "kind": "field_note"},
        ],
        "entity_cells": {
            "field": {
                "col_user_id": {"value": "用户ID", "style": {"background_color": "#9DC3E6"}},
                "col_linked_user_id": {"value": "关联用户ID", "style": {"background_color": "#F4B183"}},
            },
        },
    })

    assert changed is True
    assert document["column_configs"]["用户ID"]["header_background_color"] == "#9DC3E6"
    assert document["column_configs"]["关联用户ID"]["header_background_color"] == "#9DC3E6"
    assert document["column_configs"]["关联用户ID"]["font_family"] == "monospace"
    assert (
        document["column_configs"]["关联用户ID"]["note"]
        == "有的用户账号数据源不统一，这里可以逗号隔开填写其他相关id，会合并到主id数据中汇总进度"
    )
    assert document["cell_meta"]["0:0"]["style"]["background_color"] == "#9DC3E6"
    assert document["cell_meta"]["0:2"]["style"]["background_color"] == "#9DC3E6"
    assert (
        document["entity_cells"]["field"]["col_linked_user_id"]["style"]["background_color"]
        == "#9DC3E6"
    )


def test_registration_header_normalizer_adds_overseas_standard_column():
    document, changed = note_sheets_api._normalize_registration_sheet_header_document({
        "schema_version": 1,
        "columns": ["分组", "序号", "备注", "提交时间", "姓名", "用户ID"],
        "rows": [["一组", "1_01", "", "2026/6/27", "甲", "u1"]],
        "grid_rows": [["分组", "序号", "备注", "提交时间", "姓名", "用户ID"], ["一组", "1_01", "", "2026/6/27", "甲", "u1"]],
        "data_start_row": 1,
        "field_row_index": 0,
        "column_configs": {},
        "cell_meta": {},
    })

    assert changed is True
    assert document["columns"] == ["分组", "序号", "备注", "海外", "提交时间", "姓名", "用户ID"]
    assert document["rows"][0][document["columns"].index("海外")] == ""
    assert document["column_configs"]["海外"]["header_background_color"] == "#9DC3E6"
    assert "回放天数前移" in document["column_configs"]["海外"]["note"]


def test_ensure_registration_linked_user_id_column_uses_standard_header_style():
    document, linked_index = note_sheets_api._ensure_registration_linked_user_id_column({
        "schema_version": 1,
        "columns": ["姓名", "用户ID", "参考信息"],
        "rows": [["学员", "u1", ""]],
        "grid_rows": [["姓名", "用户ID", "参考信息"], ["学员", "u1", ""]],
        "data_start_row": 1,
        "field_row_index": 0,
        "column_configs": {},
        "cell_meta": {},
    })

    assert document["columns"][linked_index] == "关联用户ID"
    assert document["column_configs"]["用户ID"]["header_background_color"] == "#9DC3E6"
    assert document["column_configs"]["关联用户ID"]["header_background_color"] == "#9DC3E6"
    assert document["cell_meta"][f"0:{linked_index}"]["style"]["background_color"] == "#9DC3E6"


def test_note_sheet_excel_import_unknown_row_keys_become_extra_columns():
    rows, extra_columns = note_sheets_api._coerce_note_sheet_excel_import_rows(
        {
            "rows": [
                {
                    "姓名": "阿丹",
                    "微信支付订单号": "`4200003070202605026584858144",
                    "微信号": "adan-wx",
                    "促学金模式": "自觉自律完成学修（无需支付促学金）",
                },
            ],
        },
        ["姓名", "微信支付订单号", "备注", "参考信息"],
    )

    assert extra_columns == ["微信号", "促学金模式"]
    assert rows == [["阿丹", "4200003070202605026584858144", "", "", "adan-wx", "自觉自律完成学修（无需支付促学金）"]]


def test_note_sheet_registration_order_match_updates_order_columns(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-order-match-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    target_columns = [
        "分组",
        "序号",
        "备注",
        "提交时间",
        "姓名",
        "微信昵称",
        "手机号",
        "错误手机号",
        "微信支付订单号",
        "订单日期",
        "商户订单号",
        "订单金额",
        "已返款",
        "用户ID",
        "关联用户ID",
        "匹配得分",
        "参考信息",
    ]
    order_index = target_columns.index("微信支付订单号")
    date_index = target_columns.index("订单日期")
    merchant_index = target_columns.index("商户订单号")
    amount_index = target_columns.index("订单金额")
    refunded_index = target_columns.index("已返款")

    calls: list[dict[str, object]] = []

    def fake_get_kqdb():
        return object()

    def fake_lookup_order(order_id, **kwargs):
        calls.append({"order_id": order_id, **kwargs})
        return {
            "微信支付订单号": f"`{order_id}",
            "订单日期": "202605",
            "商户订单号": "M20260509",
            "订单金额": 550.0,
            "已返款": 0.0,
        }

    monkeypatch.setattr(registration_matching, "_load_attendance_order_lookup_provider", lambda: fake_lookup_order)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "20260509梵呗初阶"})
        workbook_id = workbook_response.json()["id"]
        row = [""] * len(target_columns)
        row[target_columns.index("姓名")] = "阿丹"
        row[order_index] = "4200003070202605026584858144"
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": target_columns,
                    "rows": [row],
                    "grid_rows": [
                        target_columns,
                        [""] * order_index + ["更新订单匹配"] + [""] * (len(target_columns) - order_index - 1),
                        row,
                    ],
                    "data_start_row": 2,
                    "field_row_index": 0,
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/registration/update-order-match",
            params={"workbook_id": workbook_id},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["updated_count"] == 1
        assert payload["skipped_count"] == 0
        assert payload["error_count"] == 0
        updated_row = payload["sheet"]["document_json"]["rows"][0]
        assert updated_row[order_index] == "4200003070202605026584858144"
        assert updated_row[date_index] == "202605"
        assert updated_row[merchant_index] == "M20260509"
        assert updated_row[amount_index] == "550"
        assert updated_row[refunded_index] == "0"
        assert calls[0]["order_id"] == "4200003070202605026584858144"
        assert calls[0]["lookup_mode"] == "db_only"
        assert calls[0]["use_browser"] is False
    finally:
        _clear_user_override()


def test_note_sheet_registration_order_match_fills_payment_order_from_merchant_order(monkeypatch):
    target_columns = [
        "分组",
        "序号",
        "备注",
        "提交时间",
        "姓名",
        "微信昵称",
        "手机号",
        "微信支付订单号",
        "订单日期",
        "商户订单号",
        "订单金额",
        "用户ID",
    ]
    payment_index = target_columns.index("微信支付订单号")
    merchant_index = target_columns.index("商户订单号")

    calls: list[str] = []

    def fake_get_kqdb():
        return object()

    def fake_lookup_order(order_id, **kwargs):
        calls.append(order_id)
        return {
            "微信支付订单号": "`4200003083202605074817502982",
            "订单日期": "202605",
            "商户订单号": "MA2026050712350910796457",
            "订单金额": 499,
        }

    monkeypatch.setattr(registration_matching, "_load_attendance_order_lookup_provider", lambda: fake_lookup_order)

    row = [""] * len(target_columns)
    row[target_columns.index("姓名")] = "李媛"
    row[target_columns.index("微信昵称")] = "李喵喵"
    row[merchant_index] = "MA2026050712350910796457"

    document, summary = note_sheets_api._update_registration_order_match_document(
        {
            "schema_version": 1,
            "columns": target_columns,
            "rows": [row],
            "grid_rows": [target_columns, row],
            "data_start_row": 1,
            "field_row_index": 0,
        }
    )

    updated_row = document["rows"][0]
    assert calls == ["MA2026050712350910796457"]
    assert summary["matched_count"] == 1
    assert updated_row[payment_index] == "4200003083202605074817502982"
    assert updated_row[merchant_index] == "MA2026050712350910796457"


def test_registration_order_match_does_not_store_lookup_exception_in_amount(monkeypatch):
    columns = ["姓名", "微信支付订单号", "订单日期", "商户订单号", "订单金额", "已返款"]

    def raise_lookup_error(*args, **kwargs):
        raise TimeoutError("codepc_mi15 timeout")

    monkeypatch.setattr(registration_matching, "_load_attendance_order_lookup_provider", lambda: raise_lookup_error)
    document, summary = note_sheets_api._update_registration_order_match_document(
        {
            "schema_version": 1,
            "columns": columns,
            "rows": [[
                "魏翊华",
                "4200003209202607258819264619",
                "203209",
                "",
                "调用 codepc_mi15 实时查单失败：HTTPConnectionPool(timeout)",
                "",
            ]],
            "grid_rows": [columns],
            "data_start_row": 1,
            "field_row_index": 0,
        },
    )

    row = document["rows"][0]
    assert summary["error_count"] == 1
    assert row[columns.index("订单日期")] == "202607"
    assert row[columns.index("订单金额")] == ""


def test_registration_standard_order_columns_are_visible():
    columns = ["姓名", "微信支付订单号", "订单日期", "商户订单号", "订单金额"]
    document = {
        "schema_version": 1,
        "columns": columns,
        "rows": [],
        "grid_rows": [columns],
        "column_configs": {
            "微信支付订单号": {"hidden": True, "font_family": "monospace"},
            "订单日期": {"hidden": True, "value_type": "number"},
            "商户订单号": {"hidden": True, "font_family": "monospace"},
            "订单金额": {"hidden": True, "value_type": "number"},
        },
    }

    normalized, changed = note_sheets_api._apply_registration_standard_order_column_visibility(document)

    assert changed is True
    for header in ["微信支付订单号", "订单日期", "商户订单号", "订单金额"]:
        assert normalized["column_configs"][header].get("hidden") is None


def test_note_sheet_registration_order_match_does_not_treat_missing_payment_order_as_complete(monkeypatch):
    target_columns = ["姓名", "微信支付订单号", "订单日期", "商户订单号", "订单金额"]
    payment_index = target_columns.index("微信支付订单号")
    date_index = target_columns.index("订单日期")
    merchant_index = target_columns.index("商户订单号")

    calls: list[str] = []

    def fake_get_kqdb():
        return object()

    def fake_lookup_order(order_id, **kwargs):
        calls.append(order_id)
        return {
            "微信支付订单号": "`4200003127202605117972157495",
            "订单日期": "202605",
            "商户订单号": order_id,
            "订单金额": 499,
        }

    monkeypatch.setattr(registration_matching, "_load_attendance_order_lookup_provider", lambda: fake_lookup_order)

    document, summary = note_sheets_api._update_registration_order_match_document(
        {
            "schema_version": 1,
            "columns": target_columns,
            "rows": [["赵小娟", "", "202605", "MA2026052710091501899627", "499"]],
            "grid_rows": [target_columns, ["赵小娟", "", "202605", "MA2026052710091501899627", "499"]],
            "data_start_row": 1,
            "field_row_index": 0,
        }
    )

    updated_row = document["rows"][0]
    assert calls == ["MA2026052710091501899627"]
    assert summary["already_complete_count"] == 0
    assert updated_row[payment_index] == "4200003127202605117972157495"
    assert updated_row[date_index] == "202605"
    assert updated_row[merchant_index] == "MA2026052710091501899627"


def test_derive_registration_order_month_prefers_merchant_order_timestamp_prefix():
    assert note_sheets_api._derive_registration_order_month("MA2026052710091501899627") == "202605"


def test_note_sheet_registration_order_match_allows_missing_optional_refund_column(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-order-match-no-refund-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    target_columns = ["姓名", "微信支付订单号", "订单日期", "商户订单号", "订单金额"]
    order_index = target_columns.index("微信支付订单号")
    date_index = target_columns.index("订单日期")
    merchant_index = target_columns.index("商户订单号")
    amount_index = target_columns.index("订单金额")

    def fake_get_kqdb():
        return object()

    def fake_lookup_order(order_id, **kwargs):
        return {
            "微信支付订单号": order_id,
            "订单日期": "202605",
            "商户订单号": "M20260509",
            "订单金额": 550,
            "已返款": 0,
        }

    monkeypatch.setattr(registration_matching, "_load_attendance_order_lookup_provider", lambda: fake_lookup_order)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "20260509梵呗初阶"})
        workbook_id = workbook_response.json()["id"]
        row = ["阿丹", "4200003070202605026584858144", "", "", ""]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": target_columns,
                    "rows": [row],
                    "grid_rows": [target_columns, row],
                    "data_start_row": 1,
                    "field_row_index": 0,
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/registration/update-order-match",
            params={"workbook_id": workbook_id},
        )

        assert response.status_code == 200
        updated_row = response.json()["sheet"]["document_json"]["rows"][0]
        assert updated_row[order_index] == "4200003070202605026584858144"
        assert updated_row[date_index] == "202605"
        assert updated_row[merchant_index] == "M20260509"
        assert updated_row[amount_index] == "550"
    finally:
        _clear_user_override()


def test_note_sheet_registration_user_match_updates_user_columns(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-user-match-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    target_columns = ["姓名", "微信昵称", "手机号", "错误手机号", "用户ID", "匹配得分"]
    calls: list[dict[str, object]] = []

    class FakeKqdb:
        def 查找用户(self, names, phones, **kwargs):
            calls.append({"names": names, "phones": phones, **kwargs})
            return "u_adan", 92

    monkeypatch.setattr(registration_matching, "_load_attendance_user_lookup_provider", lambda: FakeKqdb().查找用户)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "20260509梵呗初阶"})
        workbook_id = workbook_response.json()["id"]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": target_columns,
                    "rows": [["阿丹", "阿丹", "15326693765", "", "", ""]],
                    "grid_rows": [
                        target_columns,
                        ["", "", "", "", "更新用户匹配", ""],
                        ["阿丹", "阿丹", "15326693765", "", "", ""],
                    ],
                    "data_start_row": 2,
                    "field_row_index": 0,
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/registration/update-user-match",
            params={"workbook_id": workbook_id},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["updated_count"] == 1
        assert payload["skipped_count"] == 0
        assert payload["error_count"] == 0
        updated_row = payload["sheet"]["document_json"]["rows"][0]
        assert updated_row[target_columns.index("用户ID")] == "u_adan"
        assert updated_row[target_columns.index("匹配得分")] == "92"
        assert calls[0]["names"] == ["阿丹", "阿丹"]
        assert calls[0]["phones"] == ["15326693765"]
        assert calls[0]["course_name"] == "d260509梵呗初阶"
        assert calls[0]["shop_id"] == 1
        assert calls[0]["return_mode"] == 1
    finally:
        _clear_user_override()


def test_note_sheet_registration_user_match_replaces_imported_questionnaire_sequence(session, monkeypatch):
    target_columns = ["姓名", "微信昵称", "手机号", "错误手机号", "用户ID", "匹配得分"]

    def fake_lookup_user(names, phones, **kwargs):
        assert names == ["马丽红", "丽红"]
        assert phones == ["18910535556"]
        return "u_6a6aded9353f6_XycEnAofLs", 90

    monkeypatch.setattr(registration_matching, "_load_attendance_user_lookup_provider", lambda: fake_lookup_user)

    document, summary = note_sheets_api._update_registration_user_match_document(
        {
            "schema_version": 1,
            "columns": target_columns,
            "rows": [["马丽红", "丽红", "18910535556", "", "34037", ""]],
            "grid_rows": [
                target_columns,
                ["马丽红", "丽红", "18910535556", "", "34037", ""],
            ],
            "data_start_row": 1,
            "field_row_index": 0,
        },
        session=session,
        current_user=User(id=1, username="registration-sequence-test", hashed_password="test"),
        course_name="d260901第50届觉观",
        shop_id=1,
        use_browser_fallback=False,
    )

    row = document["rows"][0]
    assert summary["already_complete_count"] == 0
    assert summary["matched_count"] == 1
    assert row[target_columns.index("用户ID")] == "u_6a6aded9353f6_XycEnAofLs"
    assert row[target_columns.index("匹配得分")] == "90"


def test_note_sheet_registration_user_match_uses_browser_fallback_when_db_missing(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-user-match-browser-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    target_columns = ["姓名", "微信昵称", "手机号", "错误手机号", "用户ID", "匹配得分"]
    db_calls: list[dict[str, object]] = []
    remote_calls: list[dict[str, object]] = []

    class FakeKqdb:
        def 查找用户(self, names, phones, **kwargs):
            db_calls.append({"names": names, "phones": phones, **kwargs})
            return "", -1

    def fake_remote_lookup(session, current_user, *, course_name, shop_id, items):
        remote_calls.append(
            {
                "course_name": course_name,
                "shop_id": shop_id,
                "items": items,
            }
        )
        return {items[0]["key"]: {"key": items[0]["key"], "user_id": "u_live"}}

    monkeypatch.setattr(registration_matching, "_load_attendance_user_lookup_provider", lambda: FakeKqdb().查找用户)
    monkeypatch.setattr(registration_matching, "_lookup_registration_users_with_attendance_browser", fake_remote_lookup)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "20260509梵呗初阶.xlsx"})
        workbook_id = workbook_response.json()["id"]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": target_columns,
                    "rows": [["阿丹", "阿丹", "`15326693765", "", "", ""]],
                    "grid_rows": [
                        target_columns,
                        ["", "", "", "", "更新用户匹配", ""],
                        ["阿丹", "阿丹", "`15326693765", "", "", ""],
                    ],
                    "data_start_row": 2,
                    "field_row_index": 0,
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/registration/update-user-match",
            params={"workbook_id": workbook_id},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["updated_count"] == 1
        assert payload["skipped_count"] == 0
        assert payload["error_count"] == 0
        updated_row = payload["sheet"]["document_json"]["rows"][0]
        assert updated_row[target_columns.index("用户ID")] == "u_live"
        assert updated_row[target_columns.index("匹配得分")] == "95"
        assert db_calls[0]["phones"] == ["15326693765"]
        assert db_calls[0]["course_name"] == "d260509梵呗初阶"
        assert remote_calls == [
            {
                "course_name": "d260509梵呗初阶",
                "shop_id": 1,
                "items": [
                        {
                            "key": "0",
                            "names": ["阿丹", "阿丹"],
                            "phones": ["15326693765"],
                        }
                ],
            }
        ]
    finally:
        _clear_user_override()


def test_note_sheet_registration_user_match_run_is_background_and_dedupes(client, session, engine, monkeypatch):
    user = _create_user(session, username="note-sheet-user-match-run-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    target_columns = ["姓名", "微信昵称", "手机号", "错误手机号", "用户ID", "匹配得分"]

    class FakeKqdb:
        def 查找用户(self, names, phones, **kwargs):
            time.sleep(0.15)
            return "u_async", 91

    monkeypatch.setattr(note_sheets_api, "engine", engine)
    monkeypatch.setattr(registration_matching, "engine", engine)
    monkeypatch.setattr(registration_matching, "_load_attendance_user_lookup_provider", lambda: FakeKqdb().查找用户)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "20260509梵呗初阶"})
        workbook_id = workbook_response.json()["id"]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": target_columns,
                    "rows": [["阿丹", "阿丹", "15326693765", "", "", ""]],
                    "grid_rows": [
                        target_columns,
                        ["", "", "", "", "更新用户匹配", ""],
                        ["阿丹", "阿丹", "15326693765", "", "", ""],
                    ],
                    "data_start_row": 2,
                    "field_row_index": 0,
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        start_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/registration/match-runs",
            params={"workbook_id": workbook_id},
            json={"action": "registration_user_match"},
        )
        assert start_response.status_code == 200
        started = start_response.json()
        assert started["status"] in {"pending", "running"}
        assert started["already_running"] is False
        run_id = started["run_id"]

        duplicate_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/registration/match-runs",
            params={"workbook_id": workbook_id},
            json={"action": "registration_user_match"},
        )
        assert duplicate_response.status_code == 200
        duplicate = duplicate_response.json()
        assert duplicate["already_running"] is True
        assert duplicate["run_id"] == run_id

        active_response = client.get(
            f"/api/note-sheets/sheets/{sheet_id}/registration/match-runs/active",
            params={"workbook_id": workbook_id, "action": "registration_user_match"},
        )
        assert active_response.status_code == 200
        assert active_response.json()["run_id"] == run_id

        deadline = time.time() + 3
        final = None
        while time.time() < deadline:
            status_response = client.get(
                f"/api/note-sheets/sheets/{sheet_id}/registration/match-runs/{run_id}",
                params={"workbook_id": workbook_id},
            )
            assert status_response.status_code == 200
            final = status_response.json()
            if final["status"] == "completed":
                break
            time.sleep(0.05)

        assert final is not None
        assert final["status"] == "completed"
        assert final["updated_count"] == 1
        updated_row = final["sheet"]["document_json"]["rows"][0]
        assert updated_row[target_columns.index("用户ID")] == "u_async"
        assert updated_row[target_columns.index("匹配得分")] == "91"
    finally:
        _clear_user_override()


def test_note_sheet_registration_background_run_blocks_related_actions(client, session, engine, monkeypatch):
    user = _create_user(session, username="note-sheet-order-run-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    target_columns = ["姓名", "微信支付订单号", "订单日期", "商户订单号", "订单金额", "已返款"]

    def fake_get_kqdb():
        return object()

    def fake_lookup_order(order_id, **kwargs):
        time.sleep(0.15)
        return {
            "微信支付订单号": order_id,
            "订单日期": "202605",
            "商户订单号": "M20260509",
            "订单金额": 620,
            "已返款": 0,
        }

    monkeypatch.setattr(note_sheets_api, "engine", engine)
    monkeypatch.setattr(registration_matching, "engine", engine)
    monkeypatch.setattr(registration_matching, "_load_attendance_order_lookup_provider", lambda: fake_lookup_order)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "20260509梵呗初阶"})
        workbook_id = workbook_response.json()["id"]
        row = ["阿丹", "4200003070202605026584858144", "", "", "", ""]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": target_columns,
                    "rows": [row],
                    "grid_rows": [target_columns, row],
                    "data_start_row": 1,
                    "field_row_index": 0,
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        start_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/registration/match-runs",
            params={"workbook_id": workbook_id},
            json={"action": "registration_order_match"},
        )
        assert start_response.status_code == 200
        started = start_response.json()
        assert started["status"] in {"pending", "running"}
        run_id = started["run_id"]

        related_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/registration/match-runs",
            params={"workbook_id": workbook_id},
            json={"action": "registration_composite_update"},
        )
        assert related_response.status_code == 200
        related = related_response.json()
        assert related["already_running"] is True
        assert related["run_id"] == run_id
        assert related["action"] == "registration_order_match"

        active_response = client.get(
            f"/api/note-sheets/sheets/{sheet_id}/registration/match-runs/active",
            params={"workbook_id": workbook_id},
        )
        assert active_response.status_code == 200
        assert active_response.json()["run_id"] == run_id

        deadline = time.time() + 3
        final = None
        while time.time() < deadline:
            status_response = client.get(
                f"/api/note-sheets/sheets/{sheet_id}/registration/match-runs/{run_id}",
                params={"workbook_id": workbook_id},
            )
            assert status_response.status_code == 200
            final = status_response.json()
            if final["status"] == "completed":
                break
            time.sleep(0.05)

        assert final is not None
        assert final["status"] == "completed"
        assert final["updated_count"] == 1
        updated_row = final["sheet"]["document_json"]["rows"][0]
        assert updated_row[target_columns.index("商户订单号")] == "M20260509"
    finally:
        _clear_user_override()


def test_note_sheet_registration_order_run_uses_remote_fallback_when_db_missing(client, session, engine, monkeypatch):
    user = _create_user(session, username="note-sheet-order-run-remote-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    target_columns = ["姓名", "微信支付订单号", "订单日期", "商户订单号", "订单金额", "已返款"]
    remote_calls: list[list[str]] = []

    def fake_get_kqdb():
        return object()

    def fake_lookup_order(order_id, **kwargs):
        assert kwargs["lookup_mode"] == "db_only"
        assert kwargs["use_browser"] is False
        return {}

    def fake_remote_order_lookup(session, current_user, *, order_ids):
        remote_calls.append(list(order_ids))
        return [
            {
                "微信支付订单号": order_ids[0],
                "商户订单号": "M20260521",
                "订单金额": 620,
                "已返款": 0,
            }
        ]

    monkeypatch.setattr(note_sheets_api, "engine", engine)
    monkeypatch.setattr(registration_matching, "engine", engine)
    monkeypatch.setattr(registration_matching, "_load_attendance_order_lookup_provider", lambda: fake_lookup_order)
    monkeypatch.setattr(registration_matching, "_lookup_registration_orders_with_attendance_browser", fake_remote_order_lookup)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "20260521念住闯关"})
        workbook_id = workbook_response.json()["id"]
        row = ["赵誉博", "4200003079202605211268357324", "", "", "", ""]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": target_columns,
                    "rows": [row],
                    "grid_rows": [target_columns, row],
                    "data_start_row": 1,
                    "field_row_index": 0,
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        start_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/registration/match-runs",
            params={"workbook_id": workbook_id},
            json={"action": "registration_order_match", "use_browser_fallback": True},
        )
        assert start_response.status_code == 200
        run_id = start_response.json()["run_id"]

        deadline = time.time() + 3
        final = None
        while time.time() < deadline:
            status_response = client.get(
                f"/api/note-sheets/sheets/{sheet_id}/registration/match-runs/{run_id}",
                params={"workbook_id": workbook_id},
            )
            assert status_response.status_code == 200
            final = status_response.json()
            if final["status"] == "completed":
                break
            time.sleep(0.05)

        assert final is not None
        assert final["status"] == "completed"
        assert final["updated_count"] == 1
        assert final["warning_count"] == 0
        assert remote_calls == [["4200003079202605211268357324"]]
        updated_row = final["sheet"]["document_json"]["rows"][0]
        assert updated_row[target_columns.index("订单日期")] == "202605"
        assert updated_row[target_columns.index("商户订单号")] == "M20260521"
        assert updated_row[target_columns.index("订单金额")] == "620"
        assert "订单匹配：补全 1/1" in final["message"]
    finally:
        _clear_user_override()


def test_note_sheet_registration_order_match_audits_completed_refund_remark_with_merchant_order(session, monkeypatch):
    user = _create_user(session, username="note-sheet-order-refund-audit-user")
    target_columns = ["姓名", "备注", "微信支付订单号", "订单日期", "商户订单号", "订单金额", "已返款"]
    remote_calls: list[list[str]] = []

    def fake_get_kqdb():
        return object()

    def fake_lookup_order(order_id, **kwargs):
        assert order_id == "MA2026051816560312333250"
        assert kwargs["lookup_mode"] == "db_only"
        assert kwargs["use_browser"] is False
        return {
            "微信支付订单号": "`4200003054202605183494484451",
            "订单日期": "202605",
            "商户订单号": "MA2026051816560312333250",
            "订单金额": 499,
            "已返款": 0,
        }

    def fake_remote_order_lookup(session_arg, current_user, *, order_ids):
        remote_calls.append(list(order_ids))
        return [
            {
                "微信支付订单号": "`4200003054202605183494484451",
                "商户订单号": "MA2026051816560312333250",
                "订单金额": 499,
                "已返款": 0,
            }
        ]

    monkeypatch.setattr(registration_matching, "_load_attendance_order_lookup_provider", lambda: fake_lookup_order)
    monkeypatch.setattr(registration_matching, "_lookup_registration_orders_with_attendance_browser", fake_remote_order_lookup)

    document = {
        "schema_version": 1,
        "columns": target_columns,
        "rows": [["刘海燕", "已退费", "", "202605", "MA2026051816560312333250", "499", "0"]],
    }

    next_doc, summary = note_sheets_api._update_registration_order_match_document(
        document,
        session=session,
        current_user=user,
        use_browser_fallback=True,
    )

    updated_row = next_doc["rows"][0]
    assert summary["target_count"] == 1
    assert summary["matched_count"] == 1
    assert summary["warning_count"] == 1
    assert remote_calls == [["MA2026051816560312333250"]]
    assert updated_row[target_columns.index("微信支付订单号")] == "4200003054202605183494484451"
    assert updated_row[target_columns.index("已返款")] == "0"
    assert "支付复核异常" in updated_row[target_columns.index("备注")]
    assert "0/499" in updated_row[target_columns.index("备注")]


def test_note_sheet_registration_order_run_defaults_to_remote_fallback_when_db_missing(client, session, engine, monkeypatch):
    user = _create_user(session, username="note-sheet-order-run-default-remote-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    target_columns = ["姓名", "微信支付订单号", "订单日期", "商户订单号", "订单金额"]
    remote_calls: list[list[str]] = []

    def fake_get_kqdb():
        return object()

    def fake_lookup_order(order_id, **kwargs):
        assert kwargs["lookup_mode"] == "db_only"
        assert kwargs["use_browser"] is False
        return {}

    def fake_remote_order_lookup(session, current_user, *, order_ids):
        remote_calls.append(list(order_ids))
        return [
            {
                "微信支付订单号": order_ids[0],
                "商户订单号": "M20260601",
                "订单金额": 620,
            }
        ]

    monkeypatch.setattr(note_sheets_api, "engine", engine)
    monkeypatch.setattr(registration_matching, "engine", engine)
    monkeypatch.setattr(registration_matching, "_load_attendance_order_lookup_provider", lambda: fake_lookup_order)
    monkeypatch.setattr(registration_matching, "_lookup_registration_orders_with_attendance_browser", fake_remote_order_lookup)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "20260601念住闯关"})
        workbook_id = workbook_response.json()["id"]
        row = ["饶彦", "4200003135202606011298497449", "", "", ""]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": target_columns,
                    "rows": [row],
                    "grid_rows": [target_columns, row],
                    "data_start_row": 1,
                    "field_row_index": 0,
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        start_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/registration/match-runs",
            params={"workbook_id": workbook_id},
            json={"action": "registration_order_match"},
        )
        assert start_response.status_code == 200
        started = start_response.json()
        assert started["use_browser_fallback"] is True
        run_id = started["run_id"]

        deadline = time.time() + 3
        final = None
        while time.time() < deadline:
            status_response = client.get(
                f"/api/note-sheets/sheets/{sheet_id}/registration/match-runs/{run_id}",
                params={"workbook_id": workbook_id},
            )
            assert status_response.status_code == 200
            final = status_response.json()
            if final["status"] == "completed":
                break
            time.sleep(0.05)

        assert final is not None
        assert final["status"] == "completed"
        assert final["use_browser_fallback"] is True
        assert remote_calls == [["4200003135202606011298497449"]]
        updated_row = final["sheet"]["document_json"]["rows"][0]
        assert updated_row[target_columns.index("订单日期")] == "202606"
        assert updated_row[target_columns.index("商户订单号")] == "M20260601"
        assert updated_row[target_columns.index("订单金额")] == "620"
    finally:
        _clear_user_override()


def test_note_sheet_registration_order_match_derives_missing_order_month_without_remote(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-order-date-derive-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    target_columns = ["姓名", "微信支付订单号", "订单日期", "商户订单号", "订单金额", "已返款"]
    lookup_calls: list[str] = []

    def fake_get_kqdb():
        return object()

    def fake_lookup_order(order_id, **kwargs):
        lookup_calls.append(order_id)
        return {}

    def fake_remote_order_lookup(*args, **kwargs):
        raise AssertionError("只缺订单日期时不应启动远程查单")

    monkeypatch.setattr(registration_matching, "_load_attendance_order_lookup_provider", lambda: fake_lookup_order)
    monkeypatch.setattr(registration_matching, "_lookup_registration_orders_with_attendance_browser", fake_remote_order_lookup)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "20260521念住闯关"})
        workbook_id = workbook_response.json()["id"]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": target_columns,
                    "rows": [["赵誉博", "4200003079202605211268357324", "", "TFD61Z-0OZRE8O-GRZQ", "620", "0"]],
                    "grid_rows": [
                        target_columns,
                        ["赵誉博", "4200003079202605211268357324", "", "TFD61Z-0OZRE8O-GRZQ", "620", "0"],
                    ],
                    "data_start_row": 1,
                    "field_row_index": 0,
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/registration/update-order-match",
            params={"workbook_id": workbook_id},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["updated_count"] == 1
        assert lookup_calls == []
        updated_row = payload["sheet"]["document_json"]["rows"][0]
        assert updated_row[target_columns.index("订单日期")] == "202605"
    finally:
        _clear_user_override()


def test_registration_order_month_uses_protocol_date_instead_of_false_prefix_date() -> None:
    assert note_sheets_api._derive_registration_order_month("4200003132202607235532263286") == "202607"
    assert note_sheets_api._derive_registration_order_month("1000107301202607230101725560") == "202607"
    assert note_sheets_api._derive_registration_order_month("4200003209202607258819264619") == "202607"
    assert (
        note_sheets_api._normalize_registration_order_month_value(
            "203209",
            "4200003209202607258819264619",
        )
        == "202607"
    )


def test_note_sheet_registration_composite_run_updates_matches_and_attendance(client, session, engine, monkeypatch):
    user = _create_user(session, username="note-sheet-composite-run-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    registration_columns = [
        "分组",
        "序号",
        "备注",
        "提交时间",
        "姓名",
        "微信昵称",
        "手机号",
        "错误手机号",
        "微信支付订单号",
        "订单日期",
        "商户订单号",
        "订单金额",
        "已返款",
        "用户ID",
        "关联用户ID",
        "匹配得分",
    ]
    attendance_columns = [
        "报名日期",
        "学号",
        "姓名",
        "昵称",
        "商户订单号",
        "用户ID",
        "禅客",
        "优秀学员评分",
        "完成视频数",
        "视频应返款",
        "打卡应返款",
        "总应返款",
        "已返款",
        "订单金额",
        "当前应返款",
        "返款配置",
        "打卡数",
        "第01课",
        "第02课",
        "追踪状态",
        "冻结时间",
        "规则版本",
        "关联用户ID",
    ]

    def fake_get_kqdb():
        class FakeKqdb:
            def 查找用户(self, names, phones, **kwargs):
                return "u_new", 95

        return FakeKqdb()

    def fake_lookup_order(order_id, **kwargs):
        return {
            "微信支付订单号": order_id,
            "订单日期": "202605",
            "商户订单号": "M20260521",
            "订单金额": 620,
            "已返款": 0,
        }

    monkeypatch.setattr(note_sheets_api, "engine", engine)
    monkeypatch.setattr(registration_matching, "engine", engine)
    monkeypatch.setattr(registration_matching, "_load_attendance_user_lookup_provider", lambda: fake_get_kqdb().查找用户)
    monkeypatch.setattr(registration_matching, "_load_attendance_order_lookup_provider", lambda: fake_lookup_order)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "20260521念住闯关"})
        workbook_id = workbook_response.json()["id"]
        registration_row = ["5月4日", "124", "", "2099/5/21 09:46:30", "赵誉博", "赵玉博", "17702935475", "", "4200003079202605211268357324", "", "", "", "", "", ""]
        registration_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": registration_columns,
                    "rows": [registration_row],
                    "grid_rows": [registration_columns, registration_row],
                    "data_start_row": 1,
                    "field_row_index": 0,
                },
            },
        )
        registration_sheet_id = registration_response.json()["id"]
        attendance_rows = [
            [
                "2099-05-14 09:15",
                "123",
                "旧学员",
                "旧昵称",
                "M20260514",
                "u_old",
                "=AND(J2>=11,Q2>=7)*1",
                "0",
                "8",
                "160",
                "100",
                '=MIN(IFERROR(J2+K2+N2-$N$1,0),N2)',
                "220",
                "620",
                '=OR(LEN(E2)=19,LEN(E2)=24)*(L2-M2)',
                '=IF(O2>0,TEXTJOIN(",",TRUE,E2,O2,"念住闯关每日返款",E2&"_day"&$O$1),"")',
                "7",
                "1遍/99%",
                "1遍/100%",
                "追踪中",
                "",
                "当前规则",
            ],
            [
                "2020-03-11 11:41",
                "115",
                "历史学员",
                "历史昵称",
                "M20260311",
                "u_history",
                "0",
                "0",
                "0",
                "40",
                "0",
                "40",
                "40",
                "620",
                "0",
                "",
                "",
                "1遍/137%",
                "3遍/210%",
                "已冻结",
                "2026-05-01 08:00:00",
                "当前规则",
            ],
        ]
        attendance_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "考勤表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": attendance_columns,
                    "rows": attendance_rows,
                    "grid_rows": [attendance_columns, *attendance_rows],
                    "data_start_row": 1,
                    "formula_reference_origin": "sheet_v2",
                    "field_row_index": 0,
                    "cell_meta": {
                        "1:16": {"style": {"background_color": "#FFFFBB"}},
                        "1:17": {"style": {"background_color": "#80FF80"}},
                        "1:18": {"style": {"background_color": "#80FF80"}},
                        "2:0": {"style": {"background_color": "#F2F2F2", "text_color": "#6B7280"}},
                        "2:1": {"style": {"background_color": "#F2F2F2", "text_color": "#6B7280"}},
                        "2:17": {"style": {"background_color": "#80FF80"}},
                        "2:18": {"style": {"background_color": "#80FF80"}},
                    },
                },
            },
        )
        attendance_sheet_id = attendance_response.json()["id"]

        start_response = client.post(
            f"/api/note-sheets/sheets/{registration_sheet_id}/registration/match-runs",
            params={"workbook_id": workbook_id},
            json={"action": "registration_composite_update"},
        )
        assert start_response.status_code == 200
        run_id = start_response.json()["run_id"]

        deadline = time.time() + 3
        final = None
        while time.time() < deadline:
            status_response = client.get(
                f"/api/note-sheets/sheets/{registration_sheet_id}/registration/match-runs/{run_id}",
                params={"workbook_id": workbook_id},
            )
            assert status_response.status_code == 200
            final = status_response.json()
            if final["status"] == "completed":
                break
            time.sleep(0.05)

        assert final is not None
        assert final["status"] == "completed"
        assert final["updated_count"] >= 7
        registration_updated = final["sheet"]["document_json"]["rows"][0]
        assert registration_updated[registration_columns.index("商户订单号")] == "M20260521"
        assert registration_updated[registration_columns.index("用户ID")] == "u_new"
        assert registration_updated[registration_columns.index("匹配得分")] == "95"

        attendance_detail = client.get(
            f"/api/note-sheets/sheets/{attendance_sheet_id}",
            params={"workbook_id": workbook_id, "paginate": "false"},
        )
        assert attendance_detail.status_code == 200
        attendance_updated_rows = attendance_detail.json()["document_json"]["rows"]
        assert attendance_updated_rows[1][attendance_columns.index("学号")] == "124"
        assert attendance_updated_rows[1][attendance_columns.index("报名日期")] == "2099-05-21 09:46"
        assert attendance_updated_rows[1][attendance_columns.index("姓名")] == "赵誉博"
        assert attendance_updated_rows[1][attendance_columns.index("昵称")] == "赵玉博"
        assert attendance_updated_rows[1][attendance_columns.index("商户订单号")] == "M20260521"
        assert attendance_updated_rows[1][attendance_columns.index("用户ID")] == "u_new"
        assert attendance_updated_rows[1][attendance_columns.index("禅客")] == '=IF(AND(I3>=11,Q3>=7),"是","")'
        assert attendance_updated_rows[1][attendance_columns.index("完成视频数")] == '=COUNTIF(R3:S3,"*完成*")+COUNTIF(R3:S3,"*回放*")'
        assert attendance_updated_rows[1][attendance_columns.index("打卡应返款")] == "0"
        assert attendance_updated_rows[1][attendance_columns.index("总应返款")] == '=IF(N3>0,MIN(MAX(IFERROR(J3+K3+N3-IF($N$1>0,$N$1,N3),0),0),N3),0)'
        assert attendance_updated_rows[1][attendance_columns.index("已返款")] == "0"
        assert attendance_updated_rows[1][attendance_columns.index("订单金额")] == "620"
        assert attendance_updated_rows[1][attendance_columns.index("当前应返款")] == '=IF(N3>0,L3-M3,0)'
        assert attendance_updated_rows[1][attendance_columns.index("返款配置")] == '=IF(O3>0,TEXTJOIN(",",TRUE,E3,O3,"念住闯关每日返款",E3&"_day"&$O$1),"")'
        assert attendance_updated_rows[1][attendance_columns.index("打卡数")] == ""
        assert attendance_updated_rows[1][attendance_columns.index("第01课")] == ""
        assert attendance_updated_rows[1][attendance_columns.index("第02课")] == ""
        assert attendance_updated_rows[1][attendance_columns.index("追踪状态")] == "追踪中"
        assert attendance_updated_rows[1][attendance_columns.index("规则版本")] == "当前规则"
        assert attendance_updated_rows[2][attendance_columns.index("学号")] == "115"
        attendance_cell_meta = attendance_detail.json()["document_json"]["cell_meta"]
        assert "2:0" not in attendance_cell_meta
        assert "2:16" not in attendance_cell_meta
        assert "2:17" not in attendance_cell_meta
        assert "2:18" not in attendance_cell_meta
        assert attendance_cell_meta["3:0"]["style"]["background_color"] == "#F2F2F2"
    finally:
        _clear_user_override()


def test_note_sheet_registration_order_match_skips_rows_without_registration_payload(monkeypatch):
    columns = [
        "分组",
        "序号",
        "备注",
        "提交时间",
        "姓名",
        "微信昵称",
        "手机号",
        "错误手机号",
        "微信支付订单号",
        "订单日期",
        "商户订单号",
        "订单金额",
        "已返款",
        "用户ID",
        "匹配得分",
    ]
    rows = [
        ["", "", "", "", "", "", "", "", "", "", "MA2026062507164532425798", "", "", "", ""],
        ["一组", "1_01", "", "2026/6/25 10:00:00", "张三", "三三", "13800138000", "", "", "", "MA2026062507164532425798", "", "", "", ""],
    ]

    calls: list[str] = []

    def fake_get_kqdb():
        return object()

    def fake_lookup_order(order_id, **kwargs):
        calls.append(order_id)
        return {
            "微信支付订单号": "4200000000000000000",
            "订单日期": "202606",
            "商户订单号": order_id,
            "订单金额": 499,
            "已返款": 0,
        }

    monkeypatch.setattr(registration_matching, "_load_attendance_order_lookup_provider", lambda: fake_lookup_order)

    document, summary = note_sheets_api._update_registration_order_match_document(
        {
            "schema_version": 1,
            "columns": columns,
            "rows": rows,
            "grid_rows": [columns, *rows],
            "data_start_row": 1,
            "field_row_index": 0,
        }
    )

    updated_rows = document["rows"]
    assert calls == ["MA2026062507164532425798"]
    assert updated_rows[0][columns.index("订单金额")] == ""
    assert updated_rows[0][columns.index("订单日期")] == ""
    assert updated_rows[1][columns.index("订单金额")] == "499"
    assert summary["invalid_count"] == 1
    assert summary["matched_count"] == 1


def test_note_sheet_registration_attendance_sync_removes_empty_identity_rows():
    registration_columns = ["分组", "序号", "提交时间", "姓名", "微信昵称", "手机号", "商户订单号", "订单金额", "用户ID"]
    attendance_columns = ["分组", "学号", "姓名", "昵称", "禅客", "商户订单号", "订单金额", "当前应返款"]
    registration_rows = [
        ["一组", "1_01", "2026/6/25 10:00:00", "张三", "三三", "13800138000", "MA-1", "499", "u1"],
    ]
    attendance_rows = [
        ["一组", "1_01", "张三", "三三", "0", "MA-1", "499", "0"],
        ["", "", "", "", "0", "", "499", "0"],
        ["", "", "", "", "0", "", "499", "0"],
    ]

    document, summary = note_sheets_api._sync_registration_rows_to_attendance_document(
        {
            "schema_version": 1,
            "columns": registration_columns,
            "rows": registration_rows,
            "grid_rows": [registration_columns, *registration_rows],
            "data_start_row": 1,
            "field_row_index": 0,
        },
        {
            "schema_version": 1,
            "columns": attendance_columns,
            "rows": attendance_rows,
            "grid_rows": [attendance_columns, *attendance_rows],
            "data_start_row": 1,
            "field_row_index": 0,
        },
    )

    assert document["rows"] == [["一组", "1_01", "张三", "三三", "0", "MA-1", "499", "0"]]
    assert summary["repaired_count"] >= 2
    assert summary["updated_count"] >= 2


def test_note_sheet_registration_attendance_sync_repairs_incomplete_existing_row():
    registration_columns = [
        "分组",
        "序号",
        "提交时间",
        "姓名",
        "微信昵称",
        "手机号",
        "微信支付订单号",
        "订单日期",
        "商户订单号",
        "订单金额",
        "已返款",
        "用户ID",
        "关联用户ID",
        "匹配得分",
    ]
    attendance_columns = [
        "报名日期",
        "学号",
        "姓名",
        "昵称",
        "商户订单号",
        "用户ID",
        "禅客",
        "优秀学员评分",
        "完成视频数",
        "视频应返款",
        "打卡应返款",
        "总应返款",
        "已返款",
        "订单金额",
        "当前应返款",
        "返款配置",
        "打卡数",
        "第01课",
        "追踪状态",
        "冻结时间",
        "规则版本",
        "关联用户ID",
    ]
    registration_doc = {
        "schema_version": 1,
        "columns": registration_columns,
        "rows": [[
            "5月4日",
            "124",
                "2099/5/21 09:46:30",
            "赵誉博",
            "赵玉博",
            "17702935475",
            "4200003079202605211268357324",
            "202605",
            "M20260521",
            "620",
            "0",
            "u_new",
            "u_linked",
            "95",
        ]],
    }
    attendance_doc = {
        "schema_version": 1,
        "columns": attendance_columns,
        "data_start_row": 1,
        "formula_reference_origin": "sheet_v2",
        "rows": [
            [
                "2099-05-14 09:15",
                "123",
                "旧学员",
                "旧昵称",
                "M20260514",
                "u_old",
                "=AND(J2>=11,Q2>=7)*1",
                "0",
                "8",
                "160",
                "100",
                '=MIN(IFERROR(J2+K2+N2-$N$1,0),N2)',
                "220",
                "620",
                '=OR(LEN(E2)=19,LEN(E2)=24)*(L2-M2)',
                '=IF(O2>0,TEXTJOIN(",",TRUE,E2,O2,"念住闯关每日返款",E2&"_day"&$O$1),"")',
                "7",
                "1遍/99%",
                "追踪中",
                "",
                "当前规则",
                "",
            ],
            ["2099-05-21 09:46", "124", "赵誉博", "赵玉博", "M20260521", "u_new", "", "0", "0", "0", "0", "", "", "", "", "", "", "", "追踪中", "", "当前规则", ""],
            ["03/11 11:41", "115", "历史学员", "历史昵称", "M20260311", "u_history", "0", "0", "0", "40", "0", "40", "40", "620", "0", "", "", "1遍/137%", "已冻结", "2026-05-01 08:00:00", "当前规则", ""],
        ],
        "grid_rows": [attendance_columns],
        "entity_rows": [
            {"id": "row_header", "kind": "field"},
            {"id": "row_old", "kind": "data"},
            {"id": "row_new", "kind": "data"},
            {"id": "row_archived", "kind": "data"},
        ],
        "entity_columns": [
            {"id": f"col_{index}", "header": header}
            for index, header in enumerate(attendance_columns)
        ],
        "entity_cells": {
            "row_new": {
                "col_0": {"style": {"background_color": "#F2F2F2", "text_color": "#6B7280"}, "value": "2099-05-21 09:46"},
                "col_1": {"style": {"background_color": "#F2F2F2", "text_color": "#6B7280"}, "value": "124"},
                "col_17": {"style": {"background_color": "#80FF80"}},
            },
            "row_archived": {
                "col_0": {"style": {"background_color": "#F2F2F2", "text_color": "#6B7280"}, "value": "03/11 11:41"},
            },
        },
        "cell_meta": {
            "2:0": {"style": {"background_color": "#F2F2F2", "text_color": "#6B7280"}},
            "2:1": {"style": {"background_color": "#F2F2F2", "text_color": "#6B7280"}},
            "3:0": {"style": {"background_color": "#F2F2F2", "text_color": "#6B7280"}},
        },
    }

    next_doc, summary = note_sheets_api._sync_registration_rows_to_attendance_document(registration_doc, attendance_doc)

    assert summary["inserted_count"] == 0
    assert summary["repaired_count"] >= 10
    repaired_row = next_doc["rows"][1]
    assert repaired_row[attendance_columns.index("报名日期")] == "2099-05-21 09:46"
    assert repaired_row[attendance_columns.index("禅客")] == '=IF(AND(I3>=11,Q3>=7),"是","")'
    assert repaired_row[attendance_columns.index("完成视频数")] == '=COUNTIF(R3,"*完成*")+COUNTIF(R3,"*回放*")'
    assert repaired_row[attendance_columns.index("总应返款")] == '=IF(N3>0,MIN(MAX(IFERROR(J3+K3+N3-IF($N$1>0,$N$1,N3),0),0),N3),0)'
    assert repaired_row[attendance_columns.index("已返款")] == "0"
    assert repaired_row[attendance_columns.index("订单金额")] == "620"
    assert repaired_row[attendance_columns.index("关联用户ID")] == "u_linked"
    assert repaired_row[attendance_columns.index("当前应返款")] == '=IF(N3>0,L3-M3,0)'
    assert repaired_row[attendance_columns.index("打卡数")] == ""
    assert "2:0" not in next_doc["cell_meta"]
    assert next_doc["cell_meta"]["3:0"]["style"]["background_color"] == "#F2F2F2"
    assert "style" not in next_doc["entity_cells"]["row_new"]["col_0"]
    assert "style" not in next_doc["entity_cells"]["row_new"]["col_1"]
    assert "col_17" not in next_doc["entity_cells"]["row_new"]
    assert next_doc["entity_cells"]["row_archived"]["col_0"]["style"]["background_color"] == "#F2F2F2"


def test_attendance_current_refund_formula_exposes_over_refund_without_creating_payment_config():
    columns = ["商户订单号", "总应返款", "已返款", "订单金额", "当前应返款", "返款配置"]

    current_formula = note_sheets_api._build_attendance_current_refund_formula(columns, row_number=2)
    payment_formula = note_sheets_api._build_attendance_refund_config_formula(columns, row_number=2)

    assert current_formula == "=IF(D2>0,B2-C2,0)"
    assert payment_formula == '=IF(E2>0,TEXTJOIN(",",TRUE,A2,E2,"念住闯关每日返款",A2&"_day"&$E$1),"")'


def test_note_sheet_registration_user_id_detection_replaces_stale_primary_id(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-detect-replace-stale-user-id")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)
    rebuild_calls: list[str] = []

    monkeypatch.setattr(registration_detection, "_query_registration_detection_user_ids_by_phone", lambda phone: ["u_real"])

    def fake_rebuild(_session, *, attendance, course_name):
        rebuild_calls.append(course_name)
        return {"ok": True, "attendance_sheet_id": int(attendance.numeric_id or attendance.id)}

    monkeypatch.setattr(note_sheets_api, "_rebuild_registration_attendance_after_user_id_detection", fake_rebuild)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "第47届觉观"})
        workbook_id = workbook_response.json()["id"]
        registration_columns = ["姓名", "微信昵称", "手机号", "用户ID", "参考信息", "关联用户ID"]
        registration_row = ["学员", "学员昵称", "18800000000", "u_stale", "", ""]
        registration_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": registration_columns,
                    "rows": [registration_row],
                    "grid_rows": [registration_columns, registration_row],
                    "data_start_row": 1,
                    "field_row_index": 0,
                },
            },
        )
        assert registration_response.status_code == 200
        registration_sheet_id = registration_response.json()["id"]
        initial_version = registration_response.json()["version"]
        for title, document_json in [
            ("考勤表", {"columns": ["姓名", "用户ID"], "rows": [], "grid_rows": [["姓名", "用户ID"]], "data_start_row": 1}),
            ("视频数据", {"columns": ["user_id2", "nickname"], "rows": [["u_real", "学员昵称"]], "grid_rows": [["user_id2", "nickname"], ["u_real", "学员昵称"]], "data_start_row": 1}),
        ]:
            response = client.post(
                "/api/note-sheets/sheets",
                json={
                    "title": title,
                    "workbook_id": workbook_id,
                    "document_json": {"schema_version": 1, **document_json},
                },
            )
            assert response.status_code == 200

        stale_response = client.post(
            f"/api/note-sheets/sheets/{registration_sheet_id}/registration/detect-user-id",
            params={"workbook_id": workbook_id},
            json={"row_index": 0, "base_version": initial_version + 1},
        )
        assert stale_response.status_code == 409

        response = client.post(
            f"/api/note-sheets/sheets/{registration_sheet_id}/registration/detect-user-id",
            params={"workbook_id": workbook_id},
            json={"row_index": 0, "base_version": initial_version},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "applied"
        assert payload["applied_to"] == "用户ID"
        updated_row = payload["sheet"]["document_json"]["rows"][0]
        assert updated_row[registration_columns.index("用户ID")] == "u_real"
        assert updated_row[registration_columns.index("关联用户ID")] == ""
        assert "原用户ID：u_stale" in updated_row[registration_columns.index("参考信息")]
        assert rebuild_calls == ["第47届觉观"]
    finally:
        _clear_user_override()


def test_note_sheet_registration_user_id_detection_adds_alias_when_primary_has_progress(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-detect-add-linked-user-id")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)
    rebuild_calls: list[str] = []

    monkeypatch.setattr(registration_detection, "_query_registration_detection_user_ids_by_phone", lambda phone: ["u_alias"])

    def fake_rebuild(_session, *, attendance, course_name):
        rebuild_calls.append(course_name)
        return {"ok": True}

    monkeypatch.setattr(note_sheets_api, "_rebuild_registration_attendance_after_user_id_detection", fake_rebuild)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "第47届觉观"})
        workbook_id = workbook_response.json()["id"]
        registration_columns = ["姓名", "微信昵称", "手机号", "用户ID", "参考信息", "关联用户ID"]
        registration_row = ["闫子翼", "阿紫", "18800000000", "u_primary", "", ""]
        registration_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": registration_columns,
                    "rows": [registration_row],
                    "grid_rows": [registration_columns, registration_row],
                    "data_start_row": 1,
                    "field_row_index": 0,
                },
            },
        )
        assert registration_response.status_code == 200
        registration_sheet_id = registration_response.json()["id"]
        for title, document_json in [
            ("考勤表", {"columns": ["姓名", "用户ID"], "rows": [], "grid_rows": [["姓名", "用户ID"]], "data_start_row": 1}),
            (
                "视频数据",
                {
                    "columns": ["user_id2", "nickname", "lesson_id"],
                    "rows": [["u_primary", "阿紫", 1], ["u_alias", "阿紫", 3]],
                    "grid_rows": [["user_id2", "nickname", "lesson_id"], ["u_primary", "阿紫", 1], ["u_alias", "阿紫", 3]],
                    "data_start_row": 1,
                },
            ),
        ]:
            response = client.post(
                "/api/note-sheets/sheets",
                json={
                    "title": title,
                    "workbook_id": workbook_id,
                    "document_json": {"schema_version": 1, **document_json},
                },
            )
            assert response.status_code == 200

        response = client.post(
            f"/api/note-sheets/sheets/{registration_sheet_id}/registration/detect-user-id",
            params={"workbook_id": workbook_id},
            json={"row_index": 0},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "applied"
        assert payload["applied_to"] == "关联用户ID"
        updated_row = payload["sheet"]["document_json"]["rows"][0]
        assert updated_row[registration_columns.index("用户ID")] == "u_primary"
        assert updated_row[registration_columns.index("关联用户ID")] == "u_alias"
        assert "原用户ID：u_primary" in updated_row[registration_columns.index("参考信息")]
        assert rebuild_calls == ["第47届觉观"]
    finally:
        _clear_user_override()


def test_note_sheet_registration_user_id_detection_promotes_existing_linked_progress_id(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-detect-promote-linked-user-id")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)
    monkeypatch.setattr(
        note_sheets_api,
        "_rebuild_registration_attendance_after_user_id_detection",
        lambda _session, *, attendance, course_name: {"ok": True},
    )

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "第47届觉观"})
        workbook_id = workbook_response.json()["id"]
        registration_columns = ["姓名", "手机号", "用户ID", "参考信息", "关联用户ID"]
        registration_row = ["学员", "18800000000", "u_stale", "", "u_real"]
        registration_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": registration_columns,
                    "rows": [registration_row],
                    "grid_rows": [registration_columns, registration_row],
                    "data_start_row": 1,
                    "field_row_index": 0,
                },
            },
        )
        assert registration_response.status_code == 200
        registration_sheet_id = registration_response.json()["id"]
        for title, document_json in [
            ("考勤表", {"columns": ["姓名", "用户ID"], "rows": [], "grid_rows": [["姓名", "用户ID"]], "data_start_row": 1}),
            ("视频数据", {"columns": ["user_id2"], "rows": [["u_real"]], "grid_rows": [["user_id2"], ["u_real"]], "data_start_row": 1}),
        ]:
            response = client.post(
                "/api/note-sheets/sheets",
                json={
                    "title": title,
                    "workbook_id": workbook_id,
                    "document_json": {"schema_version": 1, **document_json},
                },
            )
            assert response.status_code == 200

        response = client.post(
            f"/api/note-sheets/sheets/{registration_sheet_id}/registration/detect-user-id",
            params={"workbook_id": workbook_id},
            json={"row_index": 0},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "applied"
        updated_row = payload["sheet"]["document_json"]["rows"][0]
        assert updated_row[registration_columns.index("用户ID")] == "u_real"
        assert updated_row[registration_columns.index("关联用户ID")] == ""
        assert "关联用户ID已有唯一课程数据" in updated_row[registration_columns.index("参考信息")]
    finally:
        _clear_user_override()


def test_note_sheet_registration_attendance_sync_refreshes_expired_tracking_rows():
    columns = [
        "报名日期",
        "学号",
        "姓名",
        "昵称",
        "当前应返款",
        "追踪分组",
        "追踪状态",
        "追踪截止日",
        "冻结时间",
        "规则版本",
    ]
    attendance_doc = {
        "schema_version": 1,
        "columns": columns,
        "data_start_row": 1,
        "formula_reference_origin": "sheet_v2",
        "rows": [
            ["2026-03-22 23:17", "116", "李龙", "李龙", "=(E2>0)*1", "B组", "追踪中", "2026-05-22", "", "当前规则"],
            ["2026-05-21 09:46", "124", "赵誉博", "赵玉博", "=(E3>0)*1", "5月4日", "追踪中", "", "", "当前规则"],
            ["2026-03-11 11:41", "115", "历史学员", "历史昵称", "=(E4>0)*1", "A组", "已冻结", "2026-05-11", "2026-05-16 14:07:07", "当前规则"],
        ],
        "grid_rows": [columns],
    }

    next_doc, repaired_count = note_sheets_api._order_attendance_rows_by_dynamic_expiration(
        attendance_doc,
        now=date(2026, 6, 1),
    )

    assert repaired_count > 0
    rows = next_doc["rows"]
    assert [row[columns.index("学号")] for row in rows] == ["124", "116", "115"]
    assert rows[0][columns.index("追踪分组")] == "5月4日"
    assert rows[0][columns.index("追踪状态")] == "追踪中"
    assert rows[0][columns.index("追踪截止日")] == "2026-07-21"
    assert rows[1][columns.index("追踪分组")] == "A组"
    assert rows[1][columns.index("追踪状态")] == "已冻结"
    assert rows[1][columns.index("追踪截止日")] == "2026-05-22"
    assert rows[1][columns.index("冻结时间")]
    assert next_doc["cell_meta"]["2:0"]["style"]["background_color"] == "#F2F2F2"
    assert next_doc["cell_meta"]["2:0"]["style"]["text_color"] == "#6B7280"
    assert next_doc["cell_meta"]["2:1"]["style"]["background_color"] == "#F2F2F2"
    assert rows[0][columns.index("当前应返款")] == "=(E2>0)*1"


def test_attendance_dynamic_expiration_repairs_missing_archived_styles_without_state_change():
    columns = ["报名日期", "学号", "追踪状态", "冻结时间", "第01课"]
    attendance_doc = {
        "schema_version": 1,
        "columns": columns,
        "data_start_row": 1,
        "grid_rows": [columns],
        "rows": [["2020-03-22 23:17", "116", "已冻结", "2020-05-22 08:00:00", "1遍/137%"]],
        "cell_meta": {
            "1:0": {"style": {"background_color": "#F2F2F2", "text_color": "#6B7280"}},
            "1:1": {"style": {"background_color": "#F2F2F2", "text_color": "#6B7280"}},
        },
    }

    next_doc, repaired_count = note_sheets_api._order_attendance_rows_by_dynamic_expiration(
        attendance_doc,
        now=date(2026, 6, 1),
    )

    assert repaired_count > 0
    for column_index in range(len(columns)):
        assert next_doc["cell_meta"][f"1:{column_index}"]["style"] == {
            "background_color": "#F2F2F2",
            "text_color": "#6B7280",
        }


def test_note_sheet_registration_attendance_sync_refreshes_tracking_without_new_rows():
    registration_columns = ["序号", "提交时间", "姓名", "微信昵称", "用户ID"]
    attendance_columns = ["报名日期", "学号", "姓名", "昵称", "追踪分组", "追踪状态", "追踪截止日", "冻结时间"]
    registration_doc = {
        "schema_version": 1,
        "columns": registration_columns,
        "rows": [["116", "2020-03-22 23:17", "李龙", "李龙", "u_old"]],
    }
    attendance_doc = {
        "schema_version": 1,
        "columns": attendance_columns,
        "data_start_row": 1,
        "grid_rows": [attendance_columns],
        "rows": [["2020-03-22 23:17", "116", "李龙", "李龙", "B组", "追踪中", "2020-05-22", ""]],
        "cell_meta": {},
    }

    next_doc, summary = note_sheets_api._sync_registration_rows_to_attendance_document(
        registration_doc,
        attendance_doc,
    )

    assert summary["repaired_count"] > 0
    assert next_doc["rows"][0][attendance_columns.index("追踪分组")] == "A组"
    assert next_doc["rows"][0][attendance_columns.index("追踪状态")] == "已冻结"
    for column_index in range(len(attendance_columns)):
        assert next_doc["cell_meta"][f"1:{column_index}"]["style"] == {
            "background_color": "#F2F2F2",
            "text_color": "#6B7280",
        }


def test_note_sheet_registration_attendance_sync_allows_attendance_without_user_id():
    registration_columns = ["序号", "提交时间", "姓名", "微信昵称", "商户订单号", "用户ID", "匹配得分"]
    attendance_columns = ["报名日期", "学号", "姓名", "昵称", "商户订单号", "打卡数"]
    registration_doc = {
        "schema_version": 1,
        "columns": registration_columns,
        "rows": [["124", "2026/5/21 09:46:30", "赵誉博", "赵玉博", "M20260521", "u_new", "95"]],
    }
    attendance_doc = {
        "schema_version": 1,
        "columns": attendance_columns,
        "data_start_row": 1,
        "formula_reference_origin": "sheet_v2",
        "rows": [],
        "grid_rows": [attendance_columns],
    }

    next_doc, summary = note_sheets_api._sync_registration_rows_to_attendance_document(registration_doc, attendance_doc)

    assert summary["inserted_count"] == 1
    assert next_doc["columns"] == attendance_columns
    assert next_doc["rows"] == [["2026-05-21 09:46", "124", "赵誉博", "赵玉博", "M20260521", ""]]


def test_attendance_group_sort_keeps_center_and_audit_families_separate():
    columns = ['分组', '学号']
    rows = [['旁听2组', '旁听2-1'], ['中心2组', '中心2-1'],
            ['旁听1组', '旁听1-1'], ['中心1组', '中心1-10'], ['中心1组', '中心1-2']]
    ordered = sorted(enumerate(rows), key=lambda item:
                     note_sheets_api._attendance_group_sequence_sort_key(item[1], columns, item[0]))
    assert [row[1] for _, row in ordered] == ['中心1-2', '中心1-10', '中心2-1', '旁听1-1', '旁听2-1']


def test_note_sheet_registration_attendance_sync_orders_inserted_group_sequence_rows():
    registration_columns = ["分组", "序号", "提交时间", "姓名", "微信昵称", "商户订单号", "订单金额", "用户ID"]
    attendance_columns = ["分组", "学号", "姓名", "昵称", "商户订单号", "订单金额", "当前应返款"]
    registration_doc = {
        "schema_version": 1,
        "columns": registration_columns,
        "rows": [
            ["一组", "1_01", "2026/6/1 08:00:00", "甲", "甲", "M1", "499", "u1"],
            ["一组", "1_02", "2026/6/2 08:00:00", "乙", "乙", "M2", "499", "u2"],
            ["一组", "1_03", "2026/6/3 08:00:00", "丙", "丙", "M3", "499", "u3"],
        ],
    }
    attendance_doc = {
        "schema_version": 1,
        "columns": attendance_columns,
        "data_start_row": 1,
        "formula_reference_origin": "sheet_v2",
        "rows": [
            ["一组", "1_01", "甲", "甲", "M1", "499", "0"],
            ["一组", "1_03", "丙", "丙", "M3", "499", "0"],
        ],
        "row_ids": ["row_a", "row_c"],
        "grid_rows": [attendance_columns],
    }

    next_doc, summary = note_sheets_api._sync_registration_rows_to_attendance_document(registration_doc, attendance_doc)

    assert summary["inserted_count"] == 1
    assert [row[attendance_columns.index("学号")] for row in next_doc["rows"]] == ["1_01", "1_02", "1_03"]
    assert [row[attendance_columns.index("姓名")] for row in next_doc["rows"]] == ["甲", "乙", "丙"]
    assert next_doc["row_ids"][0] == "row_a"
    assert next_doc["row_ids"][1].startswith("row_")
    assert next_doc["row_ids"][2] == "row_c"


@pytest.mark.parametrize("grid_row_ids", [False, True])
def test_registration_sync_orders_existing_plain_ids_by_explicit_group(grid_row_ids):
    registration_columns = ["分组", "序号", "姓名", "微信昵称", "用户ID"]
    attendance_columns = ["分组", "学号", "姓名", "昵称", "用户ID", "视频应返款"]
    identities = [("2", "3", "乙", "u2"), ("1", "10", "丙", "u3"), ("1", "2", "甲", "u1")]
    registration_doc = {"columns": registration_columns, "rows": [[g, n, name, name, uid] for g, n, name, uid in identities]}
    attendance_doc = {
        "columns": attendance_columns,
        "rows": [[g, n, name, name, uid, amount] for (g, n, name, uid), amount in zip(identities, [20, 30, 10])],
        "row_ids": (["header"] if grid_row_ids else []) + ["r2", "r3", "r1"],
        "data_start_row": 1,
        "grid_rows": [attendance_columns],
    }
    next_doc, summary = note_sheets_api._sync_registration_rows_to_attendance_document(registration_doc, attendance_doc)
    assert summary.get("inserted_count", 0) == 0
    assert [(r[0], r[1], r[4], r[5]) for r in next_doc["rows"]] == [
        ("1", "2", "u1", 10), ("1", "10", "u3", 30), ("2", "3", "u2", 20),
    ]
    assert next_doc["row_ids"] == (["header"] if grid_row_ids else []) + ["r1", "r3", "r2"]
    again, _ = note_sheets_api._sync_registration_rows_to_attendance_document(registration_doc, next_doc)
    assert again["rows"] == next_doc["rows"]
    assert again["row_ids"] == next_doc["row_ids"]


def test_note_sheet_registration_attendance_sync_skips_refunded_rows():
    registration_columns = ["序号", "备注", "提交时间", "姓名", "微信昵称", "商户订单号", "用户ID"]
    attendance_columns = ["报名日期", "学号", "姓名", "昵称", "商户订单号", "用户ID"]
    registration_doc = {
        "schema_version": 1,
        "columns": registration_columns,
        "rows": [
            ["1_01", "", "2026/5/21 09:46:30", "正常学员", "正常", "M20260521", "u_active"],
            ["1_02", "已退费", "2026/5/22 09:46:30", "退费学员", "退费", "M20260522", "u_refunded"],
            ["1_03", "退课（7月19前退费）", "2026/5/23 09:46:30", "待退费学员", "待退", "M20260523", "u_pending_refund"],
            ["1_04", "复学+退课（无促学金）", "2026/5/24 09:46:30", "无促学金学员", "无促学金", "", "u_no_deposit"],
        ],
    }
    attendance_doc = {
        "schema_version": 1,
        "columns": attendance_columns,
        "data_start_row": 1,
        "formula_reference_origin": "sheet_v2",
        "rows": [],
        "grid_rows": [attendance_columns],
        "column_configs": {"学号": {"value_type": "number", "header_background_color": "#D9E1F2"}},
    }

    next_doc, summary = note_sheets_api._sync_registration_rows_to_attendance_document(registration_doc, attendance_doc)

    assert summary["inserted_count"] == 1
    assert summary["skipped_count"] == 3
    assert next_doc["rows"] == [["2026-05-21 09:46", "1_01", "正常学员", "正常", "M20260521", "u_active"]]
    assert next_doc["column_configs"]["学号"] == {"header_background_color": "#D9E1F2"}


def test_note_sheet_registration_attendance_sync_removes_existing_withdrawn_rows():
    registration_columns = ["分组", "序号", "备注", "提交时间", "姓名", "微信昵称", "商户订单号", "用户ID"]
    attendance_columns = ["分组", "学号", "姓名", "昵称", "当前应返款"]
    registration_doc = {
        "schema_version": 1,
        "columns": registration_columns,
        "rows": [
            ["1组", "1_01", "", "2026/5/21 09:46:30", "正常学员", "正常", "M1", "u_active"],
            ["1组", "1_02", "退课（7月19前退费）", "2026/5/22 09:46:30", "待退费学员", "待退", "M2", "u_withdrawn"],
        ],
    }
    attendance_doc = {
        "schema_version": 1,
        "columns": attendance_columns,
        "data_start_row": 1,
        "formula_reference_origin": "sheet_v2",
        "rows": [
            ["1组", "1_01", "正常学员", "正常", "0"],
            ["1组", "1_02", "待退费学员", "待退", "0"],
            ["9组", "9_99", "模板遗留学员", "遗留", "0"],
        ],
        "grid_rows": [attendance_columns],
        "cell_meta": {"1:0": {"style": {"background_color": "#DDEBF7"}}, "2:0": {"style": {"background_color": "#FCE4D6"}}},
    }

    next_doc, summary = note_sheets_api._sync_registration_rows_to_attendance_document(registration_doc, attendance_doc)

    assert next_doc["rows"] == [["1组", "1_01", "正常学员", "正常", "0"]]
    assert summary["repaired_count"] >= 2
    assert "2:0" not in next_doc["cell_meta"]


def test_note_sheet_registration_attendance_sync_keeps_early_signup_in_fixed_course():
    registration_columns = ["分组", "序号", "备注", "提交时间", "姓名", "微信昵称", "用户ID"]
    attendance_columns = ["分组", "学号", "姓名", "昵称", "考试资格"]
    registration_doc = {
        "schema_version": 1,
        "columns": registration_columns,
        "rows": [["1组", "1_01", "", "2026/1/1 09:00:00", "早报名学员", "早报名", "u_early"]],
    }
    attendance_doc = {
        "schema_version": 1,
        "columns": attendance_columns,
        "data_start_row": 1,
        "rows": [],
        "grid_rows": [attendance_columns],
    }

    next_doc, summary = note_sheets_api._sync_registration_rows_to_attendance_document(registration_doc, attendance_doc)

    assert summary["inserted_count"] == 1
    assert next_doc["rows"][0][:4] == ["1组", "1_01", "早报名学员", "早报名"]


def test_note_sheet_registration_attendance_sync_inserts_identified_row_without_user_id():
    registration_columns = ["序号", "备注", "提交时间", "姓名", "微信昵称", "商户订单号", "用户ID", "匹配得分"]
    attendance_columns = ["报名日期", "学号", "姓名", "昵称", "商户订单号", "用户ID", "匹配得分"]
    registration_doc = {
        "schema_version": 1,
        "columns": registration_columns,
        "rows": [["2_15", "", "2026/5/29 10:08:01", "伍苗", "wm", "M20260529", "", "-1"]],
    }
    attendance_doc = {
        "schema_version": 1,
        "columns": attendance_columns,
        "data_start_row": 1,
        "formula_reference_origin": "sheet_v2",
        "rows": [],
        "grid_rows": [attendance_columns],
    }

    next_doc, summary = note_sheets_api._sync_registration_rows_to_attendance_document(registration_doc, attendance_doc)

    assert summary["inserted_count"] == 1
    assert next_doc["rows"] == [["2026-05-29 10:08", "2_15", "伍苗", "wm", "M20260529", "", "-1"]]


def test_note_sheet_registration_attendance_sync_styles_identity_columns_by_group():
    registration_columns = ["分组", "序号", "备注", "提交时间", "姓名", "微信昵称", "商户订单号", "用户ID"]
    attendance_columns = ["分组", "学号", "姓名", "昵称", "商户订单号", "用户ID", "禅客", "完成视频数"]
    registration_doc = {
        "schema_version": 1,
        "columns": registration_columns,
        "rows": [
            ["1组", "1_01", "", "2026/5/21 09:46:30", "一组学员", "一", "M20260521", "u_1"],
            ["二组", "2_01", "", "2026/5/22 09:46:30", "二组学员", "二", "M20260522", "u_2"],
        ],
    }
    attendance_doc = {
        "schema_version": 1,
        "columns": attendance_columns,
        "data_start_row": 3,
        "formula_reference_origin": "sheet_v2",
        "rows": [],
        "grid_rows": [
            ["用户信息", "", "", "", "", "", "", "统计"],
            attendance_columns,
            ["说明", "", "", "", "", "", "", ""],
        ],
        "cell_meta": {"0:0": {"style": {"background_color": "#B4C6E7"}}},
    }

    next_doc, summary = note_sheets_api._sync_registration_rows_to_attendance_document(registration_doc, attendance_doc)

    assert summary["inserted_count"] == 2
    assert next_doc["cell_meta"]["3:0"]["style"]["background_color"] == "#DDEBF7"
    assert next_doc["cell_meta"]["3:6"]["style"]["background_color"] == "#DDEBF7"
    assert next_doc["cell_meta"]["4:0"]["style"]["background_color"] == "#FCE4D6"
    assert next_doc["cell_meta"]["4:6"]["style"]["background_color"] == "#FCE4D6"
    assert "3:7" not in next_doc["cell_meta"]


def test_note_sheet_registration_attendance_sync_styles_basic_identity_columns_by_group():
    registration_columns = ["分组", "序号", "备注", "姓名", "微信昵称", "用户ID"]
    attendance_columns = ["分组", "学号", "姓名", "昵称", "考试资格", "视频应返款"]
    registration_doc = {
        "schema_version": 1,
        "columns": registration_columns,
        "rows": [
            ["1组", "1_01", "", "甲", "甲昵称", "u1"],
            ["2组", "2_01", "", "乙", "乙昵称", "u2"],
        ],
    }
    attendance_doc = {
        "schema_version": 1,
        "columns": attendance_columns,
        "data_start_row": 3,
        "rows": [],
        "grid_rows": [
            ["用户信息", "", "", "", "退款总计", ""],
            attendance_columns,
            ["说明", "", "", "", "", ""],
        ],
    }

    next_doc, summary = note_sheets_api._sync_registration_rows_to_attendance_document(registration_doc, attendance_doc)

    assert summary["inserted_count"] == 2
    for column_index in range(4):
        assert next_doc["cell_meta"][f"3:{column_index}"]["style"]["background_color"] == "#DDEBF7"
        assert next_doc["cell_meta"][f"4:{column_index}"]["style"]["background_color"] == "#FCE4D6"
    assert "3:4" not in next_doc["cell_meta"]


def test_note_sheet_registration_attendance_sync_derives_order_amount_without_attendance_order_column():
    registration_columns = ["序号", "提交时间", "姓名", "微信昵称", "商户订单号", "订单金额", "用户ID"]
    attendance_columns = ["报名日期", "学号", "姓名", "昵称", "订单金额", "当前应返款"]
    registration_doc = {
        "schema_version": 1,
        "columns": registration_columns,
        "rows": [
            ["124", "2026/5/21 09:46:30", "赵誉博", "赵玉博", "", "620", "u_no_order"],
            ["125", "2026/5/22 09:46:30", "李同学", "同学", "M20260522", "620", "u_with_order"],
        ],
    }
    attendance_doc = {
        "schema_version": 1,
        "columns": attendance_columns,
        "data_start_row": 1,
        "formula_reference_origin": "sheet_v2",
        "rows": [
            ["2026-05-21 09:46", "124", "赵誉博", "赵玉博", "620", "0"],
            ["2026-05-22 09:46", "125", "李同学", "同学", "0", "0"],
        ],
        "grid_rows": [attendance_columns],
    }

    next_doc, summary = note_sheets_api._sync_registration_rows_to_attendance_document(registration_doc, attendance_doc)

    assert summary["repaired_count"] == 2
    assert next_doc["rows"][0][attendance_columns.index("订单金额")] == "0"
    assert next_doc["rows"][1][attendance_columns.index("订单金额")] == "620"


def test_note_sheet_attendance_export_inserts_registration_phone_after_nickname(client, session):
    user = _create_user(session, username="attendance-export-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "修道班7期5阶"})
        workbook_id = workbook_response.json()["id"]
        registration_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": ["序号", "姓名", "微信昵称", "手机号"],
                    "rows": [
                        ["1", "张三", "三三", "13800138000"],
                        ["2", "李四", "四四", "13900139000"],
                    ],
                },
            },
        )
        assert registration_response.status_code == 200
        attendance_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "考勤表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": ["学号", "姓名", "昵称", "当前应返款"],
                    "rows": [
                        ["1", "张三", "三三", "0"],
                        ["2", "李四", "四四", "50"],
                    ],
                },
            },
        )
        assert attendance_response.status_code == 200
        attendance_id = attendance_response.json()["id"]

        response = client.get(
            f"/api/note-sheets/sheets/{attendance_id}/attendance-export",
            params={"workbook_id": workbook_id},
        )

        assert response.status_code == 200
        workbook = load_workbook(io.BytesIO(response.content), data_only=True)
        worksheet = workbook.active
        assert [worksheet.cell(1, column).value for column in range(1, 6)] == [
            "学号",
            "姓名",
            "昵称",
            "手机号",
            "当前应返款",
        ]
        assert [worksheet.cell(2, column).value for column in range(1, 6)] == ["1", "张三", "三三", "13800138000", "0"]
        assert [worksheet.cell(3, column).value for column in range(1, 6)] == ["2", "李四", "四四", "13900139000", "50"]
    finally:
        _clear_user_override()


def _attendance_export_document_json() -> dict:
    columns = ["分组", "学号", "姓名", "昵称", "考试资格", "视频应返款", "已返款", "共修打卡-持诵门"]
    return {
        "schema_version": 1,
        "columns": columns,
        "field_row_index": 1,
        "data_start_row": 3,
        "header_groups": [[
            {"label": "用户信息", "colspan": 1},
            {"label": "", "colspan": 1},
            {"label": "", "colspan": 1},
            {"label": "", "colspan": 1},
            {"label": "课程结果", "colspan": 1},
            {"label": "", "colspan": 1},
            {"label": "", "colspan": 1},
            {"label": "打卡数据", "colspan": 1},
        ]],
        "merged_cells": [
            {"row": 0, "col": 0, "rowspan": 1, "colspan": 4},
            {"row": 0, "col": 5, "rowspan": 1, "colspan": 2},
        ],
        "column_configs": {
            "视频应返款": {"hidden": True, "value_type": "number"},
            "已返款": {"hidden": True, "value_type": "number"},
        },
        "column_widths": [88, 88, 88, 124, 88, 99, 99, 99],
        "cell_meta": {
            "0:0": {"style": {"background_color": "#5B8FC9", "text_color": "#000000"}},
            "0:3": {"style": {"background_color": "#5B8FC9", "text_color": "#000000"}},
            "1:3": {"style": {"background_color": "#D9EAF7", "text_color": "#000000"}},
        },
        "grid_rows": [
            ["用户信息", "", "", "", "课程结果", "", "", "打卡数据"],
            columns,
            ["", "", "", "", "完成全部课程", "", "", "累计打卡次数"],
            ["1组", "1_01", "张三", "三三", "是", 700, 0, 12],
            ["1组", "1_02", "李四", "四四", "否", 700, 0, 8],
        ],
        "rows": [
            ["1组", "1_01", "张三", "三三", "是", 700, 0, 12],
            ["1组", "1_02", "李四", "四四", "否", 700, 0, 8],
        ],
    }


def test_note_sheet_export_matches_online_row_heights(client, session):
    """行高与换行都按线上布局：字段名 nowrap、数据列默认单行、只有 wrap 列撑高。"""
    owner = _create_user(session, username="sheet-export-row-height-owner")
    sheet = SheetDocument(
        numeric_id=9370,
        scope="notes",
        owner_type="user",
        owner_key=str(owner.id),
        sheet_key="progress",
        title="课程进度",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "columns": ["课程", "人数", "说明"],
            "field_row_index": 0,
            "data_start_row": 2,
            "column_configs": {"说明": {"display_mode": "wrap"}},
            "grid_rows": [
                ["课程", "人数", "说明"],
                ["累计开课情况", "", ""],
                ["念住闯关四十八期", 20, "短"],
                ["念住", 18, "这是一段足够长的说明文字用来触发折行"],
            ],
            "rows": [
                ["念住闯关四十八期", 20, "短"],
                ["念住", 18, "这是一段足够长的说明文字用来触发折行"],
            ],
        },
    )
    session.add(sheet)
    session.add(ResourceAccessGrant(
        resource_type="sheet",
        resource_id=str(sheet.numeric_id),
        subject_key="anonymous",
        subject_type="anonymous",
        role="viewer",
    ))
    session.commit()

    response = client.get(f"/api/note-sheets/sheets/{sheet.numeric_id}/export")

    assert response.status_code == 200
    worksheet = load_workbook(io.BytesIO(response.content), data_only=True).active
    assert worksheet.row_dimensions[1].height == 27.0  # 字段行 36px
    assert worksheet.row_dimensions[2].height == 69.0  # 备注行 92px
    assert worksheet.row_dimensions[3].height == 21.75  # 数据行 29px
    assert worksheet.row_dimensions[4].height > 21.75  # wrap 列折行后抬升
    assert worksheet.row_dimensions[4].height > worksheet.row_dimensions[3].height
    # 线上字段名是 nowrap + 省略号，单行列也不换行，只有 wrap 列换行。
    assert not worksheet["A1"].alignment.wrap_text
    assert worksheet["A2"].alignment.wrap_text is True
    assert not worksheet["A3"].alignment.wrap_text
    assert worksheet["C3"].alignment.wrap_text is True


def test_note_sheet_export_matches_online_header_formatting(client, session):
    """通用导出同样要补齐线上表头字体/加粗/居中，否则 Excel 会退回默认宋体左下角。"""
    owner = _create_user(session, username="sheet-export-header-format-owner")
    sheet = SheetDocument(
        numeric_id=9360,
        scope="notes",
        owner_type="user",
        owner_key=str(owner.id),
        sheet_key="progress",
        title="进度表",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "columns": ["课程", "人数"],
            "field_row_index": 0,
            "data_start_row": 1,
            "grid_rows": [["课程", "人数"], ["念住", 20]],
            "rows": [["念住", 20]],
            "cell_meta": {"0:0": {"style": {"background_color": "#D9E1F2", "text_color": "#000000"}}},
        },
    )
    session.add(sheet)
    session.add(ResourceAccessGrant(
        resource_type="sheet",
        resource_id=str(sheet.numeric_id),
        subject_key="anonymous",
        subject_type="anonymous",
        role="viewer",
    ))
    session.commit()

    response = client.get(f"/api/note-sheets/sheets/{sheet.numeric_id}/export")

    assert response.status_code == 200
    worksheet = load_workbook(io.BytesIO(response.content), data_only=True).active
    assert [worksheet.cell(1, column).value for column in (1, 2)] == ["课程", "人数"]
    for column in (1, 2):
        header = worksheet.cell(1, column)
        assert header.font.name == "Microsoft YaHei"
        assert header.font.size == 10.5
        assert header.font.bold is True
        assert (header.alignment.horizontal, header.alignment.vertical) == ("center", "center")
    assert worksheet["A2"].font.bold is False
    assert worksheet["A2"].alignment.vertical == "top"


def test_attendance_sheet_export_drops_hidden_finance_and_adds_registration_phone(client, session):
    """考勤表另存为.xlsx 继承通用导出：去掉隐藏的促学金字段，并在用户信息右侧补手机号。"""
    user = _create_user(session, username="attendance-sheet-export-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        workbook_id = client.post(
            "/api/note-sheets/workbooks",
            json={"title": "修道班7期5阶"},
        ).json()["id"]
        registration_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": ["序号", "姓名", "微信昵称", "手机号"],
                    "rows": [
                        ["1_01", "张三", "三三", "13800138000"],
                        ["1_02", "李四", "四四", "13900139000"],
                    ],
                },
            },
        )
        assert registration_response.status_code == 200
        attendance_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "考勤表",
                "workbook_id": workbook_id,
                "document_json": _attendance_export_document_json(),
            },
        )
        assert attendance_response.status_code == 200
        attendance_id = attendance_response.json()["id"]

        response = client.get(f"/api/note-sheets/sheets/{attendance_id}/export")

        assert response.status_code == 200
        worksheet = load_workbook(io.BytesIO(response.content), data_only=True).active
        assert [worksheet.cell(2, column).value for column in range(1, 8)] == [
            "分组",
            "学号",
            "姓名",
            "昵称",
            "手机号",
            "考试资格",
            "共修打卡-持诵门",
        ]
        assert [worksheet.cell(4, column).value for column in range(1, 8)] == [
            "1组",
            "1_01",
            "张三",
            "三三",
            "13800138000",
            "是",
            12,
        ]
        assert [worksheet.cell(5, column).value for column in range(1, 8)] == [
            "1组",
            "1_02",
            "李四",
            "四四",
            "13900139000",
            "否",
            8,
        ]
        assert worksheet.max_column == 7
        assert worksheet.cell(2, 5).number_format == "@"
        assert ["A1:E1"] == [str(item) for item in worksheet.merged_cells.ranges]
        assert worksheet["A1"].value == "用户信息"
        assert worksheet["E2"].value == "手机号"

        # 线上表头样式来自前端 CSS，导出必须补上字体、加粗和居中。
        group_header = worksheet["A1"]
        assert group_header.font.name == "Microsoft YaHei"
        assert group_header.font.size == 10.5
        assert group_header.font.bold is True
        assert (group_header.alignment.horizontal, group_header.alignment.vertical) == ("center", "center")
        phone_header = worksheet["E2"]
        assert phone_header.font.bold is True
        assert (phone_header.alignment.horizontal, phone_header.alignment.vertical) == ("center", "center")
        note_cell = worksheet["E3"]
        assert note_cell.font.size == 9
        assert note_cell.font.color.rgb.endswith("5F6368")
        assert (note_cell.alignment.horizontal, note_cell.alignment.vertical) == ("center", "center")
        # 线上字段名与数据列默认单行，导出不能擅自打开自动换行。
        assert not worksheet["B2"].alignment.wrap_text
        assert not worksheet["C4"].alignment.wrap_text
        assert note_cell.alignment.wrap_text is True
        data_cell = worksheet["A4"]
        assert data_cell.font.bold is False
        assert (data_cell.alignment.horizontal, data_cell.alignment.vertical) == (None, "top")
        # 考试资格=是 的高亮在线上由前端条件着色，导出同样要补上。
        assert worksheet["F4"].value == "是"
        assert worksheet["F4"].fill.fgColor.rgb.endswith("80FF80")
        assert worksheet["F5"].value == "否"
        assert not worksheet["F5"].fill.fgColor.rgb.endswith("80FF80")
    finally:
        _clear_user_override()


def test_attendance_sheet_export_without_registration_skips_only_hidden_finance(client, session):
    """没有报名表时不补手机号，隐藏的促学金字段仍然不导出。"""
    user = _create_user(session, username="attendance-sheet-export-no-registration")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        workbook_id = client.post(
            "/api/note-sheets/workbooks",
            json={"title": "觉观7期1阶"},
        ).json()["id"]
        attendance_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "考勤表",
                "workbook_id": workbook_id,
                "document_json": _attendance_export_document_json(),
            },
        )
        assert attendance_response.status_code == 200
        attendance_id = attendance_response.json()["id"]

        response = client.get(f"/api/note-sheets/sheets/{attendance_id}/export")

        assert response.status_code == 200
        worksheet = load_workbook(io.BytesIO(response.content), data_only=True).active
        assert [worksheet.cell(2, column).value for column in range(1, 7)] == [
            "分组",
            "学号",
            "姓名",
            "昵称",
            "考试资格",
            "共修打卡-持诵门",
        ]
        assert worksheet.max_column == 6
    finally:
        _clear_user_override()


def test_note_sheet_registration_user_match_can_disable_browser_fallback(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-user-match-db-only-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    target_columns = ["姓名", "微信昵称", "手机号", "错误手机号", "用户ID", "匹配得分"]

    class FakeKqdb:
        def 查找用户(self, names, phones, **kwargs):
            return "", -1

    def fake_remote_lookup(*args, **kwargs):
        raise AssertionError("显式关闭远程回查后不应调用小鹅通")

    monkeypatch.setattr(registration_matching, "_load_attendance_user_lookup_provider", lambda: FakeKqdb().查找用户)
    monkeypatch.setattr(registration_matching, "_lookup_registration_users_with_attendance_browser", fake_remote_lookup)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "20260509梵呗初阶"})
        workbook_id = workbook_response.json()["id"]
        sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": target_columns,
                    "rows": [["阿丹", "阿丹", "15326693765", "", "", ""]],
                    "grid_rows": [
                        target_columns,
                        ["", "", "", "", "更新用户匹配", ""],
                        ["阿丹", "阿丹", "15326693765", "", "", ""],
                    ],
                    "data_start_row": 2,
                    "field_row_index": 0,
                },
            },
        )
        sheet_id = sheet_response.json()["id"]

        response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/registration/update-user-match",
            params={"workbook_id": workbook_id, "use_browser_fallback": "false"},
        )

        assert response.status_code == 200
        payload = response.json()
        updated_row = payload["sheet"]["document_json"]["rows"][0]
        assert updated_row[target_columns.index("用户ID")] == ""
        assert updated_row[target_columns.index("匹配得分")] == "-1"
    finally:
        _clear_user_override()


def test_note_sheet_resource_access_acl_flow(client, session):
    owner = _create_user(session, username="note-sheet-acl-owner")
    editor = _create_user(session, username="note-sheet-acl-editor")
    superuser = _create_user(session, username="note-sheet-acl-superuser", is_superuser=True)

    workbook = WorkbookDocument(
        numeric_id=2,
        title="共享工作簿",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
    )
    sheet = SheetDocument(
        numeric_id=4,
        scope="notes",
        owner_type="user",
        owner_key=str(owner.id),
        sheet_key="4",
        title="共享工作表",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "schema_version": 1,
            "columns": ["姓名", "金额"],
            "rows": [["时秋菊", "620"]],
        },
    )
    session.add(workbook)
    session.add(sheet)
    session.commit()
    session.refresh(workbook)
    session.refresh(sheet)
    session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
    session.commit()

    _override_user(owner)
    try:
        owner_response = client.get("/api/note-sheets/workbooks/2")
        assert owner_response.status_code == 200
        assert owner_response.json()["access"]["role"] == "manager"

        share_response = client.put(
            "/api/note-sheets/workbooks/2/access",
            json={"grants": [{"subject_type": "anonymous", "role": "viewer"}]},
        )
        assert share_response.status_code == 200
    finally:
        _clear_user_override()

    anonymous_workbook_response = client.get("/api/note-sheets/workbooks/2")
    assert anonymous_workbook_response.status_code == 200
    anonymous_workbook = anonymous_workbook_response.json()
    assert anonymous_workbook["access"]["role"] == "viewer"
    assert [item["id"] for item in anonymous_workbook["sheets"]] == [4]

    anonymous_sheet_response = client.get("/api/note-sheets/sheets/4", params={"workbook_id": 2})
    assert anonymous_sheet_response.status_code == 200
    assert anonymous_sheet_response.json()["access"]["role"] == "viewer"

    anonymous_update_response = client.put(
        "/api/note-sheets/sheets/4",
        json={
            "document_json": {
                "schema_version": 1,
                "columns": ["姓名", "金额"],
                "rows": [["匿名改写", "1"]],
            },
        },
    )
    assert anonymous_update_response.status_code == 403

    session.add(ResourceAccessGrant(
        resource_type="workbook",
        resource_id=str(workbook.numeric_id),
        subject_key=f"user:{editor.id}",
        subject_type="user",
        subject_user_id=editor.id,
        role="editor",
    ))
    session.commit()

    _override_user(editor)
    try:
        inherited_editor_sheet_response = client.get("/api/note-sheets/sheets/4", params={"workbook_id": 2})
        assert inherited_editor_sheet_response.status_code == 200
        inherited_editor_access = inherited_editor_sheet_response.json()["access"]
        assert inherited_editor_access["role"] == "editor"
        assert inherited_editor_access["capabilities"]["can_edit_data"] is True
        assert inherited_editor_access["capabilities"]["can_run_sheet_actions"] is True
    finally:
        _clear_user_override()

    assert client.get("/api/note-sheets/workbooks").status_code == 401

    _override_user(owner)
    try:
        sheet_deny_response = client.put(
            "/api/note-sheets/sheets/4/access",
            json={"grants": [{"subject_type": "anonymous", "role": "deny"}]},
        )
        assert sheet_deny_response.status_code == 200
    finally:
        _clear_user_override()

    denied_sheet_response = client.get("/api/note-sheets/sheets/4", params={"workbook_id": 2})
    assert denied_sheet_response.status_code == 403
    denied_workbook_response = client.get("/api/note-sheets/workbooks/2")
    assert denied_workbook_response.status_code == 200
    assert denied_workbook_response.json()["sheets"] == []

    _override_user(owner)
    try:
        editor_share_response = client.put(
            "/api/note-sheets/sheets/4/access",
            json={
                "grants": [
                    {"subject_type": "anonymous", "role": "deny"},
                    {"subject_type": "user", "username": editor.username, "role": "editor"},
                ],
            },
        )
        assert editor_share_response.status_code == 200
    finally:
        _clear_user_override()

    _override_user(editor)
    try:
        editor_update_response = client.put(
            "/api/note-sheets/sheets/4",
            json={
                "document_json": {
                    "schema_version": 1,
                    "columns": ["姓名", "金额"],
                    "rows": [["编辑者改写", "999"]],
                },
            },
        )
        assert editor_update_response.status_code == 200
        assert editor_update_response.json()["access"]["role"] == "editor"
    finally:
        _clear_user_override()

    _override_user(superuser)
    try:
        superuser_workbook_response = client.get("/api/note-sheets/workbooks/2")
        assert superuser_workbook_response.status_code == 200
        assert superuser_workbook_response.json()["access"]["role"] == "manager"

        superuser_response = client.get("/api/note-sheets/sheets/4")
        assert superuser_response.status_code == 200
        assert superuser_response.json()["access"]["role"] == "manager"
    finally:
        _clear_user_override()


def test_note_sheet_resource_creator_is_implicit_manager_when_owner_missing(client, session):
    creator = _create_user(session, username="note-sheet-creator-principal")

    workbook = WorkbookDocument(
        numeric_id=2,
        title="迁移工作簿",
        owner_user_id=None,
        created_by_user_id=creator.id,
        updated_by_user_id=creator.id,
    )
    sheet = SheetDocument(
        numeric_id=4,
        scope="notes",
        owner_type="user",
        owner_key=str(creator.id),
        sheet_key="4",
        title="迁移工作表",
        owner_user_id=None,
        created_by_user_id=creator.id,
        updated_by_user_id=creator.id,
        document_json={
            "schema_version": 1,
            "columns": ["姓名"],
            "rows": [["时秋菊"]],
        },
    )
    session.add(workbook)
    session.add(sheet)
    session.commit()
    session.refresh(workbook)
    session.refresh(sheet)
    session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
    session.commit()

    _override_user(creator)
    try:
        workbook_response = client.get("/api/note-sheets/workbooks/2")
        assert workbook_response.status_code == 200
        assert workbook_response.json()["access"]["role"] == "manager"

        sheet_response = client.get("/api/note-sheets/sheets/4")
        assert sheet_response.status_code == 200
        assert sheet_response.json()["access"]["role"] == "manager"
    finally:
        _clear_user_override()


def test_sheet_detail_only_lists_accessible_parent_workbooks(client, session):
    owner = _create_user(session, username="note-sheet-parent-owner")
    workbook = WorkbookDocument(
        numeric_id=2,
        title="私有工作簿",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
    )
    sheet = SheetDocument(
        numeric_id=4,
        scope="notes",
        owner_type="user",
        owner_key=str(owner.id),
        sheet_key="4",
        title="独立共享工作表",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "schema_version": 1,
            "columns": ["姓名"],
            "rows": [["时秋菊"]],
        },
    )
    session.add(workbook)
    session.add(sheet)
    session.commit()
    session.refresh(workbook)
    session.refresh(sheet)
    session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
    session.add(ResourceAccessGrant(
        resource_type="sheet",
        resource_id=str(sheet.numeric_id),
        subject_key="anonymous",
        subject_type="anonymous",
        role="viewer",
    ))
    session.commit()

    sheet_response = client.get("/api/note-sheets/sheets/4")
    assert sheet_response.status_code == 200
    sheet_payload = sheet_response.json()
    assert sheet_payload["parent_workbook_id"] == 2
    assert sheet_payload["workbook_items"] == []
    assert client.get("/api/note-sheets/workbooks/2").status_code == 403

    session.add(ResourceAccessGrant(
        resource_type="workbook",
        resource_id=str(workbook.numeric_id),
        subject_key="anonymous",
        subject_type="anonymous",
        role="viewer",
    ))
    session.commit()

    shared_parent_response = client.get("/api/note-sheets/sheets/4")
    assert shared_parent_response.status_code == 200
    shared_parent_payload = shared_parent_response.json()
    assert shared_parent_payload["parent_workbook_id"] == 2
    assert shared_parent_payload["workbook_items"] == [{"id": 2, "title": "私有工作簿"}]


def test_generated_attendance_sheet_keeps_unreadable_parent_course_workbook(session):
    owner = _create_user(session, username="attendance-course-workbook-owner")
    workbook = WorkbookDocument(
        numeric_id=47,
        title="修道班12期2阶",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
    )
    sheet = SheetDocument(
        numeric_id=61957,
        scope="notes",
        owner_type="course_workbook",
        owner_key="20260712-xiudaoban-12-stage2",
        sheet_key="attendance",
        title="考勤表",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={"schema_version": 1, "columns": ["姓名"], "rows": [["杨艳"]]},
    )
    session.add(workbook)
    session.add(sheet)
    session.commit()
    session.refresh(workbook)
    session.refresh(sheet)
    session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
    session.commit()

    workbook_items, parent_workbook_id = note_sheets_api._get_sheet_workbook_context(session, sheet, None)

    assert note_sheets_api.is_generated_attendance_sheet(sheet) is True
    assert parent_workbook_id == 47
    assert [item.model_dump() for item in workbook_items] == [{"id": 47, "title": "修道班12期2阶"}]


def test_attendance_questionnaire_sheet_allows_anonymous_status_column_edit(client, session, monkeypatch):
    owner = _create_user(session, username="note-sheet-public-status-owner")
    sheet = SheetDocument(
        numeric_id=5,
        scope="notes",
        owner_type="attendance_questionnaire",
        owner_key="wjx-data",
        sheet_key="data",
        title="问卷数据",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "schema_version": 1,
            "columns": [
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
            ],
            "rows": [
                ["651", "2026/4/20", "微信", "课程A", "", "5组6号", "陈香米", "第一堂视频课", "-", "确认中"],
                ["650", "2026/4/19", "微信", "课程B", "", "4--49", "曾玉清", "请问作业", "其实也没什么", "已处理"],
            ],
            "view_settings": {
                "pagination": {
                    "enabled": True,
                    "page_size": 100,
                },
            },
            "column_configs": {
                "姓名": {"display_mode": "single_line"},
            },
            "entity_rows": [
                {"id": "field_1", "kind": "field"},
            ],
        },
    )
    session.add(sheet)
    entry = AttendanceWjxDataEntry(
        activity_id="264266843",
        seq=651,
        submitted_at_text="2026/4/20",
        source="微信",
        course_name="课程A",
        student_id_text="5组6号",
        student_name="陈香米",
        correction_request="第一堂视频课",
        extra_note="-",
        process_status="",
        process_note="",
        synced_at=1713426373.0,
        created_at=1713426373.0,
        updated_at=1713426373.0,
    )
    session.add(entry)
    session.commit()
    session.refresh(sheet)
    session.add(ResourceAccessGrant(
        resource_type="sheet",
        resource_id=str(sheet.numeric_id),
        subject_key="anonymous",
        subject_type="anonymous",
        role="viewer",
    ))
    session.commit()
    broadcasts: list[tuple[str, dict]] = []

    async def fake_broadcast(room: str, message: dict) -> None:
        broadcasts.append((room, message))

    monkeypatch.setattr(note_sheets_api.ws_manager, "broadcast", fake_broadcast)

    detail_response = client.get("/api/note-sheets/sheets/5")
    assert detail_response.status_code == 200
    detail = detail_response.json()
    assert detail["access"]["role"] == "viewer"
    assert detail["access"]["capabilities"]["can_edit_data"] is False
    assert detail["access"]["capabilities"]["editable_data_columns"] == [9]
    session.refresh(entry)
    assert entry.process_status == ""
    assert entry.process_note == ""

    rows = detail["document_json"]["rows"]
    rows[0][9] = "用户d问题，已修正"
    page_patch = {key: value for key, value in detail["pagination"].items() if value is not None}
    update_response = client.put(
        "/api/note-sheets/sheets/5",
        json={
            "title": "不应被部分编辑保存改名",
            "document_json": {
                **detail["document_json"],
                "column_configs": {
                    "序号": {"display_mode": "single_line"},
                },
                "rows": rows,
            },
            "page_patch": page_patch,
        },
    )
    assert update_response.status_code == 200, update_response.json()
    session.refresh(sheet)
    session.refresh(entry)
    assert sheet.title == "问卷数据"
    assert sheet.document_json["rows"][0][9] == "用户d问题，已修正"
    assert sheet.document_json["rows"][0][7] == "第一堂视频课"
    assert entry.process_status == "用户d问题，已修正"
    assert entry.process_note == "用户d问题，已修正"
    assert broadcasts[-1][0] == "resource:sheet:5"
    assert broadcasts[-1][1]["type"] == "resource-updated"
    assert broadcasts[-1][1]["resource_type"] == "sheet"
    assert broadcasts[-1][1]["resource_id"] == "5"
    assert broadcasts[-1][1]["version"] == sheet.version

    broadcasts_before_cell_patch = len(broadcasts)
    cell_patch_base_version = sheet.version
    cell_patch_response = client.patch(
        "/api/note-sheets/sheets/5/cells",
        json={
            "base_version": cell_patch_base_version,
            "operations": [
                {"row_index": 0, "column_index": 9, "value": "单元格patch已处理"},
            ],
        },
    )
    assert cell_patch_response.status_code == 200, cell_patch_response.json()
    cell_patch_payload = cell_patch_response.json()
    assert cell_patch_payload["updated_cell_count"] == 1
    session.refresh(sheet)
    session.refresh(entry)
    assert sheet.document_json["rows"][0][9] == "单元格patch已处理"
    assert entry.process_status == "单元格patch已处理"
    assert entry.process_note == "单元格patch已处理"
    assert len(broadcasts) == broadcasts_before_cell_patch + 1
    assert broadcasts[-1][0] == "resource:sheet:5"
    assert broadcasts[-1][1]["version"] == sheet.version

    stale_cell_patch_response = client.patch(
        "/api/note-sheets/sheets/5/cells",
        json={
            "base_version": cell_patch_base_version,
            "operations": [
                {"row_index": 0, "column_index": 9, "value": "过期单元格patch"},
            ],
        },
    )
    assert stale_cell_patch_response.status_code == 409
    session.refresh(sheet)
    session.refresh(entry)
    assert sheet.document_json["rows"][0][9] == "单元格patch已处理"
    assert entry.process_status == "单元格patch已处理"
    assert len(broadcasts) == broadcasts_before_cell_patch + 1

    op_patch_response = client.post(
        "/api/note-sheets/sheets/5/patch",
        json={
            "base_version": sheet.version,
            "ops": [
                {"op": "set-cell-value", "row_index": 0, "column_index": 9, "value": ""},
            ],
        },
    )
    assert op_patch_response.status_code == 200, op_patch_response.json()
    op_patch_payload = op_patch_response.json()
    assert op_patch_payload["updated_cell_count"] == 1
    session.refresh(sheet)
    session.refresh(entry)
    assert sheet.document_json["rows"][0][9] == ""
    assert entry.process_status == ""
    assert entry.process_note == ""

    forbidden_cell_patch_response = client.patch(
        "/api/note-sheets/sheets/5/cells",
        json={
            "operations": [
                {"row_index": 0, "column_index": 7, "value": "越权patch"},
            ],
        },
    )
    assert forbidden_cell_patch_response.status_code == 403

    forbidden_op_patch_response = client.post(
        "/api/note-sheets/sheets/5/patch",
        json={
            "base_version": sheet.version,
            "ops": [
                {"op": "set-column-width", "column_index": 9, "width": 180},
            ],
        },
    )
    assert forbidden_op_patch_response.status_code == 403

    forbidden_config_response = client.put(
        "/api/note-sheets/sheets/5",
        json={
            "document_json": {
                **detail["document_json"],
                "column_widths": [120] * len(detail["document_json"]["columns"]),
            },
            "page_patch": page_patch,
        },
    )
    assert forbidden_config_response.status_code == 403

    forbidden_identity_response = client.put(
        "/api/note-sheets/sheets/5",
        json={
            "document_json": {
                **detail["document_json"],
                "row_ids": ["tampered-row-1", "tampered-row-2"],
                "column_ids": [f"tampered-col-{index}" for index, _ in enumerate(detail["document_json"]["columns"])],
            },
            "page_patch": page_patch,
        },
    )
    assert forbidden_identity_response.status_code == 403

    rows[0][7] = "越权修改"
    forbidden_response = client.put(
        "/api/note-sheets/sheets/5",
        json={
            "document_json": {
                **detail["document_json"],
                "rows": rows,
            },
            "page_patch": page_patch,
        },
    )
    assert forbidden_response.status_code == 403


def test_note_sheet_operation_patch_applies_atomically_and_checks_version(client, session, monkeypatch):
    owner = _create_user(session, username="note-sheet-op-patch-owner")
    sheet = SheetDocument(
        numeric_id=61,
        scope="notes",
        owner_type="note_sheet",
        owner_key="op-patch",
        sheet_key="main",
        title="操作 Patch",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "schema_version": 1,
            "columns": ["姓名", "状态", "备注"],
            "rows": [["张三", "待处理", ""]],
            "grid_rows": [["姓名", "状态", "备注"], ["张三", "待处理", ""]],
            "data_start_row": 1,
            "field_row_index": 0,
            "column_widths": [100, 100, 100],
            "column_configs": {},
            "merged_cells": [],
        },
    )
    session.add(sheet)
    session.commit()
    _override_user(owner)
    broadcasts: list[tuple[str, dict]] = []

    async def fake_broadcast(room: str, message: dict) -> None:
        broadcasts.append((room, message))

    monkeypatch.setattr(note_sheets_api.ws_manager, "broadcast", fake_broadcast)

    try:
        response = client.post(
            "/api/note-sheets/sheets/61/patch",
            json={
                "base_version": sheet.version,
                "ops": [
                    {"op": "set-cell-value", "row_index": 0, "column_index": 1, "value": ""},
                    {"op": "set-cell-meta", "row_index": 0, "column_index": 1, "meta": {"cell_type": "rich_text"}},
                    {"op": "set-column-width", "column_index": 1, "width": 168},
                    {"op": "set-column-hidden", "column_index": 2, "hidden": True},
                    {"op": "set-column-config", "column_index": 1, "config": {"display_mode": "single_line"}},
                    {"op": "merge-cells", "row": 0, "col": 0, "rowspan": 1, "colspan": 2},
                ],
            },
        )
        assert response.status_code == 200, response.json()
        payload = response.json()
        assert payload["applied_op_count"] == 6
        assert payload["updated_cell_count"] == 1
        session.refresh(sheet)
        assert sheet.version == 2
        document = sheet.document_json
        assert document["rows"][0][1] == ""
        assert document["cell_meta"]["1:1"] == {"cell_type": "rich_text"}
        assert document["column_widths"][1] == 168
        assert document["column_configs"]["备注"]["hidden"] is True
        assert document["column_configs"]["状态"]["display_mode"] == "single_line"
        assert document["merged_cells"] == [{"row": 0, "col": 0, "rowspan": 1, "colspan": 2}]
        assert broadcasts[-1][0] == "resource:sheet:61"
        assert broadcasts[-1][1]["type"] == "resource-updated"
        assert broadcasts[-1][1]["resource_type"] == "sheet"
        assert broadcasts[-1][1]["resource_id"] == "61"
        assert broadcasts[-1][1]["version"] == 2
        snapshots = session.exec(
            select(SheetPageSnapshot).where(SheetPageSnapshot.sheet_id == str(sheet.id))
        ).all()
        assert snapshots == []

        stale_response = client.post(
            "/api/note-sheets/sheets/61/patch",
            json={
                "base_version": 1,
                "ops": [
                    {"op": "set-cell-value", "row_index": 0, "column_index": 1, "value": "旧版本覆盖"},
                ],
            },
        )
        assert stale_response.status_code == 409
        session.refresh(sheet)
        assert sheet.document_json["rows"][0][1] == ""

        atomic_response = client.post(
            "/api/note-sheets/sheets/61/patch",
            json={
                "base_version": sheet.version,
                "ops": [
                    {"op": "set-cell-value", "row_index": 0, "column_index": 1, "value": "不应落库"},
                    {"op": "set-column-width", "column_index": 99, "width": 120},
                ],
            },
        )
        assert atomic_response.status_code == 400
        session.refresh(sheet)
        assert sheet.document_json["rows"][0][1] == ""

        unmerge_response = client.post(
            "/api/note-sheets/sheets/61/patch",
            json={
                "base_version": sheet.version,
                "ops": [
                    {"op": "unmerge-cells", "row": 0, "col": 1},
                ],
            },
        )
        assert unmerge_response.status_code == 200, unmerge_response.json()
        session.refresh(sheet)
        assert sheet.document_json["merged_cells"] == []
    finally:
        _clear_user_override()


def test_note_sheet_operation_patch_materializes_first_editable_row(client, session):
    owner = _create_user(session, username="note-sheet-first-row-owner")
    sheet = SheetDocument(
        numeric_id=65,
        scope="notes",
        owner_type="note_sheet",
        owner_key="first-editable-row",
        sheet_key="main",
        title="空表首行编辑",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "schema_version": 1,
            "columns": ["姓名", "状态"],
            "column_ids": ["col-name", "col-status"],
            "rows": [],
            "row_ids": [],
            "grid_rows": [["姓名", "状态"]],
            "data_start_row": 1,
            "field_row_index": 0,
        },
    )
    session.add(sheet)
    session.commit()
    session.add(
        SheetPageSnapshot(
            sheet_id=str(sheet.id),
            sheet_numeric_id=sheet.numeric_id,
            sheet_version=sheet.version,
            sheet_updated_at=sheet.updated_at,
            page=1,
            page_size_key=50,
            paginate_key="true",
            document_json={"rows": [["旧投影"]]},
        )
    )
    session.commit()
    _override_user(owner)

    try:
        response = client.post(
            "/api/note-sheets/sheets/65/patch",
            json={
                "base_version": 1,
                "ops": [
                    {
                        "op": "set-cell-value",
                        "row_index": 0,
                        "column_index": 0,
                        "row_id": "row-first-edit",
                        "column_id": "col-name",
                        "expected_value": "",
                        "value": "首行内容",
                    },
                    {
                        "op": "set-cell-meta",
                        "row_index": 0,
                        "column_index": 0,
                        "row_id": "row-first-edit",
                        "column_id": "col-name",
                        "expected_meta": {},
                        "meta": {"style": {"background_color": "#fff2cc"}},
                    },
                ],
            },
        )

        assert response.status_code == 200, response.json()
        assert response.json()["updated_cell_count"] == 1
        session.refresh(sheet)
        assert sheet.version == 2
        assert sheet.document_json["rows"] == [["首行内容", ""]]
        assert sheet.document_json["row_ids"] == ["row-first-edit"]
        assert sheet.document_json["grid_rows"] == [["姓名", "状态"], ["首行内容", ""]]
        assert sheet.document_json["cell_meta"]["1:0"] == {
            "style": {"background_color": "#fff2cc"},
        }
    finally:
        _clear_user_override()


def test_note_sheet_operation_patch_uses_copy_on_write_for_identified_generic_cells(
    client,
    session,
    monkeypatch,
):
    owner = _create_user(session, username="note-sheet-copy-on-write-owner")
    sheet = SheetDocument(
        numeric_id=66,
        scope="notes",
        owner_type="note_sheet",
        owner_key="copy-on-write",
        sheet_key="main",
        title="写时复制 Patch",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "schema_version": 1,
            "columns": ["姓名", "状态"],
            "column_ids": ["col-name", "col-status"],
            "rows": [["张三", "待处理"]],
            "row_ids": ["row-zhangsan"],
            "grid_rows": [["姓名", "状态"], ["张三", "待处理"]],
            "data_start_row": 1,
            "field_row_index": 0,
            "cell_meta": {
                "1:1": {
                    "cell_type": "rich_text",
                    "rich_text": {"spans": [{"start": 0, "end": 3, "style": {"bold": True}}]},
                    "style": {"background_color": "#fff2cc"},
                }
            },
        },
    )
    session.add(sheet)
    session.commit()
    _override_user(owner)

    def reject_slow_path(*_args, **_kwargs):
        raise AssertionError("identified generic cell patches must not normalize the full document")

    monkeypatch.setattr(note_sheets_api, "_apply_note_sheet_patch_ops", reject_slow_path)
    monkeypatch.setattr(note_sheets_api, "_strip_formula_cell_rich_text", reject_slow_path)

    try:
        response = client.post(
            "/api/note-sheets/sheets/66/patch",
            json={
                "base_version": 1,
                "ops": [
                    {
                        "op": "set-cell-value",
                        "row_index": 0,
                        "column_index": 1,
                        "row_id": "row-zhangsan",
                        "column_id": "col-status",
                        "expected_value": "待处理",
                        "value": "=1+1",
                    }
                ],
            },
        )

        assert response.status_code == 200, response.json()
        assert response.json()["version"] == 2
        session.refresh(sheet)
        assert sheet.document_json["rows"] == [["张三", "=1+1"]]
        assert sheet.document_json["grid_rows"] == [["姓名", "状态"], ["张三", "=1+1"]]
        assert sheet.document_json["cell_meta"]["1:1"] == {
            "style": {"background_color": "#fff2cc"},
        }
    finally:
        _clear_user_override()


def test_note_sheet_operation_patch_rebases_unrelated_system_update_by_stable_cell_identity(
    client,
    session,
    monkeypatch,
):
    broadcasts: list[tuple[str, dict]] = []

    async def fake_broadcast(room: str, message: dict) -> None:
        broadcasts.append((room, message))

    monkeypatch.setattr(note_sheets_api.ws_manager, "broadcast", fake_broadcast)
    owner = _create_user(session, username="note-sheet-cell-rebase-owner")
    sheet = SheetDocument(
        numeric_id=64,
        scope="notes",
        owner_type="note_sheet",
        owner_key="cell-rebase",
        sheet_key="main",
        title="系统更新期间人工编辑",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "schema_version": 1,
            "columns": ["姓名", "状态", "系统统计"],
            "column_ids": ["col-name", "col-status", "col-system"],
            "rows": [["张三", "待处理", "旧统计"]],
            "row_ids": ["row-zhangsan"],
            "grid_rows": [["姓名", "状态", "系统统计"], ["张三", "待处理", "旧统计"]],
            "data_start_row": 1,
            "field_row_index": 0,
        },
    )
    session.add(sheet)
    session.commit()
    _override_user(owner)

    try:
        system_update = client.post(
            "/api/note-sheets/sheets/64/patch",
            json={
                "base_version": 1,
                "ops": [
                    {"op": "set-cell-value", "row_index": 0, "column_index": 2, "value": "新统计"},
                ],
            },
        )
        assert system_update.status_code == 200, system_update.json()
        assert system_update.json()["version"] == 2

        rebased_edit = client.post(
            "/api/note-sheets/sheets/64/patch",
            json={
                "base_version": 1,
                "mutation_id": "mutation-sheet-rebase",
                "client_instance_id": "page-sheet-rebase",
                "ops": [
                    {
                        "op": "set-cell-value",
                        "row_index": 0,
                        "column_index": 1,
                        "row_id": "row-zhangsan",
                        "column_id": "col-status",
                        "expected_value": "待处理",
                        "value": "人工修正",
                    },
                    {
                        "op": "set-cell-meta",
                        "row_index": 0,
                        "column_index": 1,
                        "row_id": "row-zhangsan",
                        "column_id": "col-status",
                        "expected_meta": {},
                        "meta": {"style": {"background_color": "#fff2cc"}},
                    },
                ],
            },
        )
        assert rebased_edit.status_code == 200, rebased_edit.json()
        assert rebased_edit.json()["version"] == 3
        session.refresh(sheet)
        assert sheet.document_json["rows"][0] == ["张三", "人工修正", "新统计"]
        assert sheet.document_json["cell_meta"]["1:1"]["style"]["background_color"] == "#fff2cc"
        assert broadcasts[-1][1]["mutation_id"] == "mutation-sheet-rebase"
        assert broadcasts[-1][1]["client_instance_id"] == "page-sheet-rebase"
        assert broadcasts[-1][1]["source_kind"] == "user"

        duplicate_delivery = client.post(
            "/api/note-sheets/sheets/64/patch",
            json={
                "base_version": 1,
                "mutation_id": "mutation-sheet-rebase",
                "client_instance_id": "page-sheet-rebase",
                "ops": [
                    {
                        "op": "set-cell-value",
                        "row_index": 0,
                        "column_index": 1,
                        "row_id": "row-zhangsan",
                        "column_id": "col-status",
                        "expected_value": "待处理",
                        "value": "人工修正",
                    },
                    {
                        "op": "set-cell-meta",
                        "row_index": 0,
                        "column_index": 1,
                        "row_id": "row-zhangsan",
                        "column_id": "col-status",
                        "expected_meta": {},
                        "meta": {"style": {"background_color": "#fff2cc"}},
                    },
                ],
            },
        )
        assert duplicate_delivery.status_code == 200, duplicate_delivery.json()
        assert duplicate_delivery.json()["version"] == 3
        session.refresh(sheet)
        assert sheet.version == 3

        same_cell_system_update = client.post(
            "/api/note-sheets/sheets/64/patch",
            json={
                "base_version": 3,
                "ops": [
                    {"op": "set-cell-value", "row_index": 0, "column_index": 1, "value": "系统覆盖"},
                ],
            },
        )
        assert same_cell_system_update.status_code == 200, same_cell_system_update.json()

        real_conflict = client.post(
            "/api/note-sheets/sheets/64/patch",
            json={
                "base_version": 3,
                "ops": [
                    {
                        "op": "set-cell-value",
                        "row_index": 0,
                        "column_index": 1,
                        "row_id": "row-zhangsan",
                        "column_id": "col-status",
                        "expected_value": "人工修正",
                        "value": "过期草稿",
                    },
                ],
            },
        )
        assert real_conflict.status_code == 409
        session.refresh(sheet)
        assert sheet.document_json["rows"][0][1] == "系统覆盖"
    finally:
        _clear_user_override()


def test_note_sheet_get_backfills_stable_row_and_column_ids(client, session):
    owner = _create_user(session, username="note-sheet-identity-owner")
    sheet = SheetDocument(
        numeric_id=62,
        scope="notes",
        owner_type="note_sheet",
        owner_key="identity",
        sheet_key="main",
        title="旧表身份补齐",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "schema_version": 1,
            "columns": ["姓名", "状态"],
            "rows": [["张三", "待处理"], ["李四", "已处理"]],
            "grid_rows": [["姓名", "状态"], ["张三", "待处理"], ["李四", "已处理"]],
            "data_start_row": 1,
            "field_row_index": 0,
        },
    )
    session.add(sheet)
    session.commit()
    _override_user(owner)

    try:
        response = client.get("/api/note-sheets/sheets/62")
        assert response.status_code == 200, response.json()
        document = response.json()["document_json"]
        assert len(document["row_ids"]) == 2
        assert len(document["column_ids"]) == 2
        assert all(str(row_id).startswith("row_") for row_id in document["row_ids"])
        assert all(str(column_id).startswith("col_") for column_id in document["column_ids"])

        session.refresh(sheet)
        assert sheet.document_json["row_ids"] == document["row_ids"]
        assert sheet.document_json["column_ids"] == document["column_ids"]
    finally:
        _clear_user_override()


def test_note_sheet_structure_patch_uses_stable_ids_and_keeps_metadata_aligned(client, session):
    owner = _create_user(session, username="note-sheet-structure-owner")
    sheet = SheetDocument(
        numeric_id=63,
        scope="notes",
        owner_type="note_sheet",
        owner_key="structure-patch",
        sheet_key="main",
        title="结构 Patch",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "schema_version": 1,
            "columns": ["姓名", "状态", "备注"],
            "column_ids": ["col_name", "col_status", "col_note"],
            "rows": [["张三", "待处理", "a"], ["李四", "已处理", "b"]],
            "row_ids": ["row_zhang", "row_li"],
            "grid_rows": [["姓名", "状态", "备注"], ["张三", "待处理", "a"], ["李四", "已处理", "b"]],
            "data_start_row": 1,
            "field_row_index": 0,
            "cell_meta": {"1:1": {"cell_type": "rich_text"}, "2:2": {"cell_type": "note"}},
            "column_widths": [80, 90, 100],
            "column_configs": {"状态": {"display_mode": "single_line"}, "备注": {"hidden": True}},
            "merged_cells": [],
        },
    )
    session.add(sheet)
    session.commit()
    _override_user(owner)

    try:
        response = client.post(
            "/api/note-sheets/sheets/63/patch",
            json={
                "base_version": sheet.version,
                "ops": [
                    {"op": "insert-row", "after_row_id": "row_zhang", "row_id": "row_wang", "row": ["王五", "新建", "c"]},
                    {"op": "delete-row", "row_id": "row_li"},
                    {
                        "op": "insert-column",
                        "after_column_id": "col_name",
                        "column_id": "col_priority",
                        "column": {"header": "优先级", "width": 144, "config": {"value_type": "number"}},
                    },
                    {"op": "delete-column", "column_id": "col_note"},
                ],
            },
        )
        assert response.status_code == 200, response.json()
        session.refresh(sheet)
        document = sheet.document_json
        assert sheet.version == 2
        assert document["row_ids"] == ["row_zhang", "row_wang"]
        assert document["column_ids"] == ["col_name", "col_priority", "col_status"]
        assert document["columns"] == ["姓名", "优先级", "状态"]
        assert document["rows"] == [["张三", "", "待处理"], ["王五", "", "新建"]]
        assert document["grid_rows"] == [["姓名", "优先级", "状态"], ["张三", "", "待处理"], ["王五", "", "新建"]]
        assert document["cell_meta"] == {"1:2": {"cell_type": "rich_text"}}
        assert document["column_widths"] == [80, 144, 90]
        assert document["column_configs"]["优先级"] == {"value_type": "number"}
        assert document["column_configs"]["状态"] == {"display_mode": "single_line"}
        assert "备注" not in document["column_configs"]

        stale_response = client.post(
            "/api/note-sheets/sheets/63/patch",
            json={
                "base_version": 1,
                "ops": [{"op": "delete-row", "row_id": "row_zhang"}],
            },
        )
        assert stale_response.status_code == 409
        session.refresh(sheet)
        assert sheet.document_json["row_ids"] == ["row_zhang", "row_wang"]
    finally:
        _clear_user_override()


def test_attendance_questionnaire_sheet_get_backfills_course_links(client, session):
    owner = _create_user(session, username="note-sheet-questionnaire-link-owner")
    source_sheet = SheetDocument(
        numeric_id=4,
        scope="notes",
        owner_type="note_sheet",
        owner_key="attendance-summary",
        sheet_key="courses",
        title="课程",
        document_json={
            "schema_version": 1,
            "columns": [
                "课程类型",
                "课程名称",
                "在线考勤表",
                "考勤负责人",
                "课次链接",
                "打卡链接",
                "备注",
                "课程开始日期",
                "课程结束日期",
                "考勤实际完成结点",
            ],
                "rows": [
                    [
                        "禅宗5阶",
                        "20260412禅宗12期一阶",
                        {
                            "value": "20260412禅宗12期一阶",
                            "link": {
                                "url": "https://www.kdocs.cn/l/nianzhu12",
                            },
                        },
                        "陈坤泽",
                        "",
                        "",
                        "",
                    "04/12",
                    "06/14",
                    "",
                ],
            ],
            },
        )
    data_sheet = SheetDocument(
        numeric_id=5,
        scope="notes",
        owner_type="attendance_questionnaire",
        owner_key="wjx-data",
        sheet_key="data",
        title="问卷数据",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        version=1,
        document_json={
            "schema_version": 1,
            "columns": [
                "序号",
                "提交时间",
                "来源",
                "课程",
                "学号",
                "姓名",
                "修正需求",
                "补充说明",
                "处理状态",
            ],
            "rows": [
                [
                    "651",
                    "2026/4/20 07:51:46",
                    "微信",
                    "20260412禅宗12期一阶",
                    "5组6号",
                    "陈香米",
                    "第一堂视频课",
                    "-",
                    "确认中",
                ],
            ],
            "grid_rows": [
                [
                    "序号",
                    "提交时间",
                    "来源",
                    "课程",
                    "学号",
                    "姓名",
                    "修正需求",
                    "补充说明",
                    "处理状态",
                ],
                [
                    "651",
                    "2026/4/20 07:51:46",
                    "微信",
                    "20260412禅宗12期一阶",
                    "5组6号",
                    "陈香米",
                    "第一堂视频课",
                    "-",
                    "确认中",
                ],
            ],
            "data_start_row": 1,
            "field_row_index": 0,
            "column_configs": {
                "AI初判": {"display_mode": "single_line"},
            },
            "cell_meta": {
                "0:3": {"link": {"url": "https://example.com/legacy-data-row-coordinate"}},
                "1:3": {"link": {"url": "https://example.com/stale-next-row-link"}},
            },
        },
    )
    session.add(source_sheet)
    session.add(data_sheet)
    session.commit()
    session.refresh(data_sheet)

    _override_user(owner)
    try:
        response = client.get("/api/note-sheets/sheets/5")
        assert response.status_code == 200
        detail = response.json()
        assert detail["document_json"]["columns"] == [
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
            "AI初判",
        ]
        assert detail["document_json"]["rows"][0][4] == ""
        assert detail["document_json"]["rows"][0][5] == "5组6号"
        assert detail["document_json"]["grid_rows"][0] == detail["document_json"]["columns"]
        assert detail["document_json"]["grid_rows"][1][4] == ""
        assert detail["document_json"]["grid_rows"][1][5] == "5组6号"
        assert detail["document_json"]["column_configs"]["AI初判"]["display_mode"] == "single_line"
        assert "0:3" not in detail["document_json"]["cell_meta"]
        assert detail["document_json"]["rows"][0][3] == {
            "value": "20260412禅宗12期一阶",
            "link": {"url": "https://www.kdocs.cn/l/nianzhu12"},
        }
        assert detail["document_json"]["grid_rows"][1][3] == detail["document_json"]["rows"][0][3]

        persisted = session.exec(select(SheetDocument).where(SheetDocument.numeric_id == 5)).first()
        assert persisted is not None
        assert persisted.version == 2
        assert persisted.document_json["rows"][0][4] == ""
        assert persisted.document_json["column_configs"]["AI初判"]["display_mode"] == "single_line"
        assert persisted.document_json["rows"][0][3]["link"]["url"] == "https://www.kdocs.cn/l/nianzhu12"

        second_response = client.get("/api/note-sheets/sheets/5")
        assert second_response.status_code == 200
        second_detail = second_response.json()
        assert second_detail["version"] == 2
        persisted = session.exec(select(SheetDocument).where(SheetDocument.numeric_id == 5)).first()
        assert persisted is not None
        assert persisted.version == 2
    finally:
        _clear_user_override()


def test_attendance_questionnaire_sheet_get_reconciles_rows_from_entries(client, session):
    from backend.api.routes.attendance import attendance as attendance_api

    owner = _create_user(session, username="note-sheet-questionnaire-reconcile-owner")
    source_sheet = SheetDocument(
        numeric_id=4,
        scope="notes",
        owner_type="note_sheet",
        owner_key="attendance-summary",
        sheet_key="courses",
        title="课程",
        document_json={
            "schema_version": 1,
            "columns": ["课程类型", "课程名称", "在线考勤表", "考勤负责人"],
            "rows": [
                [
                    "禅宗二阶",
                    "禅宗11期二阶",
                    {
                        "value": "20260412禅宗11期二阶",
                        "link": {"url": "https://www.kdocs.cn/l/zen11-stage2"},
                    },
                    "陈坤泽, 白玄度",
                ],
                [
                    "禅宗一阶",
                    "禅宗12期一阶",
                    {
                        "value": "20260412禅宗12期一阶",
                        "link": {"url": "https://www.kdocs.cn/l/zen12-stage1"},
                    },
                    "陈坤泽, Judy chen",
                ],
            ],
        },
    )
    data_sheet = SheetDocument(
        numeric_id=5,
        scope="notes",
        owner_type="attendance_questionnaire",
        owner_key="wjx-data",
        sheet_key="data",
        title="问卷数据",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        version=1,
        document_json={
            "schema_version": 1,
            "columns": [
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
                "AI初判",
            ],
            "rows": [[
                "683",
                "2026/06/14 12:31:47",
                "采集系统",
                {"value": "20260412禅宗12期一阶", "link": {"url": "https://www.kdocs.cn/l/zen12-stage1"}},
                "Judy chen",
                "306",
                "韩羽婷",
                "旧问题",
                "",
                "人工备注保留",
                "",
            ]],
            "grid_rows": [
                [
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
                    "AI初判",
                ],
                [
                    "683",
                    "2026/06/14 12:31:47",
                    "采集系统",
                    {"value": "20260412禅宗12期一阶", "link": {"url": "https://www.kdocs.cn/l/zen12-stage1"}},
                    "Judy chen",
                    "306",
                    "韩羽婷",
                    "旧问题",
                    "",
                    "人工备注保留",
                    "",
                ],
            ],
            "data_start_row": 1,
            "field_row_index": 0,
        },
    )
    entry = AttendanceWjxDataEntry(
        activity_id=attendance_api.LOCAL_FEEDBACK_ACTIVITY_ID,
        seq=683,
        submitted_at_text="2026/06/14 12:31:47",
        source="采集系统",
        source_detail="CodeYun反馈表",
        course_name="20260412禅宗11期二阶",
        student_id_text="306",
        student_name="韩羽婷",
        correction_request="第九周5阿含经 完成当堂学习",
        extra_note="",
        process_status="",
    )
    session.add(source_sheet)
    session.add(data_sheet)
    session.add(entry)
    session.commit()
    session.refresh(data_sheet)

    _override_user(owner)
    try:
        response = client.get("/api/note-sheets/sheets/5")
        assert response.status_code == 200
        detail = response.json()
        row = detail["document_json"]["rows"][0]
        assert row[3] == {
            "value": "20260412禅宗11期二阶",
            "link": {"url": "https://www.kdocs.cn/l/zen11-stage2"},
        }
        assert row[4] == "白玄度"
        assert row[7] == "第九周5阿含经 完成当堂学习"
        assert row[9] == "人工备注保留"

        persisted = session.exec(select(SheetDocument).where(SheetDocument.numeric_id == 5)).first()
        assert persisted is not None
        assert persisted.version == 2
        assert persisted.document_json["rows"][0][3]["value"] == "20260412禅宗11期二阶"
        assert persisted.document_json["rows"][0][4] == "白玄度"
    finally:
        _clear_user_override()


def test_attendance_questionnaire_sheet_normalize_preserves_frontend_default_ai_display():
    from backend.api.routes.attendance.attendance import _normalize_attendance_wjx_sheet_document

    normalized = _normalize_attendance_wjx_sheet_document({
        "schema_version": 1,
        "columns": [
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
            "AI初判",
        ],
        "rows": [],
        "column_configs": {},
    })
    ai_config = normalized["column_configs"].get("AI初判") or {}
    assert ai_config.get("display_mode") is None

    legacy_normalized = _normalize_attendance_wjx_sheet_document({
        "schema_version": 1,
        "columns": [
            "序号",
            "提交时间",
            "来源",
            "课程",
            "学号",
            "姓名",
            "修正需求",
            "补充说明",
            "处理状态",
        ],
        "rows": [],
        "column_configs": {},
    })
    assert legacy_normalized["column_configs"]["AI初判"]["display_mode"] == "wrap"


def test_note_sheet_rejects_default_blank_overwrite(client, session):
    user = _create_user(session, username="note-sheet-blank-guard-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "课程",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["课程类型", "课程名称", "在线考勤表"],
                    "rows": [["", "", "20250106念住闯关"]],
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet = create_sheet_response.json()

        overwrite_response = client.put(
            f"/api/note-sheets/sheets/{sheet['id']}",
            json={
                "document_json": {
                    "schema_version": 1,
                    "columns": ["列1", "列2", "列3"],
                    "rows": [],
                },
            },
        )
        assert overwrite_response.status_code == 409
        assert overwrite_response.json()["detail"] == "拒绝使用默认空表覆盖已有表格数据"

        persisted = session.exec(select(SheetDocument).where(SheetDocument.numeric_id == sheet["id"])).one()
        assert persisted.document_json["columns"] == ["课程类型", "课程名称", "在线考勤表"]
        assert persisted.document_json["rows"] == [["", "", "20250106念住闯关"]]
    finally:
        _clear_user_override()


def test_note_sheet_sort_shifts_moved_formula_references(client, session):
    user = _create_user(session, username="note-sheet-formula-sort-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "公式排序表",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["名称", "课程", "公式"],
                    "rows": [
                        ["b", "课程乙", "=B1 + B2"],
                        ["a", "课程甲", "=$B2 + B$1 + $B$1"],
                    ],
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet = create_sheet_response.json()

        sort_response = client.post(
            f"/api/note-sheets/sheets/{sheet['id']}/sort",
            json={"column_index": 0, "direction": "asc"},
        )
        assert sort_response.status_code == 200

        assert sort_response.json()["document_json"]["rows"] == [
            ["a", "课程甲", "=$B1 + B$2 + $B$2"],
            ["b", "课程乙", "=B2 + B1"],
        ]
    finally:
        _clear_user_override()


def test_note_sheet_sort_date_formula_uses_typed_date_value(client, session):
    user = _create_user(session, username="note-sheet-date-formula-sort-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "日期公式排序表",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["在线考勤表", "课程开始日期"],
                    "rows": [
                        ["20260409梵呗增益", '=DATE_PARSE(A1, "yyyymmdd")'],
                        ["20250106念住闯关", '=DATE_PARSE(A2, "yyyymmdd")'],
                        ["20260301禅宗46期五阶", '=DATE_PARSE(A3, "yyyymmdd")'],
                    ],
                    "column_configs": {
                        "课程开始日期": {
                            "value_type": "date",
                            "display_format": "m/d",
                        },
                    },
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet = create_sheet_response.json()

        sort_response = client.post(
            f"/api/note-sheets/sheets/{sheet['id']}/sort",
            json={"column_index": 1, "direction": "asc"},
        )
        assert sort_response.status_code == 200

        assert sort_response.json()["document_json"]["rows"] == [
            ["20250106念住闯关", '=DATE_PARSE(A1, "yyyymmdd")'],
            ["20260301禅宗46期五阶", '=DATE_PARSE(A2, "yyyymmdd")'],
            ["20260409梵呗增益", '=DATE_PARSE(A3, "yyyymmdd")'],
        ]
    finally:
        _clear_user_override()


def test_note_sheet_sort_date_formula_uses_sheet_v2_addresses(client, session):
    user = _create_user(session, username="note-sheet-sheet-v2-formula-sort-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        columns = ["在线考勤表", "课程开始日期"]
        rows = [
            ["20260409梵呗增益", '=DATE_PARSE(A2, "yyyymmdd")'],
            ["20250106念住闯关", '=DATE_PARSE(A3, "yyyymmdd")'],
            ["20260301禅宗46期五阶", '=DATE_PARSE(A4, "yyyymmdd")'],
        ]
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "工作表地址公式排序表",
                "document_json": {
                    "schema_version": 1,
                    "columns": columns,
                    "rows": rows,
                    "grid_rows": [columns, *rows],
                    "data_start_row": 1,
                    "field_row_index": 0,
                    "formula_reference_origin": "sheet_v2",
                    "column_configs": {
                        "课程开始日期": {
                            "value_type": "date",
                            "display_format": "m/d",
                        },
                    },
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet = create_sheet_response.json()

        sort_response = client.post(
            f"/api/note-sheets/sheets/{sheet['id']}/sort",
            json={"column_index": 1, "direction": "asc"},
        )
        assert sort_response.status_code == 200

        assert sort_response.json()["document_json"]["rows"] == [
            ["20250106念住闯关", '=DATE_PARSE(A2, "yyyymmdd")'],
            ["20260301禅宗46期五阶", '=DATE_PARSE(A3, "yyyymmdd")'],
            ["20260409梵呗增益", '=DATE_PARSE(A4, "yyyymmdd")'],
        ]
    finally:
        _clear_user_override()


def test_note_sheet_sort_date_offset_formula_uses_referenced_value(client, session):
    user = _create_user(session, username="note-sheet-date-offset-sort-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "日期偏移排序表",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["在线考勤表", "课程开始日期", "课程结束日期"],
                    "rows": [
                        ["20260409梵呗增益", '=DATE_PARSE(A1, "yyyymmdd")', "=B1+5.5"],
                        ["20250106念住闯关", '=DATE_PARSE(A2, "yyyymmdd")', "=B2+5.5"],
                        ["20260301禅宗46期五阶", '=DATE_PARSE(A3, "yyyymmdd")', "=B3+5.5"],
                    ],
                    "column_configs": {
                        "课程开始日期": {"value_type": "date", "display_format": "m/d"},
                        "课程结束日期": {"value_type": "date", "display_format": "m/d"},
                    },
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet = create_sheet_response.json()

        sort_response = client.post(
            f"/api/note-sheets/sheets/{sheet['id']}/sort",
            json={"column_index": 2, "direction": "asc"},
        )
        assert sort_response.status_code == 200

        assert sort_response.json()["document_json"]["rows"] == [
            ["20250106念住闯关", '=DATE_PARSE(A1, "yyyymmdd")', "=B1+5.5"],
            ["20260301禅宗46期五阶", '=DATE_PARSE(A2, "yyyymmdd")', "=B2+5.5"],
            ["20260409梵呗增益", '=DATE_PARSE(A3, "yyyymmdd")', "=B3+5.5"],
        ]
    finally:
        _clear_user_override()


def test_note_sheet_sort_percent_uses_numeric_ratio(client, session):
    user = _create_user(session, username="note-sheet-percent-sort-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "百分比排序表",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["课程", "返款率"],
                    "rows": [
                        ["甲", "75%"],
                        ["乙", "0.2"],
                        ["丙", "100%"],
                    ],
                    "column_configs": {
                        "返款率": {"value_type": "percent"},
                    },
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet = create_sheet_response.json()

        sort_response = client.post(
            f"/api/note-sheets/sheets/{sheet['id']}/sort",
            json={"column_index": 1, "direction": "asc"},
        )
        assert sort_response.status_code == 200

        assert sort_response.json()["document_json"]["rows"] == [
            ["乙", "0.2"],
            ["甲", "75%"],
            ["丙", "100%"],
        ]
    finally:
        _clear_user_override()


def test_attendance_summary_generates_next_month_templates_idempotently(client, session):
    user = _create_user(session, username="note-sheet-attendance-template-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    def serial(year: int, month: int, day: int) -> str:
        return str((date(year, month, day) - date(1970, 1, 1)).days + 25569)

    try:
        workbook = WorkbookDocument(
            numeric_id=2,
            title="武陵禅寺网课考勤汇总",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
        )
        sheet = SheetDocument(
            numeric_id=4,
            scope="notes",
            owner_type="note_sheet",
            owner_key="4",
            sheet_key="4",
            title="课程",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": [
                    "课程类型",
                    "课程名称",
                    "在线考勤表",
                    "考勤负责人",
                    "备注",
                    "返款频次",
                    "课程开始日期",
                    "课程结束日期",
                    "考勤实际完成结点",
                    "报名费",
                    "报名人数",
                    "总报名费",
                    "退课人数",
                    "实际总报名费",
                    "促学金矫正",
                    "已返款",
                    "剩余促学金",
                    "返款率",
                ],
                "rows": [
                    ["念住闯关", "2025念住闯关第2部分", "20250106念住闯关", "如如, 陈坤泽"],
                    [
                        "念住",
                        "第39届念住",
                        {"value": "20260401第39届念住", "link": {"url": "https://www.kdocs.cn/l/source-nianzhu"}},
                        "如如, 陈坤泽",
                        "",
                        "每天上午6:14~7:07之后",
                        serial(2026, 4, 1),
                        "=G2+26",
                        "",
                        "620",
                        "7",
                        "=J2*K2",
                    ],
                    [
                        "觉观",
                        "第45届觉观",
                        {"value": "20260401第45届觉观", "link": {"url": "https://www.kdocs.cn/l/source-jueguan"}},
                        "月上, 陈成, 陈坤泽",
                        "",
                        "每天上午6:00~6:49之后",
                        serial(2026, 4, 1),
                        "=G3+24",
                        "",
                        "499",
                        "54",
                        "=J3*K3",
                    ],
                    ["梵呗初阶", "梵呗初阶", "20260309梵呗初阶", "王秀芹, 乐道行音, 陈坤泽", "", "数据每晚21点更新，次日返款", serial(2026, 3, 9), serial(2026, 3, 24), "", "550", "3", "=J4*K4"],
                    ["梵呗增益", "梵呗增益", "20260409梵呗增益", "王秀芹, 卓尔不凡, 陈坤泽", "", "数据每晚21点更新，次日返款", serial(2026, 4, 9), serial(2026, 5, 4), "", "500", "0", "=J5*K5"],
                ],
                "cell_meta": {},
                "entity_columns": [
                    {"id": f"col_{index}", "header": header}
                    for index, header in enumerate([
                        "课程类型",
                        "课程名称",
                        "在线考勤表",
                        "考勤负责人",
                        "备注",
                        "返款频次",
                        "课程开始日期",
                        "课程结束日期",
                        "考勤实际完成结点",
                        "报名费",
                        "报名人数",
                        "总报名费",
                        "退课人数",
                        "实际总报名费",
                        "促学金矫正",
                        "已返款",
                        "剩余促学金",
                        "返款率",
                    ])
                ],
                "entity_rows": [
                    {},
                    {"id": "row-nianzhu", "kind": "data"},
                    {"id": "row-jueguan", "kind": "data"},
                    {"id": "row-fanbei-chujie", "kind": "data"},
                    {"id": "row-fanbei-zengyi", "kind": "data"},
                ],
                "entity_cells": {},
            },
        )
        session.add(workbook)
        session.add(sheet)
        session.commit()
        session.refresh(workbook)
        session.refresh(sheet)
        session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
        session.commit()
        initial_version = sheet.version

        stale_response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/generate-next-month-templates",
            json={"base_version": initial_version + 1, "target_year": 2026, "target_month": 5},
        )
        assert stale_response.status_code == 409

        response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/generate-next-month-templates",
            json={"base_version": initial_version, "target_year": 2026, "target_month": 5},
        )
        assert response.status_code == 200
        payload = response.json()
        assert [item["course_name"] for item in payload["generated"]] == ["第46届觉观", "第40届念住", "梵呗初阶"]
        rows = payload["sheet"]["document_json"]["rows"]
        assert rows[0][0:4] == ["念住闯关", "2025念住闯关第2部分", "20250106念住闯关", "如如, 陈坤泽"]
        assert [row[0] for row in rows] == ["念住闯关", "觉观", "觉观", "念住", "念住", "梵呗初阶", "梵呗初阶", "梵呗增益"]
        generated_by_name = {row[1]: (index, row) for index, row in enumerate(rows) if row[1] in {"第40届念住", "第46届觉观"}}
        nianzhu_index, nianzhu_row = generated_by_name["第40届念住"]
        jueguan_index, jueguan_row = generated_by_name["第46届觉观"]
        assert nianzhu_row == [
            "念住",
            "第40届念住",
            "第40届念住",
            "如如, 陈坤泽",
            "",
            "每天上午6:14~7:07之后",
            serial(2026, 5, 1),
            f"=G{nianzhu_index + 1}+26",
            "",
            "620",
            "",
            f"=J{nianzhu_index + 1}*K{nianzhu_index + 1}",
            "",
            "",
            "",
            "",
            "",
            "",
        ]
        assert jueguan_row[0:10] == [
            "觉观",
            "第46届觉观",
            "第46届觉观",
            "月上, 陈成, 陈坤泽",
            "",
            "每天上午6:00~6:49之后",
            serial(2026, 5, 1),
            f"=G{jueguan_index + 1}+24",
            "",
            "499",
        ]
        assert jueguan_row[10:12] == ["", f"=J{jueguan_index + 1}*K{jueguan_index + 1}"]
        fanbei_index = next(index for index, row in enumerate(rows) if row[2] == "20260509梵呗初阶")
        assert rows[fanbei_index][0:12] == [
            "梵呗初阶",
            "梵呗初阶",
            "20260509梵呗初阶",
            "王秀芹, 乐道行音, 陈坤泽",
            "",
            "数据每晚21点更新，次日返款",
            serial(2026, 5, 9),
            serial(2026, 5, 24),
            "",
            "550",
            "",
            f"=J{fanbei_index + 1}*K{fanbei_index + 1}",
        ]
        old_nianzhu_index = next(index for index, row in enumerate(rows) if row[1] == "第39届念住")
        old_jueguan_index = next(index for index, row in enumerate(rows) if row[1] == "第45届觉观")
        assert rows[old_nianzhu_index][7] == f"=G{old_nianzhu_index + 1}+26"
        assert rows[old_jueguan_index][7] == f"=G{old_jueguan_index + 1}+24"

        persisted = session.exec(select(SheetDocument).where(SheetDocument.numeric_id == 4)).one()
        assert not any(
            "link" in entry
            for entry in persisted.document_json.get("cell_meta", {}).values()
            if isinstance(entry, dict)
        )
        assert persisted.document_json["rows"][old_nianzhu_index][2] == {
            "value": "20260401第39届念住",
            "link": {"url": "https://www.kdocs.cn/l/source-nianzhu"},
        }
        assert persisted.document_json["rows"][old_jueguan_index][2] == {
            "value": "20260401第45届觉观",
            "link": {"url": "https://www.kdocs.cn/l/source-jueguan"},
        }
        assert persisted.document_json["entity_rows"][old_nianzhu_index] == {"id": "row-nianzhu", "kind": "data"}
        assert persisted.document_json["entity_rows"][old_jueguan_index] == {"id": "row-jueguan", "kind": "data"}
        assert (
            note_sheets_api._get_document_cell_link_url(persisted.document_json, old_nianzhu_index, 2)
            == "https://www.kdocs.cn/l/source-nianzhu"
        )
        assert (
            note_sheets_api._get_document_cell_link_url(persisted.document_json, old_jueguan_index, 2)
            == "https://www.kdocs.cn/l/source-jueguan"
        )

        second_response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/generate-next-month-templates",
            json={"base_version": payload["sheet"]["version"], "target_year": 2026, "target_month": 5},
        )
        assert second_response.status_code == 200
        second_payload = second_response.json()
        assert second_payload["generated"] == []
        assert [item["reason"] for item in second_payload["skipped"]] == ["目标课程已存在", "目标课程已存在", "目标课程已存在"]
        assert len(second_payload["sheet"]["document_json"]["rows"]) == 8

        fanbei_zengyi_row_index = next(
            index
            for index, row in enumerate(second_payload["sheet"]["document_json"]["rows"])
            if row[0] == "梵呗增益"
        )
        generic_response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/generate-course-template",
            json={"base_version": second_payload["sheet"]["version"], "row_index": fanbei_zengyi_row_index},
        )
        assert generic_response.status_code == 200
        generic_payload = generic_response.json()
        assert [item["course_name"] for item in generic_payload["generated"]] == ["梵呗增益"]
        generic_rows = generic_payload["sheet"]["document_json"]["rows"]
        assert generic_rows[7][0:12] == [
            "梵呗增益",
            "梵呗增益",
            "20260609梵呗增益",
            "王秀芹, 卓尔不凡, 陈坤泽",
            "",
            "数据每晚21点更新，次日返款",
            serial(2026, 6, 9),
            serial(2026, 7, 4),
            "",
            "500",
            "",
            "=J8*K8",
        ]
    finally:
        _clear_user_override()


def test_note_sheet_export_allows_anonymous_viewer_and_exports_current_grid(client, session):
    owner = _create_user(session, username="sheet-export-owner")
    sheet = SheetDocument(
        numeric_id=9301,
        scope="notes",
        owner_type="user",
        owner_key=str(owner.id),
        sheet_key="course-summary",
        title="课程",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "schema_version": 1,
            "columns": ["课程", "人数"],
            "data_start_row": 2,
            "grid_rows": [
                ["课程", "人数"],
                ["导出excel", "说明"],
                ["修道班13期1阶", {"value": "77", "link": {"url": "https://example.com/help"}}],
            ],
            "rows": [["修道班13期1阶", "77"]],
            "cell_meta": {
                "0:0": {"style": {"background_color": "#D9E1F2", "bold": True}},
                "1:0": {"action": {"type": "sheet_export", "label": "导出excel"}},
            },
            "column_widths": [140, 70],
        },
    )
    session.add(sheet)
    session.commit()
    session.refresh(sheet)
    grant = ResourceAccessGrant(
        resource_type="sheet",
        resource_id=str(sheet.numeric_id),
        subject_key="anonymous",
        subject_type="anonymous",
        role="viewer",
    )
    session.add(grant)
    session.commit()

    response = client.get(f"/api/note-sheets/sheets/{sheet.numeric_id}/export")

    assert response.status_code == 200
    assert "课程.xlsx" in unquote(response.headers["content-disposition"])
    workbook = load_workbook(io.BytesIO(response.content), data_only=True)
    worksheet = workbook.active
    assert worksheet.title == "课程"
    assert worksheet["A1"].value == "课程"
    assert worksheet["A1"].fill.fgColor.rgb.endswith("D9E1F2")
    assert worksheet["A2"].value is None
    assert worksheet["B2"].value == "说明"
    assert worksheet["A3"].value == "修道班13期1阶"
    assert worksheet["B3"].value == "77"
    assert worksheet["B3"].hyperlink.target == "https://example.com/help"

    session.delete(grant)
    session.commit()
    assert client.get(f"/api/note-sheets/sheets/{sheet.numeric_id}/export").status_code == 403


def test_note_sheet_export_names_file_after_workbook_not_worksheet(client, session):
    """另存为.xlsx 默认文件名取工作簿名，工作表名留在 xlsx 内部 tab 上。"""
    owner = _create_user(session, username="sheet-export-workbook-name-owner")
    workbook_document = WorkbookDocument(
        numeric_id=9350,
        title="念住闯关48期",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
    )
    sheet = SheetDocument(
        numeric_id=9351,
        scope="notes",
        owner_type="user",
        owner_key=str(owner.id),
        sheet_key="attendance",
        title="考勤表",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "columns": ["学号", "姓名"],
            "data_start_row": 1,
            "grid_rows": [["学号", "姓名"], ["1_01", "苏桂华"]],
            "rows": [["1_01", "苏桂华"]],
        },
    )
    session.add(workbook_document)
    session.add(sheet)
    session.flush()
    session.add(WorkbookSheetLink(workbook_id=workbook_document.id, sheet_id=sheet.id, order_index=10))
    session.add(ResourceAccessGrant(
        resource_type="workbook",
        resource_id=str(workbook_document.numeric_id),
        subject_key="anonymous",
        subject_type="anonymous",
        role="viewer",
    ))
    session.commit()

    # 独立 /sheet/<id> 页面不带 workbook_id，也要按工作簿名下载。
    standalone_response = client.get(f"/api/note-sheets/sheets/{sheet.numeric_id}/export")
    assert standalone_response.status_code == 200
    standalone_filename = unquote(standalone_response.headers["content-disposition"])
    assert "念住闯关48期.xlsx" in standalone_filename
    assert "考勤表" not in standalone_filename

    workbook_response = client.get(
        f"/api/note-sheets/sheets/{sheet.numeric_id}/export",
        params={"workbook_id": workbook_document.numeric_id},
    )
    assert workbook_response.status_code == 200
    assert "念住闯关48期.xlsx" in unquote(workbook_response.headers["content-disposition"])

    exported = load_workbook(io.BytesIO(standalone_response.content), data_only=True)
    assert exported.sheetnames == ["考勤表"]


def test_workbook_export_preserves_sheet_order_and_exports_all_readable_sheets(client, session):
    owner = _create_user(session, username="workbook-export-owner")
    workbook_document = WorkbookDocument(
        numeric_id=9401,
        title="课程总表",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
    )
    course_sheet = SheetDocument(
        numeric_id=9402,
        scope="notes",
        owner_type="user",
        owner_key=str(owner.id),
        sheet_key="courses",
        title="课程",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "columns": ["课程", "人数"],
            "data_start_row": 1,
            "grid_rows": [["课程", "人数"], ["念住", 20]],
            "rows": [["念住", 20]],
        },
    )
    questionnaire_sheet = SheetDocument(
        numeric_id=9403,
        scope="notes",
        owner_type="user",
        owner_key=str(owner.id),
        sheet_key="questionnaires",
        title="问卷数据",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
        document_json={
            "columns": ["姓名", "状态"],
            "data_start_row": 1,
            "grid_rows": [["姓名", "状态"], ["甲", "完成"]],
            "rows": [["甲", "完成"]],
        },
    )
    session.add(workbook_document)
    session.add(course_sheet)
    session.add(questionnaire_sheet)
    session.flush()
    session.add(WorkbookSheetLink(workbook_id=workbook_document.id, sheet_id=questionnaire_sheet.id, order_index=20))
    session.add(WorkbookSheetLink(workbook_id=workbook_document.id, sheet_id=course_sheet.id, order_index=10))
    session.add(ResourceAccessGrant(
        resource_type="workbook",
        resource_id=str(workbook_document.numeric_id),
        subject_key="anonymous",
        subject_type="anonymous",
        role="viewer",
    ))
    session.commit()

    response = client.get(f"/api/note-sheets/workbooks/{workbook_document.numeric_id}/export")

    assert response.status_code == 200
    assert "课程总表.xlsx" in unquote(response.headers["content-disposition"])
    exported = load_workbook(io.BytesIO(response.content), data_only=True)
    assert exported.sheetnames == ["课程", "问卷数据"]
    assert exported["课程"]["A2"].value == "念住"
    assert exported["课程"]["B2"].value == 20
    assert exported["问卷数据"]["A2"].value == "甲"
    assert exported["问卷数据"]["B2"].value == "完成"


def test_attendance_summary_next_month_templates_can_skip_monthly_course_type(client, session):
    user = _create_user(session, username="note-sheet-attendance-template-skip-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    def serial(year: int, month: int, day: int) -> str:
        return str((date(year, month, day) - date(1970, 1, 1)).days + 25569)

    try:
        workbook = WorkbookDocument(
            numeric_id=2,
            title="武陵禅寺网课考勤汇总",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
        )
        sheet = SheetDocument(
            numeric_id=4,
            scope="notes",
            owner_type="note_sheet",
            owner_key="4",
            sheet_key="4",
            title="课程",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": [
                    "课程类型",
                    "课程名称",
                    "在线考勤表",
                    "考勤负责人",
                    "返款频次",
                    "课程开始日期",
                    "课程结束日期",
                    "考勤实际完成结点",
                    "报名费",
                    "报名人数",
                    "总报名费",
                ],
                "rows": [
                    ["念住", "第41届念住", "第41届念住", "如如, 陈坤泽", "每天上午", serial(2026, 6, 1), "=F1+26", "", "620", "1", "=I1*J1"],
                    ["觉观", "第47届觉观", "第47届觉观", "陈成, 陈坤泽", "每天上午", serial(2026, 6, 1), "=F2+24", "", "499", "1", "=I2*J2"],
                    ["梵呗初阶", "梵呗初阶", "20260609梵呗初阶", "王秀芹, 陈坤泽", "数据每晚21点更新", serial(2026, 6, 9), serial(2026, 6, 24), "", "550", "1", "=I3*J3"],
                ],
                "cell_meta": {},
            },
        )
        session.add(workbook)
        session.add(sheet)
        session.commit()
        session.refresh(workbook)
        session.refresh(sheet)
        session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
        session.commit()

        response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/generate-next-month-templates",
            json={
                "base_version": sheet.version,
                "target_year": 2026,
                "target_month": 7,
                "skip_course_types": ["梵呗初阶"],
            },
        )
        assert response.status_code == 200
        payload = response.json()
        assert [item["course_name"] for item in payload["generated"]] == ["第42届念住", "第48届觉观"]
        assert [(item["course_type"], item["reason"]) for item in payload["skipped"]] == [("梵呗初阶", "本月未排课")]
        rows = payload["sheet"]["document_json"]["rows"]
        assert not any(row[0] == "梵呗初阶" and row[2] == "20260709梵呗初阶" for row in rows)
    finally:
        _clear_user_override()


def test_course_template_clone_inherits_resource_grants(client, session, monkeypatch):
    """新课工作簿继承上一届模板时，workbook 和 sheet 两级权限必须一起继承。"""
    owner = _create_user(session, username="course-template-grant-owner")
    editor = _create_user(session, username="course-template-grant-editor")
    source_owner_key = "20260714-xiudaoban-13-stage1"

    source_workbook = WorkbookDocument(
        numeric_id=9600,
        title="修道班13期1阶",
        owner_user_id=owner.id,
        created_by_user_id=owner.id,
        updated_by_user_id=owner.id,
    )
    session.add(source_workbook)
    session.flush()

    sheet_specs = [
        ("attendance", "考勤表", ["学号", "姓名"], [["1", "甲"]]),
        ("registration", "报名表", ["序号", "姓名"], [["1", "甲"]]),
        ("video_config", "视频配置", ["lesson_id", "lesson_name"], [[1, "第01课"]]),
        ("video_data", "视频数据", ["用户ID", "lesson_id"], [["u1", 1]]),
        ("clockin_config", "打卡配置", ["clockin_id", "name"], [[1, "打卡数"]]),
        ("clockin_data", "打卡数据", ["用户ID", "clockin_id"], [["u1", 1]]),
        ("attendance_corrections", "考勤补正规则", ["序号", "说明"], [["1", "示例"]]),
    ]
    documents: dict[str, SheetDocument] = {}
    for order_index, (sheet_key, title, columns, rows) in enumerate(sheet_specs):
        document = SheetDocument(
            numeric_id=9601 + order_index,
            scope="notes",
            owner_type="course_workbook",
            owner_key=source_owner_key,
            sheet_key=sheet_key,
            title=title,
            owner_user_id=owner.id,
            created_by_user_id=owner.id,
            updated_by_user_id=owner.id,
            document_json={
                "columns": columns,
                "rows": rows,
                "grid_rows": [columns, *rows],
                "data_start_row": 1,
                "field_row_index": 0,
            },
        )
        session.add(document)
        session.flush()
        documents[sheet_key] = document
        session.add(WorkbookSheetLink(
            workbook_id=source_workbook.id,
            sheet_id=document.id,
            order_index=order_index,
        ))
    session.add(ResourceAccessGrant(
        resource_type="workbook",
        resource_id=str(source_workbook.numeric_id),
        subject_key=f"user:{editor.id}",
        subject_type="user",
        subject_user_id=editor.id,
        role="editor",
    ))
    session.add(ResourceAccessGrant(
        resource_type="sheet",
        resource_id=str(documents["attendance"].numeric_id),
        subject_key=f"user:{editor.id}",
        subject_type="user",
        subject_user_id=editor.id,
        role="editor",
    ))
    session.commit()

    cloned = note_sheets_api._clone_attendance_course_template_workbook(
        session,
        source_workbook_id=source_workbook.numeric_id,
        title="修道班13期2阶",
        owner_key="20260920-xiudaoban-13-stage2",
        owner_user_id=owner.id,
    )

    assert cloned is not None
    new_workbook, new_attendance = cloned
    assert int(new_workbook.numeric_id) != int(source_workbook.numeric_id)

    workbook_grants = session.exec(
        select(ResourceAccessGrant)
        .where(ResourceAccessGrant.resource_type == "workbook")
        .where(ResourceAccessGrant.resource_id == str(new_workbook.numeric_id))
    ).all()
    assert {(grant.subject_key, grant.role) for grant in workbook_grants} == {(f"user:{editor.id}", "editor")}

    attendance_grants = session.exec(
        select(ResourceAccessGrant)
        .where(ResourceAccessGrant.resource_type == "sheet")
        .where(ResourceAccessGrant.resource_id == str(new_attendance.numeric_id))
    ).all()
    roles = {grant.subject_key: grant.role for grant in attendance_grants}
    assert roles.get(f"user:{editor.id}") == "editor"
    assert roles.get("anonymous") == "viewer"


def test_attendance_summary_next_month_templates_materialize_local_course_workbook(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-attendance-template-workbook-user")
    template_owner = _create_user(session, username="note-sheet-attendance-template-ru-ru")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    def serial(year: int, month: int, day: int) -> str:
        return str((date(year, month, day) - date(1970, 1, 1)).days + 25569)

    try:
        summary_workbook = WorkbookDocument(
            numeric_id=2,
            title="武陵禅寺网课考勤汇总",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
        )
        source_workbook = WorkbookDocument(
            numeric_id=10,
            title="第41届念住",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
        )
        summary_sheet = SheetDocument(
            numeric_id=4,
            scope="notes",
            owner_type="note_sheet",
            owner_key="4",
            sheet_key="4",
            title="课程",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": [
                    "课程类型",
                    "课程名称",
                    "在线考勤表",
                    "考勤负责人",
                    "返款频次",
                    "课程开始日期",
                    "课程结束日期",
                    "考勤实际完成结点",
                    "报名费",
                    "报名人数",
                    "总报名费",
                ],
                "rows": [
                    [
                        "念住",
                        "第41届念住",
                        {"value": "第41届念住", "link": {"url": "/workbook/10?sheet=54605"}},
                        "如如, 陈坤泽",
                        "每天上午",
                        serial(2026, 6, 1),
                        "=F1+26",
                        "",
                        "620",
                        "1",
                        "=I1*J1",
                    ],
                ],
                "grid_rows": [
                    [
                        "课程类型",
                        "课程名称",
                        "在线考勤表",
                        "考勤负责人",
                        "返款频次",
                        "课程开始日期",
                        "课程结束日期",
                        "考勤实际完成结点",
                        "报名费",
                        "报名人数",
                        "总报名费",
                    ],
                    [
                        "念住",
                        "第41届念住",
                        {"value": "第41届念住", "link": {"url": "/workbook/10?sheet=54605"}},
                        "如如, 陈坤泽",
                        "每天上午",
                        serial(2026, 6, 1),
                        "=F1+26",
                        "",
                        "620",
                        "1",
                        "=I1*J1",
                    ],
                ],
                "data_start_row": 1,
                "field_row_index": 0,
                "cell_meta": {},
            },
        )
        source_attendance = SheetDocument(
            numeric_id=54605,
            scope="notes",
            owner_type="course_workbook",
            owner_key="20260601-nianzhu-41",
            sheet_key="attendance",
            title="考勤表",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": ["学号", "姓名", "打卡数", "05:20~06:20 第01课", "20:00~22:00 觉观同学会", "第01课", "已返款"],
                "rows": [["1", "甲", "", "", "", "", "0"]],
                "header_groups": [[
                    {"label": "", "colspan": 1},
                    {"label": "", "colspan": 1},
                    {"label": "", "colspan": 1},
                    {"label": "6月1日~6月5日", "colspan": 1},
                    {"label": "6月22日", "colspan": 1},
                    {"label": "", "colspan": 1},
                    {"label": "", "colspan": 1},
                ]],
                "grid_rows": [
                    ["", "", "", "6月1日~6月5日", "6月22日", "", ""],
                    ["学号", "姓名", "打卡数", "05:20~06:20 第01课", "20:00~22:00 觉观同学会", "第01课", "已返款"],
                    ["", "", "只统计正课的打卡次数", "", "结营分享+答疑解惑，不做考勤", "", ""],
                    ["1", "甲", "", "", "", "", "0"],
                ],
                "data_start_row": 3,
                "field_row_index": 1,
                "cell_meta": {
                    "0:2": {"style": {"background_color": "#C5E0B4"}},
                    "1:2": {"style": {"background_color": "#E2F0D9", "text_color": "#0000FF"}},
                    "2:2": {"style": {"background_color": "#D8D8D8", "text_color": "#FF0000"}},
                    "0:3": {"style": {"background_color": "#FFE699"}},
                    "1:3": {"style": {"background_color": "#FFF2CC"}},
                    "2:3": {"style": {"background_color": "#D8D8D8"}},
                    "0:4": {"style": {"background_color": "#FFE699"}},
                    "1:4": {"style": {"background_color": "#FFF2CC"}},
                    "2:4": {"style": {"background_color": "#D8D8D8"}},
                },
                "entity_columns": [
                    {"id": "col_student_no", "header": "学号"},
                    {"id": "col_name", "header": "姓名"},
                    {"id": "col_clockin", "header": "打卡数"},
                    {"id": "col_lesson_01", "header": "05:20~06:20 第01课"},
                    {"id": "col_meeting", "header": "20:00~22:00 觉观同学会"},
                    {"id": "col_plain_01", "header": "第01课"},
                    {"id": "col_refunded", "header": "已返款"},
                ],
                "entity_rows": [
                    {"id": "header_group", "kind": "header_group"},
                    {"id": "field", "kind": "field"},
                    {"id": "field_note", "kind": "field_note"},
                    {"id": "row_student_1", "kind": "data"},
                ],
                "entity_cells": {
                    "header_group": {
                        "col_clockin": {"style": {"background_color": "#C5E0B4"}},
                        "col_lesson_01": {"value": "6月1日~6月5日", "style": {"background_color": "#FFE699"}},
                        "col_meeting": {"value": "6月22日", "style": {"background_color": "#FFE699"}},
                    },
                    "field": {
                        "col_clockin": {"style": {"background_color": "#E2F0D9", "text_color": "#0000FF"}},
                        "col_lesson_01": {"value": "05:20~06:20 第01课", "style": {"background_color": "#FFF2CC"}},
                        "col_meeting": {"value": "20:00~22:00 觉观同学会", "style": {"background_color": "#FFF2CC"}},
                    },
                    "field_note": {
                        "col_clockin": {"style": {"background_color": "#D8D8D8", "text_color": "#FF0000"}},
                        "col_lesson_01": {"style": {"background_color": "#D8D8D8"}},
                        "col_meeting": {"value": "结营分享+答疑解惑，不做考勤", "style": {"background_color": "#D8D8D8"}},
                    },
                    "row_student_1": {
                        "col_student_no": {"value": "1"},
                        "col_name": {"value": "甲"},
                        "col_refunded": {"value": "0"},
                    },
                },
                "column_configs": {
                    "05:20~06:20 第01课": {
                        "header_background_color": "#E2F0D9",
                        "note": "视频观看说明",
                    },
                    "打卡数": {
                        "header_background_color": "#FFF2CC",
                        "value_type": "number",
                    },
                },
            },
        )
        source_registration = SheetDocument(
            numeric_id=54606,
            scope="notes",
            owner_type="course_workbook",
            owner_key="20260601-nianzhu-41",
            sheet_key="registration",
            title="报名表",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": ["序号", "姓名"],
                "rows": [["1", "甲"]],
                "grid_rows": [["序号", "姓名"], ["1", "甲"]],
                "data_start_row": 1,
                "field_row_index": 0,
            },
        )
        session.add(summary_workbook)
        session.add(source_workbook)
        session.add(summary_sheet)
        session.add(source_attendance)
        session.add(source_registration)
        session.commit()
        session.refresh(summary_workbook)
        session.refresh(source_workbook)
        session.refresh(summary_sheet)
        session.refresh(source_attendance)
        session.refresh(source_registration)
        session.add(WorkbookSheetLink(workbook_id=summary_workbook.id, sheet_id=summary_sheet.id, order_index=0))
        session.add(WorkbookSheetLink(workbook_id=source_workbook.id, sheet_id=source_attendance.id, order_index=5))
        session.add(WorkbookSheetLink(workbook_id=source_workbook.id, sheet_id=source_registration.id, order_index=10))
        session.add(ResourceAccessGrant(
            resource_type="workbook",
            resource_id=str(source_workbook.numeric_id),
            subject_key=f"user:{template_owner.id}",
            subject_type="user",
            subject_user_id=template_owner.id,
            role="editor",
        ))
        session.add(ResourceAccessGrant(
            resource_type="sheet",
            resource_id=str(source_attendance.numeric_id),
            subject_key=f"user:{template_owner.id}",
            subject_type="user",
            subject_user_id=template_owner.id,
            role="editor",
        ))
        session.add(ResourceAccessGrant(
            resource_type="sheet",
            resource_id=str(source_registration.numeric_id),
            subject_key=f"user:{template_owner.id}",
            subject_type="user",
            subject_user_id=template_owner.id,
            role="viewer",
        ))
        session.commit()

        response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/generate-next-month-templates",
            json={
                "base_version": summary_sheet.version,
                "target_year": 2026,
                "target_month": 7,
                "skip_course_types": ["觉观", "梵呗初阶"],
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert [item["course_name"] for item in payload["generated"]] == ["第42届念住"]
        linked_cell = payload["sheet"]["document_json"]["rows"][0][2]
        assert linked_cell["value"] == "第42届念住"
        assert linked_cell["link"]["url"].startswith("/workbook/")

        workbook_id_text = linked_cell["link"]["url"].split("/workbook/", 1)[1].split("?", 1)[0]
        sheet_id_text = linked_cell["link"]["url"].split("sheet=", 1)[1]
        created_workbook = session.exec(
            select(WorkbookDocument).where(WorkbookDocument.numeric_id == int(workbook_id_text))
        ).one()
        created_attendance = session.exec(
            select(SheetDocument).where(SheetDocument.numeric_id == int(sheet_id_text))
        ).one()
        assert created_workbook.title == "第42届念住"
        assert created_attendance.owner_key == "20260701-nianzhu-42"
        assert created_attendance.sheet_key == "attendance"
        assert created_attendance.document_json["columns"] == ["学号", "姓名", "打卡数", "05:20~06:20 第01课", "20:00~22:00 觉观同学会", "已返款"]
        assert created_attendance.document_json["rows"] == []
        assert created_attendance.document_json["grid_rows"][0][3] == "7月1日~7月5日"
        assert created_attendance.document_json["grid_rows"][0][4] == "7月22日"
        assert created_attendance.document_json["grid_rows"][2][4] == "结营分享+答疑解惑，不做考勤"
        assert created_attendance.document_json["header_groups"][0][3]["label"] == "7月1日~7月5日"
        assert created_attendance.document_json["header_groups"][0][4]["label"] == "7月22日"
        created_cell_meta = created_attendance.document_json.get("cell_meta") or {}
        assert created_cell_meta["0:3"]["style"]["background_color"] == "#C5E0B4"
        assert created_cell_meta["1:3"]["style"]["background_color"] == "#E2F0D9"
        assert created_cell_meta["2:3"]["style"]["background_color"] == "#D8D8D8"
        assert created_cell_meta["0:4"]["style"]["background_color"] == "#FFE699"
        entity_rows = created_attendance.document_json["entity_rows"]
        entity_columns = created_attendance.document_json["entity_columns"]
        entity_cells = created_attendance.document_json["entity_cells"]
        assert [row["kind"] for row in entity_rows] == ["header_group", "field", "field_note"]
        lesson_entity_column = entity_columns[3]["id"]
        meeting_entity_column = entity_columns[4]["id"]
        assert entity_cells["header_group"][lesson_entity_column]["value"] == "7月1日~7月5日"
        assert entity_cells["header_group"][lesson_entity_column]["style"]["background_color"] == "#C5E0B4"
        assert entity_cells["field"][lesson_entity_column]["style"]["background_color"] == "#E2F0D9"
        assert entity_cells["field_note"][lesson_entity_column]["style"]["background_color"] == "#D8D8D8"
        assert entity_cells["header_group"][meeting_entity_column]["value"] == "7月22日"
        assert entity_cells["header_group"][meeting_entity_column]["style"]["background_color"] == "#FFE699"
        assert created_attendance.document_json["column_configs"]["05:20~06:20 第01课"] == {"note": "视频观看说明"}
        assert created_attendance.document_json["column_configs"]["打卡数"] == {"value_type": "number"}
        created_video_config = session.exec(
            select(SheetDocument)
            .where(SheetDocument.owner_key == "20260701-nianzhu-42")
            .where(SheetDocument.sheet_key == "video_config")
        ).one()
        created_clockin_config = session.exec(
            select(SheetDocument)
            .where(SheetDocument.owner_key == "20260701-nianzhu-42")
            .where(SheetDocument.sheet_key == "clockin_config")
        ).one()
        assert created_video_config.document_json["rows"][0][4] == ""
        assert all("同学会" not in str(row[6]) for row in created_video_config.document_json["rows"])
        assert created_clockin_config.document_json["rows"][0][2] == ""
        created_registration = session.exec(
            select(SheetDocument)
            .where(SheetDocument.owner_key == "20260701-nianzhu-42")
            .where(SheetDocument.sheet_key == "registration")
        ).one()
        copied_workbook_grant = session.exec(
            select(ResourceAccessGrant)
            .where(ResourceAccessGrant.resource_type == "workbook")
            .where(ResourceAccessGrant.resource_id == str(created_workbook.numeric_id))
            .where(ResourceAccessGrant.subject_key == f"user:{template_owner.id}")
        ).one()
        copied_attendance_grant = session.exec(
            select(ResourceAccessGrant)
            .where(ResourceAccessGrant.resource_type == "sheet")
            .where(ResourceAccessGrant.resource_id == str(created_attendance.numeric_id))
            .where(ResourceAccessGrant.subject_key == f"user:{template_owner.id}")
        ).one()
        copied_registration_grant = session.exec(
            select(ResourceAccessGrant)
            .where(ResourceAccessGrant.resource_type == "sheet")
            .where(ResourceAccessGrant.resource_id == str(created_registration.numeric_id))
            .where(ResourceAccessGrant.subject_key == f"user:{template_owner.id}")
        ).one()
        assert copied_workbook_grant.role == "editor"
        assert copied_attendance_grant.role == "editor"
        assert copied_registration_grant.role == "viewer"
    finally:
        _clear_user_override()


def test_attendance_summary_existing_next_month_template_can_materialize_workbook(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-attendance-existing-template-workbook-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    def serial(year: int, month: int, day: int) -> str:
        return str((date(year, month, day) - date(1970, 1, 1)).days + 25569)

    try:
        summary_workbook = WorkbookDocument(numeric_id=2, title="武陵禅寺网课考勤汇总", owner_user_id=user.id)
        source_workbook = WorkbookDocument(numeric_id=10, title="第41届念住", owner_user_id=user.id)
        summary_sheet = SheetDocument(
            numeric_id=4,
            scope="notes",
            owner_type="note_sheet",
            owner_key="4",
            sheet_key="4",
            title="课程",
            owner_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": ["课程类型", "课程名称", "在线考勤表", "考勤负责人", "课程开始日期", "课程结束日期"],
                "rows": [
                    ["念住", "第42届念住", "第42届念住", "如如, 陈坤泽", serial(2026, 7, 1), "=E1+26"],
                    [
                        "念住",
                        "第41届念住",
                        {"value": "第41届念住", "link": {"url": "/workbook/10?sheet=54605"}},
                        "如如, 陈坤泽",
                        serial(2026, 6, 1),
                        "=E2+26",
                    ],
                ],
                "grid_rows": [
                    ["课程类型", "课程名称", "在线考勤表", "考勤负责人", "课程开始日期", "课程结束日期"],
                    ["念住", "第42届念住", "第42届念住", "如如, 陈坤泽", serial(2026, 7, 1), "=E1+26"],
                    [
                        "念住",
                        "第41届念住",
                        {"value": "第41届念住", "link": {"url": "/workbook/10?sheet=54605"}},
                        "如如, 陈坤泽",
                        serial(2026, 6, 1),
                        "=E2+26",
                    ],
                ],
                "data_start_row": 1,
                "field_row_index": 0,
            },
        )
        source_attendance = SheetDocument(
            numeric_id=54605,
            scope="notes",
            owner_type="course_workbook",
            owner_key="20260601-nianzhu-41",
            sheet_key="attendance",
            title="考勤表",
            owner_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": ["学号", "姓名", "打卡数", "05:20~06:20 第01课"],
                "rows": [["1", "甲"]],
                "grid_rows": [
                    ["", "", "", "6月1日~6月5日"],
                    [
                        "学号",
                        "姓名",
                        {"value": "打卡数", "link": {"url": "https://example.com/june-clockin"}},
                        {"value": "05:20~06:20 第01课", "link": {"url": "https://example.com/june-lesson"}},
                    ],
                    ["", "", "", ""],
                    ["1", "甲", "", ""],
                ],
                "data_start_row": 3,
                "field_row_index": 1,
            },
        )
        source_video_config = SheetDocument(
            numeric_id=54618,
            scope="notes",
            owner_type="course_workbook",
            owner_key="20260601-nianzhu-41",
            sheet_key="video_config",
            title="视频配置",
            owner_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": ["lesson_id", "start_date", "end_date", "next_update", "lesson_id2", "shop_id", "lesson_name", "video_duration"],
                "rows": [[1, "", "", "", "l_june_01", 1, "第01课", 3600]],
                "grid_rows": [
                    ["lesson_id", "start_date", "end_date", "next_update", "lesson_id2", "shop_id", "lesson_name", "video_duration"],
                    [1, "", "", "", "l_june_01", 1, "第01课", 3600],
                ],
                "data_start_row": 1,
                "field_row_index": 0,
            },
        )
        source_clockin_config = SheetDocument(
            numeric_id=54620,
            scope="notes",
            owner_type="course_workbook",
            owner_key="20260601-nianzhu-41",
            sheet_key="clockin_config",
            title="打卡配置",
            owner_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": ["clockin_id", "name", "url", "start_date", "end_date", "days", "clockin_user_num", "total_user_num"],
                "rows": [[1, "打卡数", "https://example.com/june-clockin", "", "", "", "", ""]],
                "grid_rows": [
                    ["clockin_id", "name", "url", "start_date", "end_date", "days", "clockin_user_num", "total_user_num"],
                    [1, "打卡数", "https://example.com/june-clockin", "", "", "", "", ""],
                ],
                "data_start_row": 1,
                "field_row_index": 0,
            },
        )
        session.add(summary_workbook)
        session.add(source_workbook)
        session.add(summary_sheet)
        session.add(source_attendance)
        session.add(source_video_config)
        session.add(source_clockin_config)
        session.commit()
        session.refresh(summary_workbook)
        session.refresh(source_workbook)
        session.refresh(summary_sheet)
        session.refresh(source_attendance)
        session.refresh(source_video_config)
        session.refresh(source_clockin_config)
        session.add(WorkbookSheetLink(workbook_id=summary_workbook.id, sheet_id=summary_sheet.id, order_index=0))
        session.add(WorkbookSheetLink(workbook_id=source_workbook.id, sheet_id=source_attendance.id, order_index=5))
        session.add(WorkbookSheetLink(workbook_id=source_workbook.id, sheet_id=source_video_config.id, order_index=15))
        session.add(WorkbookSheetLink(workbook_id=source_workbook.id, sheet_id=source_clockin_config.id, order_index=35))
        session.commit()

        response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/generate-next-month-templates",
            json={
                "base_version": summary_sheet.version,
                "target_year": 2026,
                "target_month": 7,
                "skip_course_types": ["觉观", "梵呗初阶"],
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["generated"] == []
        assert payload["sheet"]["document_json"]["rows"][0][2]["value"] == "第42届念住"
        link_url = payload["sheet"]["document_json"]["rows"][0][2]["link"]["url"]
        assert link_url.startswith("/workbook/")
        sheet_id = int(link_url.split("sheet=", 1)[1])
        created_attendance = session.exec(select(SheetDocument).where(SheetDocument.numeric_id == sheet_id)).one()
        assert created_attendance.owner_key == "20260701-nianzhu-42"
        assert created_attendance.document_json["rows"] == []
        assert created_attendance.document_json["grid_rows"][1][2] == "打卡数"
        assert created_attendance.document_json["grid_rows"][1][3] == "05:20~06:20 第01课"
        created_video_config = session.exec(
            select(SheetDocument)
            .where(SheetDocument.owner_key == "20260701-nianzhu-42")
            .where(SheetDocument.sheet_key == "video_config")
        ).one()
        created_clockin_config = session.exec(
            select(SheetDocument)
            .where(SheetDocument.owner_key == "20260701-nianzhu-42")
            .where(SheetDocument.sheet_key == "clockin_config")
        ).one()
        assert len(created_video_config.document_json["rows"]) == 1
        assert created_video_config.document_json["rows"][0][4] == ""
        assert created_video_config.document_json["rows"][0][6] == "05:20~06:20 第01课"
        assert len(created_clockin_config.document_json["rows"]) == 1
        assert created_clockin_config.document_json["rows"][0][1] == "打卡数"
        assert created_clockin_config.document_json["rows"][0][2] == ""
    finally:
        _clear_user_override()


def test_attendance_course_template_uses_column_binding_fallback(client, session):
    user = _create_user(session, username="note-sheet-attendance-binding-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    def serial(year: int, month: int, day: int) -> str:
        return str((date(year, month, day) - date(1970, 1, 1)).days + 25569)

    try:
        workbook = WorkbookDocument(
            numeric_id=2,
            title="武陵禅寺网课考勤汇总",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
        )
        sheet = SheetDocument(
            numeric_id=4,
            scope="notes",
            owner_type="note_sheet",
            owner_key="4",
            sheet_key="4",
            title="课程",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": [
                    "类型别名",
                    "名称别名",
                    "考勤链接别名",
                    "负责人",
                    "备注",
                    "返款频次",
                    "开始日期别名",
                    "结束日期别名",
                    "完成日期别名",
                    "报名费",
                    "人数别名",
                    "总报名费",
                ],
                "rows": [
                    [
                        "禅宗二阶",
                        "禅宗9期二阶",
                        "20251026禅宗9期二阶",
                        "陈坤泽, 王颖",
                        "",
                        "周日开课",
                        serial(2025, 10, 26),
                        serial(2025, 12, 28),
                        "",
                        "910",
                        "29",
                        "=J1*K1",
                    ],
                ],
            },
        )
        session.add(workbook)
        session.add(sheet)
        session.commit()
        session.refresh(workbook)
        session.refresh(sheet)
        session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
        session.commit()

        response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/generate-course-template",
            json={"row_index": 0, "target_date": "2026-05-03"},
        )
        assert response.status_code == 200
        rows = response.json()["sheet"]["document_json"]["rows"]
        assert rows[0][0:12] == [
            "禅宗二阶",
            "禅宗10期二阶",
            "20260503禅宗10期二阶",
            "陈坤泽, 王颖",
            "",
            "周日开课",
            serial(2026, 5, 3),
            serial(2026, 7, 5),
            "",
            "910",
            "",
            "=J1*K1",
        ]
    finally:
        _clear_user_override()


def test_attendance_summary_set_completed_moves_row_to_completion_boundary(client, session):
    user = _create_user(session, username="note-sheet-attendance-complete-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    def serial(year: int, month: int, day: int) -> str:
        return str((date(year, month, day) - date(1970, 1, 1)).days + 25569)

    try:
        workbook = WorkbookDocument(
            numeric_id=2,
            title="武陵禅寺网课考勤汇总",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
        )
        sheet = SheetDocument(
            numeric_id=4,
            scope="notes",
            owner_type="note_sheet",
            owner_key="4",
            sheet_key="4",
            title="课程",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": [
                    "课程类型",
                    "课程名称",
                    "在线考勤表",
                    "考勤负责人",
                    "备注",
                    "返款频次",
                    "课程开始日期",
                    "课程结束日期",
                    "考勤实际完成结点",
                    "报名费",
                    "报名人数",
                    "总报名费",
                ],
                "rows": [
                    ["念住", "第40届念住", "20260501第40届念住", "", "", "", serial(2026, 5, 1), "=G1+26", "", "620", "7", "=J1*K1"],
                    [
                        "觉观",
                        "第46届觉观",
                        {"value": "20260501第46届觉观", "link": {"url": "https://example.com/jueguan"}},
                        "",
                        "",
                        "",
                        serial(2026, 5, 1),
                        "=G2+24",
                        "",
                        "499",
                        "54",
                        "=J2*K2",
                    ],
                    [
                        "梵呗初阶",
                        "梵呗初阶",
                        {"value": "20260501梵呗初阶", "link": {"url": "https://example.com/fanbei"}},
                        "",
                        "",
                        "",
                        serial(2026, 5, 1),
                        serial(2026, 5, 16),
                        "",
                        "550",
                        "3",
                        "=J3*K3",
                    ],
                    ["旧完结", "旧完结", "20260401旧完结", "", "", "", serial(2026, 4, 1), serial(2026, 4, 20), serial(2026, 4, 20), "1", "1", "=J4*K4"],
                ],
                "cell_meta": {},
            },
        )
        session.add(workbook)
        session.add(sheet)
        session.commit()
        session.refresh(workbook)
        session.refresh(sheet)
        session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
        session.commit()
        initial_version = sheet.version

        stale_response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/set-completed",
            json={"base_version": initial_version + 1, "row_index": 1, "completion_date": "2026-04-30"},
        )
        assert stale_response.status_code == 409

        response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/set-completed",
            json={"base_version": initial_version, "row_index": 1, "completion_date": "2026-04-30"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["row_index"] == 2
        rows = payload["sheet"]["document_json"]["rows"]
        assert [row[0] for row in rows] == ["念住", "梵呗初阶", "觉观", "旧完结"]
        assert rows[1][11] == "=J2*K2"
        assert rows[2][7] == "=G3+24"
        assert rows[2][8] == serial(2026, 4, 30)
        assert rows[2][11] == "=J3*K3"
        assert payload["sheet"]["document_json"]["rows"][2][2]["link"]["url"] == "https://example.com/jueguan"
        assert payload["sheet"]["document_json"]["rows"][1][2]["link"]["url"] == "https://example.com/fanbei"
        assert not any(
            "link" in entry
            for entry in payload["sheet"]["document_json"].get("cell_meta", {}).values()
            if isinstance(entry, dict)
        )
    finally:
        _clear_user_override()


def test_attendance_summary_generates_course_script_from_nearest_local_template(
    client,
    session,
    tmp_path,
    monkeypatch,
):
    user = _create_user(session, username="note-sheet-attendance-script-user")
    _override_user(user)

    def serial(year: int, month: int, day: int) -> str:
        return str((date(year, month, day) - date(1970, 1, 1)).days + 25569)

    courses_dir = tmp_path / "courses"
    completed_dir = courses_dir / "已完结"
    completed_dir.mkdir(parents=True)
    monkeypatch.setattr(note_sheets_api, "ATTENDANCE_COURSE_SCRIPT_DIR", courses_dir)
    completed_source = completed_dir / "d260401第39届念住.py"
    completed_zen_source = completed_dir / "d251130禅宗7期4点5阶.py"
    completed_source.write_text(
        "\n".join([
            "from xlsln.kq5034.courses.kqcourse import *",
            "",
            "",
            "class 考勤课程(KqCourse):",
            "",
            "    def __init__(self):",
            "        super().__init__(1,",
            "                         XlPath(__file__).stem,",
            "                         'oldKdocsToken',",
            "                         'V2-source-script',",
            "                         7,",
            "                         课程商品名='第39届念住禅法（初阶）【中心教室】')",
            "",
        ]),
        encoding="utf-8",
    )
    completed_zen_source.write_text("# zen source\n", encoding="utf-8")

    try:
        workbook = WorkbookDocument(
            numeric_id=2,
            title="武陵禅寺网课考勤汇总",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
        )
        sheet = SheetDocument(
            numeric_id=4,
            scope="notes",
            owner_type="note_sheet",
            owner_key="4",
            sheet_key="4",
            title="课程",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": [
                    "课程类型",
                    "课程名称",
                    "在线考勤表",
                    "考勤负责人",
                    "备注",
                    "返款频次",
                    "课程开始日期",
                    "课程结束日期",
                    "考勤实际完成结点",
                    "报名费",
                    "报名人数",
                    "总报名费",
                ],
                "rows": [
                    [
                        "念住",
                        "第39届念住",
                        {"value": "20260401第39届念住", "link": {"url": "https://www.kdocs.cn/l/existingToken"}},
                        "",
                        "",
                        "",
                        serial(2026, 4, 1),
                        "=G1+26",
                        "",
                        "620",
                        "7",
                        "=J1*K1",
                    ],
                    [
                        "念住",
                        "第40届念住",
                        {"value": "20260501第40届念住", "link": {"url": "https://www.kdocs.cn/l/newKdocsToken"}},
                        "",
                        "",
                        "",
                        serial(2026, 5, 1),
                        "=G2+26",
                        "",
                        "620",
                        "",
                        "=J2*K2",
                    ],
                    [
                        "禅宗4.5阶",
                        "禅宗8期4.5阶",
                        {"value": "20260503禅宗8期4.5阶.xlsx", "link": {"url": "https://www.kdocs.cn/l/newZenToken"}},
                        "",
                        "",
                        "",
                        serial(2026, 5, 3),
                        serial(2026, 7, 5),
                        "",
                        "1030",
                        "",
                        "=J3*K3",
                    ],
                ],
                "cell_meta": {},
            },
        )
        session.add(workbook)
        session.add(sheet)
        session.commit()
        session.refresh(workbook)
        session.refresh(sheet)
        session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
        session.commit()

        status_response = client.get("/api/note-sheets/sheets/4/attendance-summary/course-script-statuses")
        assert status_response.status_code == 200
        statuses = {item["row_index"]: item for item in status_response.json()["statuses"]}
        assert statuses[0]["exists"] is True
        assert statuses[0]["target_filename"] == "d260401第39届念住.py"
        assert statuses[1]["can_generate"] is True
        assert statuses[1]["target_filename"] == "d260501第40届念住.py"
        assert statuses[2]["can_generate"] is True
        assert statuses[2]["target_filename"] == "d260503禅宗8期4点5阶.py"

        generate_response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/generate-course-script",
            json={"row_index": 1},
        )
        assert generate_response.status_code == 200
        payload = generate_response.json()
        assert payload["source_filename"] == "d260401第39届念住.py"
        assert payload["status"]["target_filename"] == "d260501第40届念住.py"

        created_file = courses_dir / "d260501第40届念住.py"
        assert created_file.exists()
        created_text = created_file.read_text(encoding="utf-8")
        assert "'newKdocsToken'" in created_text
        assert "oldKdocsToken" not in created_text
        assert "课程商品名='第40届念住禅法（初阶）【中心教室】'" in created_text
        assert "课程商品名='第39届念住禅法（初阶）【中心教室】'" not in created_text
        assert "XlPath(__file__).stem" in created_text

        duplicate_response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/generate-course-script",
            json={"row_index": 1},
        )
        assert duplicate_response.status_code == 409
    finally:
        _clear_user_override()


def test_attendance_summary_organizes_course_scripts_by_completion(
    client,
    session,
    tmp_path,
    monkeypatch,
):
    user = _create_user(session, username="note-sheet-attendance-script-organize-user")
    _override_user(user)

    def serial(year: int, month: int, day: int) -> str:
        return str((date(year, month, day) - date(1970, 1, 1)).days + 25569)

    courses_dir = tmp_path / "courses"
    completed_dir = courses_dir / "已完结"
    completed_dir.mkdir(parents=True)
    monkeypatch.setattr(note_sheets_api, "ATTENDANCE_COURSE_SCRIPT_DIR", courses_dir)

    active_completed = courses_dir / "d260401第39届念住.py"
    completed_active = completed_dir / "d260401第45届觉观.py"
    active_completed.write_text("# should move to completed\n", encoding="utf-8")
    completed_active.write_text("# should move to active\n", encoding="utf-8")

    try:
        workbook = WorkbookDocument(
            numeric_id=2,
            title="武陵禅寺网课考勤汇总",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
        )
        sheet = SheetDocument(
            numeric_id=4,
            scope="notes",
            owner_type="note_sheet",
            owner_key="4",
            sheet_key="4",
            title="课程",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": [
                    "课程类型",
                    "课程名称",
                    "在线考勤表",
                    "考勤负责人",
                    "备注",
                    "返款频次",
                    "课程开始日期",
                    "课程结束日期",
                    "考勤实际完成结点",
                    "报名费",
                    "报名人数",
                    "总报名费",
                ],
                "rows": [
                    [
                        "念住",
                        "第39届念住",
                        {"value": "20260401第39届念住", "link": {"url": "https://www.kdocs.cn/l/tokenDone"}},
                        "",
                        "",
                        "",
                        serial(2026, 4, 1),
                        "=G1+26",
                        serial(2026, 4, 30),
                        "620",
                        "7",
                        "=J1*K1",
                    ],
                    [
                        "觉观",
                        "第45届觉观",
                        {"value": "20260401第45届觉观", "link": {"url": "https://www.kdocs.cn/l/tokenActive"}},
                        "",
                        "",
                        "",
                        serial(2026, 4, 1),
                        "=G2+24",
                        "",
                        "499",
                        "54",
                        "=J2*K2",
                    ],
                    [
                        "念住",
                        "第40届念住",
                        {"value": "20260501第40届念住", "link": {"url": "https://www.kdocs.cn/l/tokenMissing"}},
                        "",
                        "",
                        "",
                        serial(2026, 5, 1),
                        "=G3+26",
                        "",
                        "620",
                        "",
                        "=J3*K3",
                    ],
                ],
                "cell_meta": {},
            },
        )
        session.add(workbook)
        session.add(sheet)
        session.commit()
        session.refresh(workbook)
        session.refresh(sheet)
        session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
        session.commit()

        response = client.post("/api/note-sheets/sheets/4/attendance-summary/organize-course-scripts")
        assert response.status_code == 200
        payload = response.json()
        moved = {item["target_filename"]: item for item in payload["moved"]}
        skipped = {item["target_filename"]: item for item in payload["skipped"]}

        assert set(moved) == {"d260401第39届念住.py", "d260401第45届觉观.py"}
        assert moved["d260401第39届念住.py"]["completed"] is True
        assert moved["d260401第45届觉观.py"]["completed"] is False
        assert (completed_dir / "d260401第39届念住.py").exists()
        assert not active_completed.exists()
        assert (courses_dir / "d260401第45届觉观.py").exists()
        assert not completed_active.exists()
        assert skipped["d260501第40届念住.py"]["reason"] == "脚本不存在"
    finally:
        _clear_user_override()


def test_attendance_summary_updates_link_count_fields(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-attendance-link-count-user")
    _override_user(user)

    def serial(year: int, month: int, day: int) -> str:
        return str((date(year, month, day) - date(1970, 1, 1)).days + 25569)

    def fake_query_link_count(*_args, field_key: str, **_kwargs):
        if field_key == "lesson_links":
            return 21, 21
        return 4, 3

    monkeypatch.setattr(note_sheets_api, "_attendance_config_link_count", fake_query_link_count)

    try:
        workbook = WorkbookDocument(
            numeric_id=2,
            title="武陵禅寺网课考勤汇总",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
        )
        sheet = SheetDocument(
            numeric_id=4,
            scope="notes",
            owner_type="note_sheet",
            owner_key="4",
            sheet_key="4",
            title="课程",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": [
                    "课程类型",
                    "课程名称",
                    "在线考勤表",
                    "考勤负责人",
                    "备注",
                    "返款频次",
                    "课程开始日期",
                    "课程结束日期",
                    "考勤实际完成结点",
                    "报名费",
                    "报名人数",
                    "总报名费",
                ],
                "rows": [
                    [
                        "念住",
                        "第39届念住",
                        {"value": "20260401第39届念住", "link": {"url": "https://www.kdocs.cn/l/token"}},
                        "",
                        "",
                        "",
                        serial(2026, 4, 1),
                        "=G1+26",
                        "",
                        "620",
                        "7",
                        "=J1*K1",
                    ],
                ],
                "header_groups": [[{"label": "课程基本信息", "colspan": 5}, {"label": "时间节点", "colspan": 4}, {"label": "促学金情况", "colspan": 3}]],
                "cell_meta": {
                    "0:11": {"style": {"text_color": "#ff0000"}},
                },
                "column_widths": [100] * 12,
            },
        )
        session.add(workbook)
        session.add(sheet)
        session.commit()
        session.refresh(workbook)
        session.refresh(sheet)
        session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
        session.commit()
        initial_version = sheet.version

        stale_response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/update-link-counts",
            json={
                "base_version": initial_version + 1,
                "field_key": "lesson_links",
            },
        )
        assert stale_response.status_code == 409

        lesson_response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/update-link-counts",
            json={
                "base_version": initial_version,
                "field_key": "lesson_links",
            },
        )
        assert lesson_response.status_code == 200
        lesson_payload = lesson_response.json()
        assert lesson_payload["updated"][0]["lookup_name"] == "d260401第39届念住"
        assert lesson_payload["updated"][0]["value"] == "21"
        lesson_document = lesson_payload["sheet"]["document_json"]
        assert lesson_document["columns"][:7] == [
            "课程类型",
            "课程名称",
            "在线考勤表",
            "考勤负责人",
            "课次链接",
            "打卡链接",
            "备注",
        ]
        assert lesson_document["rows"][0][4] == "21"
        assert lesson_document["rows"][0][13] == "=L1*M1"
        assert lesson_document["cell_meta"]["0:13"]["style"]["text_color"] == "#ff0000"
        assert lesson_document["header_groups"][0][0]["colspan"] == 7

        clockin_response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/update-link-counts",
            json={
                "base_version": lesson_payload["sheet"]["version"],
                "field_key": "clockin_links",
            },
        )
        assert clockin_response.status_code == 200
        clockin_payload = clockin_response.json()
        assert clockin_payload["updated"][0]["value"] == "3/4"
        assert clockin_payload["sheet"]["document_json"]["rows"][0][5] == "3/4"
    finally:
        _clear_user_override()


def test_attendance_summary_active_order_keeps_completed_archive_stable():
    columns = ["课程类型", "课程名称", "考勤实际完成结点"]
    document = {
        "columns": columns,
        "rows": [
            ["念住", "念住", ""],
            ["修道班", "修道班11期3阶", ""],
            ["觉观", "觉观", ""],
            ["梵呗初阶", "梵呗", ""],
            ["念住闯关", "闯关", ""],
            ["修道班", "修道班7期5阶", ""],
            ["禅宗四阶", "修道班9,10期4阶", ""],
            ["已完结A", "新归档", "2026-08-30"],
            ["已完结B", "旧归档", "2026-08-01"],
        ],
        "row_ids": [f"row-{index}" for index in range(9)],
        "entity_rows": [{"id": f"entity-{index}"} for index in range(9)],
        "cell_meta": {"0:1": {"style": {"text_color": "#ff0000"}}},
    }

    ordered = note_sheets_api._order_active_attendance_summary_rows(document)

    assert [row[1] for row in ordered["rows"]] == [
        "闯关",
        "觉观",
        "念住",
        "梵呗",
        "修道班7期5阶",
        "修道班9,10期4阶",
        "修道班11期3阶",
        "新归档",
        "旧归档",
    ]
    assert ordered["rows"][7:] == document["rows"][7:]
    assert ordered["row_ids"][7:] == document["row_ids"][7:]
    assert ordered["entity_rows"][7:] == document["entity_rows"][7:]
    assert ordered["cell_meta"]["2:1"] == document["cell_meta"]["0:1"]
    assert note_sheets_api._order_active_attendance_summary_rows(ordered) == ordered


def test_attendance_summary_active_zen_rows_order_by_period_then_stage():
    columns = ["课程类型", "课程名称", "在线考勤表", "考勤实际完成结点"]
    document = {
        "columns": columns,
        "rows": [
            ["禅宗一阶", "禅宗14期一阶", "修道班14期1阶", ""],
            ["禅宗四阶", "修道班11期4阶", "修道班11期4阶", ""],
            ["觉观", "第51届觉观", "第51届觉观", ""],
            ["禅宗三阶", "修道班12期3阶", "修道班12期3阶", ""],
            ["8期5阶", "修道班8期5阶", "修道班8期5阶", ""],
            ["禅宗三阶", "修道班11期3阶", "修道班11期3阶", ""],
            ["7期5阶", "修道班7期5阶", "修道班7期5阶", ""],
            ["禅宗三阶", "修道班10期3阶", "修道班10期3阶", "46319"],
        ],
    }

    ordered = note_sheets_api._order_active_attendance_summary_rows(document)

    assert [row[2] for row in ordered["rows"]] == [
        "第51届觉观",
        "修道班7期5阶",
        "修道班8期5阶",
        "修道班11期3阶",
        "修道班11期4阶",
        "修道班12期3阶",
        "修道班14期1阶",
        "修道班10期3阶",
    ]
    assert note_sheets_api._order_active_attendance_summary_rows(ordered) == ordered


def test_registration_user_id_detection_ignores_unparticipated_video_rows_and_promotes_active_name_match(monkeypatch):
    progress = note_sheets_api._collect_registration_course_user_progress(
        {
            "columns": ["user_id2", "nickname", "study_state", "progress", "cum_seconds"],
            "rows": [
                ["u_pending", "手机尾号5195用户", "未参与", 0, 0],
                ["u_active", "中和", "已完成", 100, 1800],
            ],
        },
        {
            "columns": ["user_id2", "nickname"],
            "rows": [["u_active", "中和"]],
        },
    )
    monkeypatch.setattr(registration_detection, "_query_registration_detection_user_ids_by_phone", lambda phone: [])
    monkeypatch.setattr(
        registration_detection,
        "_query_registration_detection_user_ids_by_names",
        lambda names: ["u_active"],
    )

    assert "u_pending" not in progress
    assert progress["u_active"]["video_count"] == 1
    assert progress["u_active"]["clockin_count"] == 1
    candidates = note_sheets_api._build_registration_user_id_detection_candidates(
        {
            "姓名": "朱亚红",
            "微信昵称": "中和",
            "手机号": "13851385195",
        },
        progress,
    )
    assert [(item.user_id, item.confidence) for item in candidates] == [("u_active", "high")]
    assert "主数据姓名/昵称命中" in candidates[0].evidence


def test_attendance_link_count_reads_course_workbook_config_sheets(session):
    owner = _create_user(session, username="attendance-config-link-count-user")
    workbook = WorkbookDocument(
        numeric_id=20,
        title="第49届觉观",
        owner_user_id=owner.id,
    )
    attendance = SheetDocument(
        numeric_id=21,
        scope="notes",
        owner_type="course_workbook",
        owner_key="20260801-jueguan-49",
        sheet_key="attendance",
        title="考勤表",
        owner_user_id=owner.id,
        document_json={"columns": ["姓名"], "rows": []},
    )
    video_config = SheetDocument(
        numeric_id=22,
        scope="notes",
        owner_type="course_workbook",
        owner_key="20260801-jueguan-49",
        sheet_key="video_config",
        title="视频配置",
        owner_user_id=owner.id,
        document_json={
            "columns": ["lesson_id", "lesson_name", "lesson_id2"],
            "rows": [
                [1, "第01课", "lesson-1"],
                [2, "第02课", ""],
                [3, "第03课", "lesson-3"],
                ["", "", ""],
            ],
        },
    )
    clockin_config = SheetDocument(
        numeric_id=23,
        scope="notes",
        owner_type="course_workbook",
        owner_key="20260801-jueguan-49",
        sheet_key="clockin_config",
        title="打卡配置",
        owner_user_id=owner.id,
        document_json={
            "columns": ["clockin_id", "name", "url"],
            "rows": [
                [1, "每日打卡", "https://example.com/clockin"],
                [2, "补充打卡", ""],
            ],
        },
    )
    session.add(workbook)
    session.add(attendance)
    session.add(video_config)
    session.add(clockin_config)
    session.commit()
    for order_index, sheet in enumerate((attendance, video_config, clockin_config), start=1):
        session.add(WorkbookSheetLink(
            workbook_id=workbook.id,
            sheet_id=sheet.id,
            order_index=order_index * 10,
        ))
    session.commit()

    columns = ["课程名称", "在线考勤表"]
    row = [
        "第49届觉观",
        {"value": "第49届觉观", "link": {"url": "/workbook/20?sheet=21"}},
    ]
    document = {"columns": columns, "rows": [row]}

    assert note_sheets_api._attendance_config_link_count(
        session,
        document,
        row=row,
        row_index=0,
        columns=columns,
        field_key="lesson_links",
    ) == (3, 2)
    assert note_sheets_api._attendance_config_link_count(
        session,
        document,
        row=row,
        row_index=0,
        columns=columns,
        field_key="clockin_links",
    ) == (2, 1)


def _retired_attendance_summary_link_count_repairs_nianzhu_jueguan_with_remote_step1(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-attendance-link-count-remote-user")
    _override_user(user)

    def serial(year: int, month: int, day: int) -> str:
        return str((date(year, month, day) - date(1970, 1, 1)).days + 25569)

    query_results = [(0, 0), (21, 21)]
    remote_calls: list[dict[str, object]] = []

    def fake_query_link_count(*_args, field_key: str, **_kwargs):
        assert field_key == "lesson_links"
        return query_results.pop(0)

    class FakeRemoteEntry:
        entry_id = "mi15-entry"
        name = "codepc_mi15"
        device_id = "mi15-device"
        mode = "remote"
        server_url = "http://192.168.31.15:8000"
        token = "token"

    def fake_step_runner_device(*args, **kwargs):
        return FakeRemoteEntry()

    def fake_remote_post(entry, *, path: str, payload: dict, timeout: int):
        remote_calls.append({"entry": entry, "path": path, "payload": payload, "timeout": timeout})
        return {"lesson_update_count": 21, "clockin_update_count": 0}

    monkeypatch.setattr(note_sheets_api, "_attendance_config_link_count", fake_query_link_count)
    monkeypatch.setattr(note_sheets_api, "get_attendance_course_data_step_runner_device", fake_step_runner_device)
    monkeypatch.setattr(note_sheets_api, "_post_remote_attendance_device_json", fake_remote_post)

    try:
        workbook = WorkbookDocument(numeric_id=2, title="武陵禅寺网课考勤汇总", owner_user_id=user.id)
        sheet = SheetDocument(
            numeric_id=4,
            scope="notes",
            owner_type="note_sheet",
            owner_key="4",
            sheet_key="4",
            title="课程",
            owner_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": [
                    "课程类型",
                    "课程名称",
                    "在线考勤表",
                    "考勤负责人",
                    "备注",
                    "返款频次",
                    "课程开始日期",
                    "课程结束日期",
                    "考勤实际完成结点",
                    "报名费",
                    "报名人数",
                    "总报名费",
                ],
                "rows": [
                    [
                        "觉观",
                        "第48届觉观",
                        "第48届觉观",
                        "",
                        "",
                        "",
                        serial(2026, 7, 1),
                        "=G1+24",
                        "",
                        "499",
                        "",
                        "=J1*K1",
                    ],
                ],
                "cell_meta": {},
            },
        )
        session.add(workbook)
        session.add(sheet)
        session.commit()
        session.refresh(workbook)
        session.refresh(sheet)
        session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
        session.commit()

        response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/update-link-counts",
            json={"base_version": sheet.version, "field_key": "lesson_links"},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["updated"][0]["remote_repair_attempted"] is True
        assert payload["updated"][0]["value"] == "21"
        assert payload["sheet"]["document_json"]["rows"][0][4] == "21"
        assert remote_calls == [
            {
                "entry": remote_calls[0]["entry"],
                "path": "/api/device-control/attendance/nianzhu/step1",
                "payload": {
                    "course_name": "d260701第48届觉观",
                    "shop_id": 1,
                    "update_lessons": True,
                    "update_clockins": False,
                    "clockin_pattern": "",
                    "dynamic_clockin_plugin": "",
                    "close_browser": True,
                },
                "timeout": 1200,
            }
        ]
    finally:
        _clear_user_override()


def _retired_attendance_summary_link_count_keeps_existing_value_when_remote_repair_fails(client, session, monkeypatch):
    user = _create_user(session, username="note-sheet-attendance-link-count-remote-fail-user")
    _override_user(user)

    def serial(year: int, month: int, day: int) -> str:
        return str((date(year, month, day) - date(1970, 1, 1)).days + 25569)

    monkeypatch.setattr(
        note_sheets_api,
        "_attendance_config_link_count",
        lambda *_args, **_kwargs: (0, 0),
    )

    class FakeRemoteEntry:
        entry_id = "mi15-entry"
        name = "codepc_mi15"
        device_id = "mi15-device"
        mode = "remote"
        server_url = "http://192.168.31.15:8000"
        token = "token"

    monkeypatch.setattr(note_sheets_api, "get_attendance_course_data_step_runner_device", lambda *args, **kwargs: FakeRemoteEntry())

    def fake_remote_post(*args, **kwargs):
        raise RuntimeError("mi15 offline")

    monkeypatch.setattr(note_sheets_api, "_post_remote_attendance_device_json", fake_remote_post)

    try:
        workbook = WorkbookDocument(numeric_id=2, title="武陵禅寺网课考勤汇总", owner_user_id=user.id)
        sheet = SheetDocument(
            numeric_id=4,
            scope="notes",
            owner_type="note_sheet",
            owner_key="4",
            sheet_key="4",
            title="课程",
            owner_user_id=user.id,
            document_json={
                "schema_version": 1,
                "columns": [
                    "课程类型",
                    "课程名称",
                    "在线考勤表",
                    "考勤负责人",
                    "课次链接",
                    "打卡链接",
                    "备注",
                    "返款频次",
                    "课程开始日期",
                    "课程结束日期",
                    "考勤实际完成结点",
                    "报名费",
                    "报名人数",
                    "总报名费",
                ],
                "rows": [
                    [
                        "念住",
                        "第42届念住",
                        "第42届念住",
                        "",
                        "21",
                        "1",
                        "",
                        "",
                        serial(2026, 7, 1),
                        "=I1+26",
                        "",
                        "620",
                        "",
                        "=L1*M1",
                    ],
                ],
                "cell_meta": {},
            },
        )
        session.add(workbook)
        session.add(sheet)
        session.commit()
        session.refresh(workbook)
        session.refresh(sheet)
        session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
        session.commit()

        response = client.post(
            "/api/note-sheets/sheets/4/attendance-summary/update-link-counts",
            json={"base_version": sheet.version, "field_key": "lesson_links"},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["updated"] == []
        assert payload["skipped"][0]["remote_repair_attempted"] is True
        assert payload["skipped"][0]["reason"] == "远程补抓失败，已保留原链接数"
        assert payload["sheet"]["document_json"]["rows"][0][4] == "21"
    finally:
        _clear_user_override()


def test_workbook_save_as_template_and_duplicate(client, session):
    user = _create_user(session, username="note-sheet-save-as-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "原工作簿"})
        assert workbook_response.status_code == 200
        workbook_id = workbook_response.json()["id"]

        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": ["姓名", "手机号"],
                    "rows": [["时秋菊", "15641363033"]],
                    "column_configs": {"手机号": {"note": "保留原始手机号", "hidden": True}},
                },
            },
        )
        assert create_sheet_response.status_code == 200
        source_sheet = create_sheet_response.json()

        template_response = client.post(
            f"/api/note-sheets/workbooks/{workbook_id}/save-as",
            json={"mode": "template", "title": "原工作簿 模版"},
        )
        assert template_response.status_code == 200
        template_workbook = template_response.json()
        assert template_workbook["id"] != workbook_id
        assert template_workbook["title"] == "原工作簿 模版"
        assert len(template_workbook["sheets"]) == 1
        assert template_workbook["sheets"][0]["id"] != source_sheet["id"]

        template_sheet_detail = client.get(
            f"/api/note-sheets/sheets/{template_workbook['sheets'][0]['id']}",
            params={"paginate": False},
        )
        assert template_sheet_detail.status_code == 200
        assert template_sheet_detail.json()["document_json"]["rows"] == []
        assert template_sheet_detail.json()["document_json"]["column_configs"]["手机号"] == {
            "note": "保留原始手机号",
            "hidden": True,
        }

        duplicate_response = client.post(
            f"/api/note-sheets/workbooks/{workbook_id}/save-as",
            json={"mode": "duplicate", "title": "原工作簿 副本"},
        )
        assert duplicate_response.status_code == 200
        duplicate_workbook = duplicate_response.json()
        assert duplicate_workbook["id"] != workbook_id
        assert duplicate_workbook["title"] == "原工作簿 副本"
        assert len(duplicate_workbook["sheets"]) == 1
        assert duplicate_workbook["sheets"][0]["id"] not in {workbook_id, source_sheet["id"]}

        duplicate_sheet_detail = client.get(
            f"/api/note-sheets/sheets/{duplicate_workbook['sheets'][0]['id']}",
            params={"paginate": False},
        )
        assert duplicate_sheet_detail.status_code == 200
        assert duplicate_sheet_detail.json()["document_json"]["rows"] == [["时秋菊", "15641363033"]]
        assert duplicate_sheet_detail.json()["document_json"]["column_configs"]["手机号"] == {
            "note": "保留原始手机号",
            "hidden": True,
        }
    finally:
        _clear_user_override()


def test_workbook_save_as_template_preserves_linked_user_id_as_standard_field(client, session):
    user = _create_user(session, username="note-sheet-save-as-registration-template-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "报名模板源"})
        assert workbook_response.status_code == 200
        workbook_id = workbook_response.json()["id"]

        columns = [
            "分组",
            "序号",
            "备注",
            "提交时间",
            "姓名",
            "微信昵称",
            "手机号",
            "错误手机号",
            "微信支付订单号",
            "订单日期",
            "商户订单号",
            "订单金额",
            "用户ID",
            "匹配得分",
            "参考信息",
            "关联用户ID",
            "报名项目（必填）",
            "性别（必填）",
            "微信昵称（必填）",
            "出生年月（必填）",
            "追踪状态",
            "冻结时间",
            "规则版本",
        ]
        row = [
            "5月4日",
            "1",
            "",
            "06/01 08:00",
            "阿紫",
            "阿紫",
            "18800000000",
            "",
            "420000000000",
            "",
            "",
            "",
            "u_old",
            "90",
            "",
            "u_new",
            "第42届念住",
            "女",
            "问卷昵称",
            "1990-01",
            "追踪中",
            "",
            "当前规则",
        ]
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "报名表",
                "workbook_id": workbook_id,
                "document_json": {
                    "schema_version": 1,
                    "columns": columns,
                    "rows": [row],
                    "data_start_row": 2,
                    "grid_rows": [
                        columns,
                        [""] * len(columns),
                        row,
                    ],
                    "column_configs": {
                        "用户ID": {"header_background_color": "#9DC3E6"},
                        "关联用户ID": {"header_background_color": "#F4B183", "width_mode": "fixed"},
                        "报名项目（必填）": {"hidden": True},
                        "追踪状态": {"hidden": True},
                        "规则版本": {"hidden": True},
                    },
                    "cell_meta": {
                        "0:15": {"style": {"background_color": "#F4B183"}},
                        "2:0": {"style": {"background_color": "#FFFF00"}},
                    },
                },
            },
        )
        assert create_sheet_response.status_code == 200

        template_response = client.post(
            f"/api/note-sheets/workbooks/{workbook_id}/save-as",
            json={"mode": "template", "title": "报名模板"},
        )
        assert template_response.status_code == 200
        template_sheet_id = template_response.json()["sheets"][0]["id"]

        template_sheet_detail = client.get(
            f"/api/note-sheets/sheets/{template_sheet_id}",
            params={"paginate": False},
        )
        assert template_sheet_detail.status_code == 200
        document = template_sheet_detail.json()["document_json"]
        assert document["rows"] == []
        assert len(document["grid_rows"]) == 2
        assert "关联用户ID" in document["columns"]
        assert "报名项目（必填）" not in document["columns"]
        assert "性别（必填）" not in document["columns"]
        assert "微信昵称（必填）" not in document["columns"]
        assert "出生年月（必填）" not in document["columns"]
        assert "追踪状态" not in document["columns"]
        assert "冻结时间" not in document["columns"]
        assert "规则版本" not in document["columns"]
        assert document["column_configs"]["关联用户ID"]["header_background_color"] == "#9DC3E6"
        assert document["column_configs"]["关联用户ID"]["font_family"] == "monospace"
        assert (
            document["column_configs"]["关联用户ID"]["note"]
            == "有的用户账号数据源不统一，这里可以逗号隔开填写其他相关id，会合并到主id数据中汇总进度"
        )
        assert "追踪状态" not in document["column_configs"]
        assert "规则版本" not in document["column_configs"]
        assert "2:0" not in document["cell_meta"]
        linked_index = document["columns"].index("关联用户ID")
        assert document["cell_meta"][f"0:{linked_index}"]["style"]["background_color"] == "#9DC3E6"
    finally:
        _clear_user_override()


def test_workbook_save_as_generated_attendance_sheet_defaults_to_anonymous_viewer(client, session):
    user = _create_user(session, username="note-sheet-save-as-attendance-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        workbook_response = client.post("/api/note-sheets/workbooks", json={"title": "课程工作簿"})
        assert workbook_response.status_code == 200
        workbook_id = workbook_response.json()["id"]

        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "考勤表",
                "workbook_id": workbook_id,
                "document_json": {"schema_version": 1, "columns": ["姓名"], "rows": []},
            },
        )
        assert create_sheet_response.status_code == 200
        source_sheet_id = create_sheet_response.json()["id"]
        source_sheet = session.exec(select(SheetDocument).where(SheetDocument.numeric_id == source_sheet_id)).one()
        source_sheet.owner_type = "course_workbook"
        source_sheet.owner_key = "course-a"
        source_sheet.sheet_key = "attendance"
        session.add(source_sheet)
        session.commit()

        response = client.post(
            f"/api/note-sheets/workbooks/{workbook_id}/save-as",
            json={"mode": "duplicate", "title": "课程工作簿 副本"},
        )

        assert response.status_code == 200
        copied_sheet_id = response.json()["sheets"][0]["id"]
        grant = session.exec(
            select(ResourceAccessGrant)
            .where(ResourceAccessGrant.resource_type == "sheet")
            .where(ResourceAccessGrant.resource_id == str(copied_sheet_id))
            .where(ResourceAccessGrant.subject_key == "anonymous")
        ).first()
        assert grant is not None
        assert grant.subject_type == "anonymous"
        assert grant.role == "viewer"
    finally:
        _clear_user_override()


def test_note_sheet_pagination_load_and_page_patch_save(client, session):
    user = _create_user(session, username="note-sheet-pagination-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "大表格",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["序号", "内容"],
                    "column_ids": ["cid-seq", "cid-content"],
                    "rows": [[str(index), f"row-{index}"] for index in range(1, 251)],
                    "row_ids": [f"rid-{index}" for index in range(1, 251)],
                    "view_settings": {
                        "pagination": {
                            "enabled": True,
                            "page_size": 100,
                        },
                    },
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet_id = create_sheet_response.json()["id"]

        page2_response = client.get(
            f"/api/note-sheets/sheets/{sheet_id}",
            params={"page": 2, "page_size": 100},
        )
        assert page2_response.status_code == 200
        page2_detail = page2_response.json()
        _assert_pagination_contains(page2_detail["pagination"], {
            "page": 2,
            "page_size": 100,
            "total_rows": 250,
            "page_count": 3,
            "row_offset": 100,
            "loaded_row_count": 100,
        })
        assert len(page2_detail["document_json"]["row_ids"]) == 100
        assert page2_detail["document_json"]["row_ids"][0] == "rid-101"
        assert page2_detail["document_json"]["row_ids"][-1] == "rid-200"
        assert page2_detail["document_json"]["rows"][0] == ["101", "row-101"]
        assert page2_detail["document_json"]["rows"][-1] == ["200", "row-200"]

        edited_rows = page2_detail["document_json"]["rows"][2:]
        edited_row_ids = page2_detail["document_json"]["row_ids"][2:]
        save_response = client.put(
            f"/api/note-sheets/sheets/{sheet_id}",
            json={
                "document_json": {
                    "schema_version": 1,
                    "columns": ["序号", "内容"],
                    "column_ids": ["cid-seq", "cid-content"],
                    "rows": edited_rows,
                    "row_ids": edited_row_ids,
                },
                "page_patch": {
                    "page": 2,
                    "page_size": 100,
                    "row_offset": 100,
                    "loaded_row_count": 100,
                },
            },
        )
        assert save_response.status_code == 200
        save_detail = save_response.json()
        _assert_pagination_contains(save_detail["pagination"], {
            "page": 2,
            "page_size": 100,
            "total_rows": 248,
            "page_count": 3,
            "row_offset": 100,
            "loaded_row_count": 98,
        })
        assert len(save_detail["document_json"]["rows"]) == 98
        assert save_detail["document_json"]["rows"][0] == ["103", "row-103"]
        stored_sheet = session.exec(select(SheetDocument).where(SheetDocument.numeric_id == sheet_id)).one()
        assert stored_sheet.document_json["row_ids"][:100] == [f"rid-{index}" for index in range(1, 101)]
        assert stored_sheet.document_json["row_ids"][100:198] == [f"rid-{index}" for index in range(103, 201)]
        assert stored_sheet.document_json["row_ids"][198:] == [f"rid-{index}" for index in range(201, 251)]
        assert stored_sheet.document_json["column_ids"] == ["cid-seq", "cid-content"]

        normalized_page2_response = client.get(
            f"/api/note-sheets/sheets/{sheet_id}",
            params={"page": 2, "page_size": 100},
        )
        assert normalized_page2_response.status_code == 200
        normalized_page2 = normalized_page2_response.json()
        assert normalized_page2["pagination"]["loaded_row_count"] == 100
        assert normalized_page2["document_json"]["rows"][0] == ["103", "row-103"]
        assert normalized_page2["document_json"]["rows"][-1] == ["202", "row-202"]

        page3_response = client.get(
            f"/api/note-sheets/sheets/{sheet_id}",
            params={"page": 3, "page_size": 100},
        )
        assert page3_response.status_code == 200
        page3_detail = page3_response.json()
        assert page3_detail["pagination"]["loaded_row_count"] == 48
        assert page3_detail["document_json"]["rows"][0] == ["203", "row-203"]
    finally:
        _clear_user_override()


def test_note_sheet_query_filters_before_pagination_and_saves_by_row_indexes(client, session):
    user = _create_user(session, username="note-sheet-filtered-pagination-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "筛选分页表格",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["分类", "内容", "金额"],
                    "rows": [
                        ["支出", f"expense-{index}", str(index)]
                        if index % 2 == 0
                        else ["收入", f"income-{index}", str(index)]
                        for index in range(1, 121)
                    ],
                    "column_configs": {
                        "分类": {
                            "filter_enabled": True,
                            "value_mode": "fixed_options",
                        },
                    },
                    "view_settings": {
                        "pagination": {
                            "enabled": True,
                            "page_size": 50,
                        },
                    },
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet_id = create_sheet_response.json()["id"]

        query_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/query",
            json={
                "page": 1,
                "page_size": 50,
                "paginate": True,
                "column_filters": {
                    "分类": {
                        "excludedValues": ["收入"],
                    },
                },
            },
        )
        assert query_response.status_code == 200
        detail = query_response.json()
        assert detail["pagination"] == {
            "page": 1,
            "page_size": 50,
            "total_rows": 60,
            "unfiltered_total_rows": 120,
            "page_count": 2,
            "row_offset": 0,
            "loaded_row_count": 50,
            "row_indexes": list(range(1, 100, 2)),
        }
        assert len(detail["document_json"]["rows"]) == 50
        assert detail["document_json"]["rows"][0] == ["支出", "expense-2", "2"]
        assert detail["document_json"]["rows"][-1] == ["支出", "expense-100", "100"]

        edited_rows = detail["document_json"]["rows"]
        edited_rows[0] = ["支出", "expense-2-edited", "2"]
        save_response = client.put(
            f"/api/note-sheets/sheets/{sheet_id}",
            json={
                "document_json": {
                    **detail["document_json"],
                    "rows": edited_rows,
                },
                "page_patch": {
                    "page": 1,
                    "page_size": 50,
                    "row_offset": 0,
                    "loaded_row_count": 50,
                    "row_indexes": detail["pagination"]["row_indexes"],
                },
            },
        )
        assert save_response.status_code == 200

        full_response = client.get(
            f"/api/note-sheets/sheets/{sheet_id}",
            params={"paginate": False},
        )
        assert full_response.status_code == 200
        full_rows = full_response.json()["document_json"]["rows"]
        assert full_rows[0] == ["收入", "income-1", "1"]
        assert full_rows[1] == ["支出", "expense-2-edited", "2"]
        assert full_rows[2] == ["收入", "income-3", "3"]
    finally:
        _clear_user_override()


def test_note_sheet_filtered_page_patch_deletes_by_row_indexes(client, session):
    user = _create_user(session, username="note-sheet-filtered-delete-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "筛选分页删除",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["分类", "内容"],
                    "rows": [
                        ["收入", "income-1"],
                        ["支出", "expense-2"],
                        ["收入", "income-3"],
                        ["支出", "expense-4"],
                        ["收入", "income-5"],
                        ["支出", "expense-6"],
                    ],
                    "grid_rows": [
                        ["分类", "内容"],
                        ["收入", "income-1"],
                        ["支出", "expense-2"],
                        ["收入", "income-3"],
                        ["支出", "expense-4"],
                        ["收入", "income-5"],
                        ["支出", "expense-6"],
                    ],
                    "data_start_row": 1,
                    "field_row_index": 0,
                    "column_configs": {
                        "分类": {
                            "filter_enabled": True,
                            "value_mode": "fixed_options",
                        },
                    },
                    "view_settings": {
                        "pagination": {
                            "enabled": True,
                            "page_size": 10,
                        },
                    },
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet_id = create_sheet_response.json()["id"]

        query_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/query",
            json={
                "page": 1,
                "page_size": 10,
                "paginate": True,
                "column_filters": {
                    "分类": {
                        "excludedValues": ["收入"],
                    },
                },
            },
        )
        assert query_response.status_code == 200
        detail = query_response.json()
        assert detail["pagination"]["row_indexes"] == [1, 3, 5]
        assert detail["document_json"]["rows"] == [
            ["支出", "expense-2"],
            ["支出", "expense-4"],
            ["支出", "expense-6"],
        ]

        save_response = client.put(
            f"/api/note-sheets/sheets/{sheet_id}",
            json={
                "document_json": {
                    **detail["document_json"],
                    "rows": [
                        ["支出", "expense-2-edited"],
                        ["支出", "expense-6"],
                    ],
                    "grid_rows": [
                        ["分类", "内容"],
                        ["支出", "expense-2-edited"],
                        ["支出", "expense-6"],
                    ],
                },
                "page_patch": {
                    "page": 1,
                    "page_size": 10,
                    "row_offset": 0,
                    "loaded_row_count": 2,
                    "row_indexes": [1, 5],
                    "deleted_row_indexes": [3],
                },
            },
        )
        assert save_response.status_code == 200

        full_response = client.get(
            f"/api/note-sheets/sheets/{sheet_id}",
            params={"paginate": False},
        )
        assert full_response.status_code == 200
        full_document = full_response.json()["document_json"]
        assert full_document["rows"] == [
            ["收入", "income-1"],
            ["支出", "expense-2-edited"],
            ["收入", "income-3"],
            ["收入", "income-5"],
            ["支出", "expense-6"],
        ]
        assert full_document["grid_rows"] == [
            ["分类", "内容"],
            ["收入", "income-1"],
            ["支出", "expense-2-edited"],
            ["收入", "income-3"],
            ["收入", "income-5"],
            ["支出", "expense-6"],
        ]
    finally:
        _clear_user_override()


def test_note_sheet_filtered_page_patch_preserves_unloaded_cell_meta(client, session):
    user = _create_user(session, username="note-sheet-filtered-cell-meta-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "筛选分页样式",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["分类", "内容"],
                    "rows": [
                        ["收入", "income-1"],
                        ["支出", "expense-2"],
                        ["收入", "income-3"],
                        ["支出", "expense-4"],
                        ["收入", "income-5"],
                        ["支出", "expense-6"],
                    ],
                    "grid_rows": [
                        ["分类", "内容"],
                        ["收入", "income-1"],
                        ["支出", "expense-2"],
                        ["收入", "income-3"],
                        ["支出", "expense-4"],
                        ["收入", "income-5"],
                        ["支出", "expense-6"],
                    ],
                    "data_start_row": 1,
                    "field_row_index": 0,
                    "cell_meta": {
                        "1:1": {"style": {"background_color": "#eeeeee"}},
                        "2:1": {"style": {"background_color": "#ff0000"}},
                        "4:1": {"style": {"background_color": "#00ff00"}},
                        "5:0": {"style": {"background_color": "#ffff00"}},
                    },
                    "column_configs": {
                        "分类": {
                            "filter_enabled": True,
                            "value_mode": "fixed_options",
                        },
                    },
                    "view_settings": {
                        "pagination": {
                            "enabled": True,
                            "page_size": 10,
                        },
                    },
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet_id = create_sheet_response.json()["id"]

        query_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/query",
            json={
                "page": 1,
                "page_size": 10,
                "paginate": True,
                "column_filters": {
                    "分类": {
                        "excludedValues": ["收入"],
                    },
                },
            },
        )
        assert query_response.status_code == 200
        detail = query_response.json()
        assert detail["pagination"]["row_indexes"] == [1, 3, 5]

        save_response = client.put(
            f"/api/note-sheets/sheets/{sheet_id}",
            json={
                "document_json": {
                    **detail["document_json"],
                    "rows": [
                        ["支出", "expense-2-edited"],
                        ["支出", "expense-6"],
                    ],
                    "grid_rows": [
                        ["分类", "内容"],
                        ["支出", "expense-2-edited"],
                        ["支出", "expense-6"],
                    ],
                    "cell_meta": {
                        "2:1": {"style": {"background_color": "#0000ff"}},
                    },
                },
                "page_patch": {
                    "page": 1,
                    "page_size": 10,
                    "row_offset": 0,
                    "loaded_row_count": 2,
                    "row_indexes": [1, 5],
                    "deleted_row_indexes": [3],
                },
            },
        )
        assert save_response.status_code == 200

        full_response = client.get(
            f"/api/note-sheets/sheets/{sheet_id}",
            params={"paginate": False},
        )
        assert full_response.status_code == 200
        cell_meta = full_response.json()["document_json"]["cell_meta"]
        assert cell_meta == {
            "1:1": {"style": {"background_color": "#eeeeee"}},
            "2:1": {"style": {"background_color": "#0000ff"}},
            "4:0": {"style": {"background_color": "#ffff00"}},
        }
    finally:
        _clear_user_override()


def test_note_sheet_respects_document_pagination_settings(client, session):
    user = _create_user(session, username="note-sheet-pagination-settings-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "可配置分页表格",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["序号", "内容"],
                    "rows": [[str(index), f"row-{index}"] for index in range(1, 251)],
                    "view_settings": {
                        "pagination": {
                            "enabled": True,
                            "page_size": 50,
                        },
                    },
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet_id = create_sheet_response.json()["id"]

        auto_page_response = client.get(f"/api/note-sheets/sheets/{sheet_id}")
        assert auto_page_response.status_code == 200
        auto_page_detail = auto_page_response.json()
        _assert_pagination_contains(auto_page_detail["pagination"], {
            "page": 1,
            "page_size": 50,
            "total_rows": 250,
            "page_count": 5,
            "row_offset": 0,
            "loaded_row_count": 50,
        })
        assert len(auto_page_detail["document_json"]["rows"]) == 50

        disable_pagination_response = client.put(
            f"/api/note-sheets/sheets/{sheet_id}",
            json={
                "document_json": {
                    **auto_page_detail["document_json"],
                    "view_settings": {
                        "pagination": {
                            "enabled": False,
                            "page_size": 50,
                        },
                    },
                },
                "page_patch": {
                    "page": 1,
                    "page_size": 50,
                    "row_offset": 0,
                    "loaded_row_count": 50,
                },
            },
        )
        assert disable_pagination_response.status_code == 200
        disable_detail = disable_pagination_response.json()
        assert disable_detail["pagination"] is None
        assert disable_detail["document_json"]["view_settings"]["pagination"]["enabled"] is False

        full_sheet_response = client.get(f"/api/note-sheets/sheets/{sheet_id}")
        assert full_sheet_response.status_code == 200
        full_sheet_detail = full_sheet_response.json()
        assert full_sheet_detail["pagination"] is None
        assert len(full_sheet_detail["document_json"]["rows"]) == 250
        assert full_sheet_detail["document_json"]["rows"][0] == ["1", "row-1"]
        assert full_sheet_detail["document_json"]["rows"][-1] == ["250", "row-250"]
    finally:
        _clear_user_override()


def test_paginated_sheet_rejects_page_as_full_document_without_truncating_rows(client, session):
    user = _create_user(session, username="note-sheet-pagination-truncation-guard-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "分页防截断表格",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["序号", "内容"],
                    "rows": [[str(index), f"row-{index}"] for index in range(1, 161)],
                    "view_settings": {
                        "pagination": {
                            "enabled": True,
                            "page_size": 50,
                        },
                    },
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet_id = create_sheet_response.json()["id"]

        pages = []
        for page in range(1, 5):
            page_response = client.get(
                f"/api/note-sheets/sheets/{sheet_id}",
                params={"page": page},
            )
            assert page_response.status_code == 200
            pages.append(page_response.json())

        assert [detail["pagination"]["loaded_row_count"] for detail in pages] == [50, 50, 50, 10]
        assert all(detail["pagination"]["total_rows"] == 160 for detail in pages)
        assert all(detail["pagination"]["page_count"] == 4 for detail in pages)
        assert pages[0]["document_json"]["rows"][0] == ["1", "row-1"]
        assert pages[-1]["document_json"]["rows"][-1] == ["160", "row-160"]

        unsafe_save_response = client.put(
            f"/api/note-sheets/sheets/{sheet_id}",
            json={
                "document_json": {
                    **pages[0]["document_json"],
                    "rows": pages[0]["document_json"]["rows"],
                },
                "base_version": pages[0]["version"],
            },
        )
        assert unsafe_save_response.status_code == 409
        assert "page_patch" in unsafe_save_response.json()["detail"]

        full_response = client.get(
            f"/api/note-sheets/sheets/{sheet_id}",
            params={"paginate": False},
        )
        assert full_response.status_code == 200
        full_document = full_response.json()["document_json"]
        assert len(full_document["rows"]) == 160
        assert full_document["rows"][0] == ["1", "row-1"]
        assert full_document["rows"][-1] == ["160", "row-160"]
    finally:
        _clear_user_override()


def test_sheet_page_snapshot_store_prunes_stale_versions_and_bounds_current_entries(session):
    document = SheetDocument(
        scope="notes",
        owner_type="note_sheet",
        owner_key="snapshot-retention-test",
        sheet_key="data",
        title="分页快照保留测试",
        document_json={"schema_version": 1, "columns": ["内容"], "rows": [["正文"]]},
        version=2,
        updated_at=2000.0,
    )
    session.add(document)
    session.commit()
    session.refresh(document)

    for page in range(1, 21):
        session.add(
            SheetPageSnapshot(
                sheet_id=str(document.id),
                sheet_version=2,
                sheet_updated_at=2000.0,
                page=page,
                page_size_key=50,
                paginate_key="true",
                document_json={"rows": [[f"current-{page}"]]},
                updated_at=float(page),
            )
        )
    for stale_version in (1, 3):
        session.add(
            SheetPageSnapshot(
                sheet_id=str(document.id),
                sheet_version=stale_version,
                sheet_updated_at=1000.0,
                page=stale_version,
                page_size_key=50,
                paginate_key="true",
                document_json={"rows": [[f"stale-{stale_version}"]]},
            )
        )
    session.commit()

    note_sheets_api._store_sheet_page_snapshot(
        session,
        document,
        workbook=None,
        page=21,
        page_size=50,
        paginate=True,
        include_workbook_context=False,
        payload={
            "document_json": {"rows": [["current-21"]]},
            "pagination": {
                "page": 21,
                "page_size": 50,
                "total_rows": 1050,
                "page_count": 21,
                "row_offset": 1000,
                "loaded_row_count": 50,
            },
        },
    )

    snapshots = session.exec(
        select(SheetPageSnapshot).where(SheetPageSnapshot.sheet_id == str(document.id))
    ).all()
    assert len(snapshots) == note_sheets_api.NOTE_SHEET_PAGE_SNAPSHOT_MAX_ITEMS_PER_SHEET
    assert {snapshot.sheet_version for snapshot in snapshots} == {2}
    assert {snapshot.sheet_updated_at for snapshot in snapshots} == {2000.0}
    assert {snapshot.page for snapshot in snapshots} == set(range(6, 22))


def test_note_sheet_column_options_use_full_sheet_when_paginated(client, session):
    user = _create_user(session, username="note-sheet-column-options-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "选项统计表格",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["来源", "金额"],
                    "rows": [
                        ["支付宝", "10"],
                        ["微信", "20"],
                        ["支付宝", "30"],
                        ["微信", "40"],
                        ["支付宝", "50"],
                        ["", "60"],
                    ],
                    "view_settings": {
                        "pagination": {
                            "enabled": True,
                            "page_size": 2,
                        },
                    },
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet_id = create_sheet_response.json()["id"]

        page_response = client.get(f"/api/note-sheets/sheets/{sheet_id}")
        assert page_response.status_code == 200
        assert page_response.json()["document_json"]["rows"] == [
            ["支付宝", "10"],
            ["微信", "20"],
        ]

        options_response = client.get(
            f"/api/note-sheets/sheets/{sheet_id}/column-options",
            params={"column_index": 0},
        )
        assert options_response.status_code == 200
        assert options_response.json() == {
            "column_index": 0,
            "header": "来源",
            "total_rows": 6,
            "options": [
                {"value": "支付宝", "label": "支付宝", "count": 3},
                {"value": "微信", "label": "微信", "count": 2},
                {"value": "", "label": "(空白)", "count": 1},
            ],
        }
    finally:
        _clear_user_override()


def test_note_sheet_inline_cell_helpers_parse_stringified_link_cells():
    cell = "{'value': '20260412禅宗12期一阶', 'link': {'url': 'https://www.kdocs.cn/l/copnS6juyN2T'}}"

    assert note_sheets_api._extract_cell_value(cell) == "20260412禅宗12期一阶"
    assert note_sheets_api._normalize_sheet_text(cell) == "20260412禅宗12期一阶"
    assert note_sheets_api._inline_cell_link_url(cell) == "https://www.kdocs.cn/l/copnS6juyN2T"


def test_attendance_summary_update_repairs_missing_online_sheet_links(client, session, tmp_path, monkeypatch):
    user = _create_user(session, username="note-sheet-attendance-online-link-repair-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    def serial(year: int, month: int, day: int) -> str:
        return str((date(year, month, day) - date(1970, 1, 1)).days + 25569)

    courses_dir = tmp_path / "courses"
    courses_dir.mkdir()
    monkeypatch.setattr(note_sheets_api, "ATTENDANCE_COURSE_SCRIPT_DIR", courses_dir)
    (courses_dir / "d260601第41届念住.py").write_text(
        "\n".join([
            "from xlsln.kq5034.courses.codeyun_course import CodeYunCourseSheets, CodeYunSheetRef",
            "",
            "class 考勤课程:",
            "    def __init__(self):",
            "        self.sheets = CodeYunCourseSheets(",
            "            registration=CodeYunSheetRef(10, 54606, \"报名表\"),",
            "            attendance=CodeYunSheetRef(10, 54605, \"考勤表\"),",
            "        )",
        ]),
        encoding="utf-8",
    )

    current_document_json = {
        "schema_version": 1,
        "columns": ["课程类型", "课程名称", "在线考勤表", "课程开始日期"],
        "rows": [
            ["念住", "第41届念住", "第41届念住", serial(2026, 6, 1)],
            ["念住", "第40届念住", {"value": "第40届念住", "link": {"url": "https://www.kdocs.cn/l/existingOld"}}, serial(2026, 5, 1)],
        ],
        "grid_rows": [
            ["课程类型", "课程名称", "在线考勤表", "课程开始日期"],
            ["念住", "第41届念住", "第41届念住", serial(2026, 6, 1)],
            ["念住", "第40届念住", {"value": "第40届念住", "link": {"url": "https://www.kdocs.cn/l/existingOld"}}, serial(2026, 5, 1)],
        ],
        "data_start_row": 1,
        "field_row_index": 0,
    }
    incoming_document_json = {
        **current_document_json,
        "rows": [
            ["念住", "第41届念住", "第41届念住", serial(2026, 6, 1)],
            ["念住", "第40届念住", "第40届念住", serial(2026, 5, 1)],
        ],
        "grid_rows": [
            ["课程类型", "课程名称", "在线考勤表", "课程开始日期"],
            ["念住", "第41届念住", "第41届念住", serial(2026, 6, 1)],
            ["念住", "第40届念住", "第40届念住", serial(2026, 5, 1)],
        ],
    }

    try:
        workbook = WorkbookDocument(
            numeric_id=2,
            title="武陵禅寺网课考勤汇总",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
        )
        sheet = SheetDocument(
            numeric_id=4,
            scope="notes",
            owner_type="note_sheet",
            owner_key="4",
            sheet_key="4",
            title="课程",
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
            document_json=current_document_json,
        )
        session.add(workbook)
        session.add(sheet)
        session.commit()
        session.refresh(workbook)
        session.refresh(sheet)
        session.add(WorkbookSheetLink(workbook_id=workbook.id, sheet_id=sheet.id, order_index=0))
        session.commit()

        response = client.put(
            "/api/note-sheets/sheets/4",
            params={"workbook_id": 2},
            json={
                "title": "课程",
                "document_json": incoming_document_json,
                "base_version": sheet.version,
            },
        )

        assert response.status_code == 200
        saved_document = response.json()["document_json"]
        assert saved_document["rows"][0][2] == {
            "value": "第41届念住",
            "link": {"url": "/workbook/10?sheet=54605"},
        }
        assert saved_document["grid_rows"][1][2] == saved_document["rows"][0][2]
        assert saved_document["rows"][1][2] == {
            "value": "第40届念住",
            "link": {"url": "https://www.kdocs.cn/l/existingOld"},
        }
        assert saved_document["grid_rows"][2][2] == saved_document["rows"][1][2]
    finally:
        _clear_user_override()


def test_note_sheet_legacy_link_migration_is_one_way():
    document = {
        "schema_version": 1,
        "columns": ["序号", "链接"],
        "rows": [["1", "row-1"], ["2", "row-2"]],
        "grid_rows": [["序号", "链接"], ["1", "row-1"], ["2", "row-2"]],
        "data_start_row": 1,
        "cell_meta": {
            "1:1": {"link": {"url": "https://example.com/meta-1"}},
            "2:1": {"style": {"background_color": "#f8fafc"}, "link": {"url": "https://example.com/meta-2"}},
        },
        "entity_columns": [{"id": "c0", "header": "序号"}, {"id": "c1", "header": "链接"}],
        "entity_rows": [{"id": "h0", "kind": "field"}, {"id": "r1", "kind": "data"}, {"id": "r2", "kind": "data"}],
        "entity_cells": {
            "r1": {"c1": {"value": "row-1", "link": {"url": "https://example.com/entity-1"}}},
        },
    }

    migrated, stats = note_sheets_api.note_sheet_inline_links.canonicalize_sheet_document_inline_links(
        document,
        migrate_legacy_links=True,
        strip_legacy_links=True,
    )

    assert stats["legacy"] == 2
    assert migrated["rows"] == [
        ["1", {"value": "row-1", "link": {"url": "https://example.com/entity-1"}}],
        ["2", {"value": "row-2", "link": {"url": "https://example.com/meta-2"}}],
    ]
    assert migrated["grid_rows"][1:] == migrated["rows"]
    assert migrated["cell_meta"] == {"2:1": {"style": {"background_color": "#f8fafc"}}}
    assert migrated["entity_cells"] == {"r1": {"c1": {"value": "row-1"}}}

    runtime_normalized = note_sheets_api._normalize_document_json(document)
    assert runtime_normalized["rows"] == [
        ["1", {"value": "row-1", "link": {"url": "https://example.com/entity-1"}}],
        ["2", {"value": "row-2", "link": {"url": "https://example.com/meta-2"}}],
    ]
    assert note_sheets_api._get_document_cell_link_url(runtime_normalized, 0, 1) == "https://example.com/entity-1"
    assert runtime_normalized["cell_meta"] == {"2:1": {"style": {"background_color": "#f8fafc"}}}
    assert runtime_normalized["entity_cells"] == {"r1": {"c1": {"value": "row-1"}}}


def test_note_sheet_create_migrates_legacy_links_before_stripping(client, session):
    user = _create_user(session, username="note-sheet-legacy-link-create-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "旧链接兼容表",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["序号", "在线考勤表"],
                    "rows": [["1", "20260601第41届念住"]],
                    "grid_rows": [["序号", "在线考勤表"], ["1", "20260601第41届念住"]],
                    "data_start_row": 1,
                    "field_row_index": 0,
                    "cell_meta": {
                        "1:1": {"link": {"url": "https://www.kdocs.cn/l/courseSheetToken"}},
                    },
                    "entity_columns": [{"id": "c0", "header": "序号"}, {"id": "c1", "header": "在线考勤表"}],
                    "entity_rows": [{"id": "h0", "kind": "field"}, {"id": "r1", "kind": "data"}],
                    "entity_cells": {
                        "r1": {"c1": {"value": "20260601第41届念住", "link": {"url": "https://www.kdocs.cn/l/courseSheetToken"}}},
                    },
                },
            },
        )

        assert response.status_code == 200
        document = response.json()["document_json"]
        linked_cell = {
            "value": "20260601第41届念住",
            "link": {"url": "https://www.kdocs.cn/l/courseSheetToken"},
        }
        assert document["rows"] == [["1", linked_cell]]
        assert document["grid_rows"][1] == ["1", linked_cell]
        assert document["cell_meta"] == {}
        assert document["entity_cells"] == {"r1": {"c1": {"value": "20260601第41届念住"}}}

        persisted = session.exec(select(SheetDocument).where(SheetDocument.id == str(response.json()["id"]))).one()
        assert persisted.document_json["rows"] == [["1", linked_cell]]
        assert persisted.document_json["cell_meta"] == {}
        assert persisted.document_json["entity_cells"] == {"r1": {"c1": {"value": "20260601第41届念住"}}}
    finally:
        _clear_user_override()


def test_note_sheet_legacy_links_without_rows_are_preserved():
    document = {
        "cell_meta": {"0:0": {"link": {"url": "https://example.com/orphan-link"}}},
        "entity_cells": {"r1": {"c1": {"link": {"url": "https://example.com/entity-link"}}}},
    }

    normalized = note_sheets_api._normalize_document_json(document)

    assert normalized == document


def test_note_sheet_sort_action_reorders_full_sheet_and_returns_first_page(client, session):
    user = _create_user(session, username="note-sheet-sort-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_sheet_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "排序表格",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["序号", "内容"],
                    "rows": [
                        ["10", {"value": "row-10", "link": {"url": "https://example.com/row-10"}}],
                        ["2", "row-2"],
                        ["1", {"value": "row-1", "link": {"url": "https://example.com/row-1"}}],
                        ["", "row-empty"],
                        ["11", "row-11"],
                    ],
                    "cell_meta": {},
                    "view_settings": {
                        "pagination": {
                            "enabled": True,
                            "page_size": 2,
                        },
                    },
                },
            },
        )
        assert create_sheet_response.status_code == 200
        sheet_id = create_sheet_response.json()["id"]
        initial_version = create_sheet_response.json()["version"]

        asc_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/sort",
            json={
                "base_version": initial_version,
                "column_index": 0,
                "direction": "asc",
            },
        )
        assert asc_response.status_code == 200
        asc_detail = asc_response.json()
        _assert_pagination_contains(asc_detail["pagination"], {
            "page": 1,
            "page_size": 2,
            "total_rows": 5,
            "page_count": 3,
            "row_offset": 0,
            "loaded_row_count": 2,
        })
        assert asc_detail["document_json"]["rows"] == [
            ["1", {"value": "row-1", "link": {"url": "https://example.com/row-1"}}],
            ["2", "row-2"],
        ]
        assert asc_detail["document_json"]["cell_meta"] == {}
        assert asc_detail["version"] == initial_version + 1

        stale_sort_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/sort",
            json={
                "base_version": initial_version,
                "column_index": 0,
                "direction": "desc",
            },
        )
        assert stale_sort_response.status_code == 409

        page2_response = client.get(
            f"/api/note-sheets/sheets/{sheet_id}",
            params={"page": 2, "page_size": 2},
        )
        assert page2_response.status_code == 200
        assert page2_response.json()["document_json"]["rows"] == [
            ["10", {"value": "row-10", "link": {"url": "https://example.com/row-10"}}],
            ["11", "row-11"],
        ]
        assert page2_response.json()["document_json"]["cell_meta"] == {}

        desc_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/sort",
            json={
                "column_index": 0,
                "direction": "desc",
            },
        )
        assert desc_response.status_code == 200
        desc_detail = desc_response.json()
        assert desc_detail["document_json"]["rows"] == [
            ["11", "row-11"],
            ["10", {"value": "row-10", "link": {"url": "https://example.com/row-10"}}],
        ]
        assert desc_detail["document_json"]["cell_meta"] == {}

        desc_page2_response = client.get(
            f"/api/note-sheets/sheets/{sheet_id}",
            params={"page": 2, "page_size": 2},
        )
        assert desc_page2_response.status_code == 200
        assert desc_page2_response.json()["document_json"]["rows"] == [
            ["2", "row-2"],
            ["1", {"value": "row-1", "link": {"url": "https://example.com/row-1"}}],
        ]
        assert desc_page2_response.json()["document_json"]["cell_meta"] == {}

        last_page_response = client.get(
            f"/api/note-sheets/sheets/{sheet_id}",
            params={"page": 3, "page_size": 2},
        )
        assert last_page_response.status_code == 200
        assert last_page_response.json()["document_json"]["rows"] == [
            ["", "row-empty"],
        ]
    finally:
        _clear_user_override()


def test_note_sheet_paged_document_slices_row_metadata():
    document = {
        "schema_version": 1,
        "columns": ["序号", "内容"],
        "rows": [
            ["1", {"value": "row-1", "link": {"url": "https://example.com/1"}}],
            ["2", {"value": "row-2", "link": {"url": "https://example.com/2"}}],
            ["3", {"value": "row-3", "link": {"url": "https://example.com/3"}}],
            ["4", {"value": "row-4", "link": {"url": "https://example.com/4"}}],
        ],
        "grid_rows": [
            ["序号", "内容"],
            ["1", {"value": "row-1", "link": {"url": "https://example.com/1"}}],
            ["2", {"value": "row-2", "link": {"url": "https://example.com/2"}}],
            ["3", {"value": "row-3", "link": {"url": "https://example.com/3"}}],
            ["4", {"value": "row-4", "link": {"url": "https://example.com/4"}}],
        ],
        "data_start_row": 1,
        "field_row_index": 0,
        "cell_meta": {
            "0:0": {"style": {"background_color": "#e0f2fe"}},
            "legacy": {"note": "keep"},
        },
        "entity_rows": [
            {"id": "h0", "kind": "field"},
            {"id": "r1", "kind": "data"},
            {"id": "r2", "kind": "data"},
            {"id": "r3", "kind": "data"},
            {"id": "r4", "kind": "data"},
        ],
        "entity_cells": {
            "h0": {"c1": {"value": "内容"}},
            "r1": {"c1": {"value": "row-1"}},
            "r2": {"c1": {"value": "row-2"}},
            "r3": {"c1": {"value": "row-3"}},
            "r4": {"c1": {"value": "row-4"}},
        },
    }

    page_document, pagination = note_sheets_api._build_paged_document(document, page=2, page_size=2)

    assert page_document["rows"] == [
        ["3", {"value": "row-3", "link": {"url": "https://example.com/3"}}],
        ["4", {"value": "row-4", "link": {"url": "https://example.com/4"}}],
    ]
    assert page_document["grid_rows"] == [
        ["序号", "内容"],
        ["3", {"value": "row-3", "link": {"url": "https://example.com/3"}}],
        ["4", {"value": "row-4", "link": {"url": "https://example.com/4"}}],
    ]
    assert page_document["cell_meta"] == {
        "0:0": {"style": {"background_color": "#e0f2fe"}},
        "legacy": {"note": "keep"},
    }
    assert page_document["entity_rows"] == [
        {"id": "h0", "kind": "field"},
        {"id": "r3", "kind": "data"},
        {"id": "r4", "kind": "data"},
    ]
    assert set(page_document["entity_cells"]) == {"h0", "r3", "r4"}
    assert pagination.row_offset == 2
    assert pagination.loaded_row_count == 2


def test_note_sheet_filtered_paged_document_slices_row_metadata():
    document = {
        "schema_version": 1,
        "columns": ["分类", "内容"],
        "rows": [
            ["收入", "income-1"],
            ["支出", {"value": "expense-2", "link": {"url": "https://example.com/2"}}],
            ["收入", "income-3"],
            ["支出", {"value": "expense-4", "link": {"url": "https://example.com/4"}}],
            ["收入", "income-5"],
            ["支出", {"value": "expense-6", "link": {"url": "https://example.com/6"}}],
        ],
        "grid_rows": [
            ["分类", "内容"],
            ["收入", "income-1"],
            ["支出", {"value": "expense-2", "link": {"url": "https://example.com/2"}}],
            ["收入", "income-3"],
            ["支出", {"value": "expense-4", "link": {"url": "https://example.com/4"}}],
            ["收入", "income-5"],
            ["支出", {"value": "expense-6", "link": {"url": "https://example.com/6"}}],
        ],
        "data_start_row": 1,
        "field_row_index": 0,
        "cell_meta": {
            "0:0": {"style": {"background_color": "#e0f2fe"}},
        },
        "entity_rows": [
            {"id": "h0", "kind": "field"},
            {"id": "r1", "kind": "data"},
            {"id": "r2", "kind": "data"},
            {"id": "r3", "kind": "data"},
            {"id": "r4", "kind": "data"},
            {"id": "r5", "kind": "data"},
            {"id": "r6", "kind": "data"},
        ],
        "entity_cells": {
            "h0": {"c1": {"value": "内容"}},
            "r2": {"c1": {"value": "expense-2"}},
            "r4": {"c1": {"value": "expense-4"}},
            "r6": {"c1": {"value": "expense-6"}},
        },
        "column_configs": {
            "分类": {
                "filter_enabled": True,
                "value_mode": "fixed_options",
            },
        },
    }

    page_document, pagination = note_sheets_api._build_filtered_paged_document(
        document,
        page=2,
        page_size=2,
        column_filters={"分类": {"excludedValues": ["收入"]}},
        row_filter_programs=[],
    )

    assert page_document["rows"] == [["支出", {"value": "expense-6", "link": {"url": "https://example.com/6"}}]]
    assert page_document["grid_rows"] == [
        ["分类", "内容"],
        ["支出", {"value": "expense-6", "link": {"url": "https://example.com/6"}}],
    ]
    assert page_document["cell_meta"] == {
        "0:0": {"style": {"background_color": "#e0f2fe"}},
    }
    assert page_document["entity_rows"] == [
        {"id": "h0", "kind": "field"},
        {"id": "r6", "kind": "data"},
    ]
    assert set(page_document["entity_cells"]) == {"h0", "r6"}
    assert pagination["row_indexes"] == [5]
    assert pagination["row_offset"] == 2
    assert pagination["loaded_row_count"] == 1


def test_note_sheet_unified_grid_page_patch_preserves_headers_and_merges(client, session):
    user = _create_user(session, username="note-sheet-grid-page-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        document = {
            "schema_version": 1,
            "columns": ["序号", "内容"],
            "rows": [["1", "row-1"], ["2", "row-2"], ["3", "row-3"]],
            "grid_rows": [
                ["分组", ""],
                ["序号", "内容"],
                ["1", "row-1"],
                ["2", "row-2"],
                ["3", "row-3"],
            ],
            "data_start_row": 2,
            "field_row_index": 1,
            "merged_cells": [{"row": 0, "col": 0, "rowspan": 1, "colspan": 2}],
            "cell_meta": {"0:0": {"style": {"background_color": "#e0f2fe"}}},
            "view_settings": {"pagination": {"enabled": True, "page_size": 2}},
        }
        create_response = client.post(
            "/api/note-sheets/sheets",
            json={"title": "统一网格分页", "document_json": document},
        )
        assert create_response.status_code == 200
        sheet_id = create_response.json()["id"]

        page2_response = client.get(f"/api/note-sheets/sheets/{sheet_id}", params={"page": 2, "page_size": 2})
        assert page2_response.status_code == 200
        page2_document = page2_response.json()["document_json"]
        assert page2_document["rows"] == [["3", "row-3"]]
        assert page2_document["grid_rows"] == [["分组", ""], ["序号", "内容"], ["3", "row-3"]]

        save_response = client.put(
            f"/api/note-sheets/sheets/{sheet_id}",
            json={
                "document_json": {
                    **page2_document,
                    "rows": [["30", "row-30"]],
                    "grid_rows": [["分组", ""], ["序号", "内容"], ["30", "row-30"]],
                },
                "page_patch": {
                    "page": 2,
                    "page_size": 2,
                    "row_offset": 2,
                    "loaded_row_count": 1,
                },
            },
        )
        assert save_response.status_code == 200
        full_response = client.get(f"/api/note-sheets/sheets/{sheet_id}", params={"paginate": False})
        assert full_response.status_code == 200
        saved_document = full_response.json()["document_json"]
        assert saved_document["rows"] == [["1", "row-1"], ["2", "row-2"], ["30", "row-30"]]
        assert saved_document["grid_rows"] == [
            ["分组", ""],
            ["序号", "内容"],
            ["1", "row-1"],
            ["2", "row-2"],
            ["30", "row-30"],
        ]
        assert saved_document["merged_cells"] == [{"row": 0, "col": 0, "rowspan": 1, "colspan": 2}]
        assert saved_document["cell_meta"] == {"0:0": {"style": {"background_color": "#e0f2fe"}}}
    finally:
        _clear_user_override()


def test_note_sheet_page_patch_merges_entity_cells_without_overwriting_unloaded_rows(client, session):
    user = _create_user(session, username="note-sheet-entity-page-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        document = {
            "schema_version": 1,
            "columns": ["序号", "链接"],
            "rows": [
                ["1", {"value": "row-1", "link": {"url": "https://example.com/1"}}],
                ["2", {"value": "row-2", "link": {"url": "https://example.com/2"}}],
                ["3", {"value": "row-3", "link": {"url": "https://example.com/3"}}],
            ],
            "grid_rows": [
                ["序号", "链接"],
                ["1", {"value": "row-1", "link": {"url": "https://example.com/1"}}],
                ["2", {"value": "row-2", "link": {"url": "https://example.com/2"}}],
                ["3", {"value": "row-3", "link": {"url": "https://example.com/3"}}],
            ],
            "data_start_row": 1,
            "field_row_index": 0,
            "entity_columns": [{"id": "c0", "header": "序号"}, {"id": "c1", "header": "链接"}],
            "entity_rows": [
                {"id": "h0", "kind": "field"},
                {"id": "r1", "kind": "data"},
                {"id": "r2", "kind": "data"},
                {"id": "r3", "kind": "data"},
            ],
            "entity_cells": {
                "r1": {"c1": {"value": "row-1"}},
                "r2": {"c1": {"value": "row-2"}},
                "r3": {"c1": {"value": "row-3"}},
            },
            "view_settings": {"pagination": {"enabled": True, "page_size": 2}},
        }
        create_response = client.post(
            "/api/note-sheets/sheets",
            json={"title": "实体分页", "document_json": document},
        )
        assert create_response.status_code == 200
        sheet_id = create_response.json()["id"]

        page2_response = client.get(f"/api/note-sheets/sheets/{sheet_id}", params={"page": 2, "page_size": 2})
        assert page2_response.status_code == 200
        page2_document = page2_response.json()["document_json"]
        save_response = client.put(
            f"/api/note-sheets/sheets/{sheet_id}",
            json={
                "document_json": {
                    **page2_document,
                    "rows": [["3", {"value": "row-30", "link": {"url": "https://example.com/30"}}]],
                    "grid_rows": [
                        ["序号", "链接"],
                        ["3", {"value": "row-30", "link": {"url": "https://example.com/30"}}],
                    ],
                    "entity_rows": [{"id": "h0", "kind": "field"}, {"id": "r3", "kind": "data"}],
                    "entity_cells": {
                        "r3": {
                            "c1": {
                                "value": "row-30",
                            },
                        },
                    },
                },
                "page_patch": {
                    "page": 2,
                    "page_size": 2,
                    "row_offset": 2,
                    "loaded_row_count": 1,
                },
            },
        )
        assert save_response.status_code == 200

        full_response = client.get(f"/api/note-sheets/sheets/{sheet_id}", params={"paginate": False})
        assert full_response.status_code == 200
        saved_document = full_response.json()["document_json"]
        assert saved_document["rows"] == [
            ["1", {"value": "row-1", "link": {"url": "https://example.com/1"}}],
            ["2", {"value": "row-2", "link": {"url": "https://example.com/2"}}],
            ["3", {"value": "row-30", "link": {"url": "https://example.com/30"}}],
        ]
        assert saved_document["entity_rows"] == [
            {"id": "h0", "kind": "field"},
            {"id": "r1", "kind": "data"},
            {"id": "r2", "kind": "data"},
            {"id": "r3", "kind": "data"},
        ]
        assert "link" not in saved_document["entity_cells"]["r1"]["c1"]
        assert "link" not in saved_document["entity_cells"]["r2"]["c1"]
        assert saved_document["entity_cells"]["r3"]["c1"]["value"] == "row-30"
        assert "link" not in saved_document["entity_cells"]["r3"]["c1"]
    finally:
        _clear_user_override()


def test_attendance_summary_link_lookup_prefers_entity_and_document_row_meta():
    document = {
        "schema_version": 1,
        "columns": ["课程类型", "课程名称", "在线考勤表"],
        "rows": [[
            "禅宗4.5阶",
            "禅宗8期4.5阶",
            {
                "value": "20260308禅宗8期4.5阶",
                "link": {"url": "https://www.kdocs.cn/l/inline-token"},
            },
        ]],
        "grid_rows": [
            ["课程类型", "课程名称", "在线考勤表"],
            ["", "", "备注"],
            ["禅宗4.5阶", "禅宗8期4.5阶", "20260308禅宗8期4.5阶"],
        ],
        "data_start_row": 2,
        "entity_columns": [
            {"id": "c0", "header": "课程类型"},
            {"id": "c1", "header": "课程名称"},
            {"id": "c2", "header": "在线考勤表"},
        ],
        "entity_rows": [
            {"id": "h0", "kind": "field"},
            {"id": "h1", "kind": "field_note"},
            {"id": "r0", "kind": "data"},
        ],
        "entity_cells": {
            "r0": {
                "c2": {
                    "value": "20260308禅宗8期4.5阶",
                    "link": {"url": "https://www.kdocs.cn/l/entity-token"},
                },
            },
        },
        }

    assert (
        note_sheets_api._get_document_cell_link_url(document, 0, 2)
        == "https://www.kdocs.cn/l/inline-token"
    )

    document_without_inline = {
        **document,
        "rows": [["禅宗4.5阶", "禅宗8期4.5阶", "20260308禅宗8期4.5阶"]],
    }
    assert note_sheets_api._get_document_cell_link_url(document_without_inline, 0, 2) == ""

    document_without_inline_or_entity = {
        **document_without_inline,
        "entity_cells": {},
    }
    assert note_sheets_api._get_document_cell_link_url(document_without_inline_or_entity, 0, 2) == ""


def test_course_attendance_header_links_are_derived_from_config_sheets(client, session):
    user = _create_user(session, username="course-header-link-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)
    owner_key = "test-course-header-links"

    def add_sheet(sheet_key: str, title: str, document_json: dict) -> SheetDocument:
        identity = allocate_new_sheet_identity(session)
        sheet = SheetDocument(
            id=identity.primary_id,
            numeric_id=identity.numeric_id,
            legacy_id=identity.legacy_id,
            scope="notes",
            owner_type="course_workbook",
            owner_key=owner_key,
            sheet_key=sheet_key,
            title=title,
            engine="handsontable",
            document_json=document_json,
            owner_user_id=user.id,
            created_by_user_id=user.id,
            updated_by_user_id=user.id,
            created_at=time.time(),
            updated_at=time.time(),
        )
        session.add(sheet)
        session.flush()
        return sheet

    try:
        attendance = add_sheet(
            "attendance",
            "考勤表",
            {
                "schema_version": 1,
                "columns": ["姓名", "打卡数", "05:20~06:18 第01课", "05:20~06:02 第02课"],
                "rows": [],
                "grid_rows": [
                    ["", "打卡", "6月1日~6月5日", "6月2日~6月6日"],
                    ["姓名", "打卡数", "05:20~06:18 第01课", "05:20~06:02 第02课"],
                    ["", "只统计正课的打卡次数", "", ""],
                ],
                "data_start_row": 3,
                "field_row_index": 1,
                "cell_meta": {},
            },
        )
        add_sheet(
            "video_config",
            "视频配置",
            {
                "columns": ["lesson_id", "lesson_id2", "lesson_name", "video_duration"],
                "rows": [
                    [1, "l_testLesson01", "第01课", 3510],
                    [2, "https://example.com/video-02", "第02课", 2538],
                ],
                "grid_rows": [
                    ["lesson_id", "lesson_id2", "lesson_name", "video_duration"],
                    [1, "l_testLesson01", "第01课", 3510],
                    [2, "https://example.com/video-02", "第02课", 2538],
                ],
                "data_start_row": 1,
            },
        )
        add_sheet(
            "video_data",
            "视频数据",
            {"columns": ["lesson_id"], "rows": [], "grid_rows": [["lesson_id"]], "data_start_row": 1},
        )
        add_sheet(
            "clockin_config",
            "打卡配置",
            {
                "columns": ["clockin_id", "name", "url"],
                "rows": [[1, "打卡数", "https://example.com/clockin"]],
                "grid_rows": [["clockin_id", "name", "url"], [1, "打卡数", "https://example.com/clockin"]],
                "data_start_row": 1,
            },
        )
        add_sheet(
            "clockin_data",
            "打卡数据",
            {"columns": ["clockin_id"], "rows": [], "grid_rows": [["clockin_id"]], "data_start_row": 1},
        )
        session.commit()

        response = client.get(f"/api/note-sheets/sheets/{attendance.numeric_id}", params={"paginate": False})
        assert response.status_code == 200
        field_row = response.json()["document_json"]["grid_rows"][1]
        assert field_row[1]["link"]["url"] == "https://example.com/clockin"
        assert (
            field_row[2]["link"]["url"]
            == "https://admin.xiaoe-tech.com/t/live_management#/userOperation?id=l_testLesson01&tabName=UserManage"
        )
        assert field_row[3]["link"]["url"] == "https://example.com/video-02"
    finally:
        _clear_user_override()


def test_note_sheet_unified_grid_sort_remaps_sheet_meta_and_rejects_rowspan_merge(client, session):
    user = _create_user(session, username="note-sheet-grid-sort-user")
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)

    try:
        create_response = client.post(
            "/api/note-sheets/sheets",
            json={
                "title": "统一网格排序",
                "document_json": {
                    "schema_version": 1,
                    "columns": ["序号", "内容"],
                    "rows": [
                        ["2", {"value": "row-2", "link": {"url": "https://example.com/row-2"}}],
                        ["1", "row-1"],
                    ],
                    "grid_rows": [
                        ["分组", ""],
                        ["序号", "内容"],
                        ["2", {"value": "row-2", "link": {"url": "https://example.com/row-2"}}],
                        ["1", "row-1"],
                    ],
                    "data_start_row": 2,
                    "field_row_index": 1,
                    "merged_cells": [{"row": 2, "col": 0, "rowspan": 1, "colspan": 2}],
                    "cell_meta": {},
                },
            },
        )
        assert create_response.status_code == 200
        sheet_id = create_response.json()["id"]

        sort_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/sort",
            json={"column_index": 0, "direction": "asc"},
        )
        assert sort_response.status_code == 200
        sorted_document = sort_response.json()["document_json"]
        assert sorted_document["rows"] == [
            ["1", "row-1"],
            ["2", {"value": "row-2", "link": {"url": "https://example.com/row-2"}}],
        ]
        assert sorted_document["grid_rows"] == [
            ["分组", ""],
            ["序号", "内容"],
            ["1", "row-1"],
            ["2", {"value": "row-2", "link": {"url": "https://example.com/row-2"}}],
        ]
        assert sorted_document["cell_meta"] == {}

        reject_response = client.put(
            f"/api/note-sheets/sheets/{sheet_id}",
            json={
                "document_json": {
                    **sorted_document,
                    "merged_cells": [{"row": 2, "col": 0, "rowspan": 2, "colspan": 1}],
                },
            },
        )
        assert reject_response.status_code == 200
        reject_sort_response = client.post(
            f"/api/note-sheets/sheets/{sheet_id}/sort",
            json={"column_index": 0, "direction": "asc"},
        )
        assert reject_sort_response.status_code == 400
        assert reject_sort_response.json()["detail"] == "数据区存在跨行合并，不能排序"
    finally:
        _clear_user_override()


def test_migrate_attendance_course_sheets_to_notes_workbook_is_idempotent(session):
    owner_user = _create_user(session, username="attendance-workbook-owner")
    source_document = SheetDocument(
        scope="attendance",
        owner_type="course_session",
        owner_key="20260412-chanzong-12qi-1jie",
        sheet_key="registration",
        title="报名表",
        engine="handsontable",
        document_json={
            "schema_version": 1,
            "columns": ["姓名", "手机号"],
            "rows": [["时秋菊", "15641363033"]],
        },
        version=3,
        owner_user_id=owner_user.id,
        created_by_user_id=owner_user.id,
        updated_by_user_id=owner_user.id,
    )
    session.add(source_document)
    session.commit()

    v29_migrate_attendance_course_sheets_to_notes_workbook(session)
    v29_migrate_attendance_course_sheets_to_notes_workbook(session)

    workbooks = session.exec(select(WorkbookDocument)).all()
    note_sheets = session.exec(
        select(SheetDocument)
        .where(SheetDocument.scope == "notes")
        .where(SheetDocument.owner_type == "course_workbook")
        .where(SheetDocument.owner_key == "20260412-chanzong-12qi-1jie")
    ).all()
    links = session.exec(select(WorkbookSheetLink)).all()

    assert len(workbooks) == 1
    assert workbooks[0].title == "20260412禅宗12期一阶"
    assert workbooks[0].owner_user_id == owner_user.id

    note_sheet_map = {item.sheet_key: item for item in note_sheets}
    assert set(note_sheet_map) == {"registration", "attendance"}
    assert note_sheet_map["registration"].document_json["rows"] == [["时秋菊", "15641363033"]]
    assert note_sheet_map["attendance"].title == "考勤表"
    assert len(links) == 2


def test_v30_backfills_numeric_sheet_and_workbook_ids(session):
    owner_user = _create_user(session, username="numeric-id-owner")
    workbook = WorkbookDocument(
        title="工作簿A",
        owner_user_id=owner_user.id,
        created_by_user_id=owner_user.id,
        updated_by_user_id=owner_user.id,
    )
    sheet = SheetDocument(
        scope="notes",
        owner_type="user",
        owner_key=str(owner_user.id),
        sheet_key="sheet-a",
        title="表格A",
        engine="handsontable",
        document_json={"schema_version": 1, "columns": [], "rows": []},
        owner_user_id=owner_user.id,
        created_by_user_id=owner_user.id,
        updated_by_user_id=owner_user.id,
    )
    session.add(workbook)
    session.add(sheet)
    session.commit()

    assert workbook.numeric_id is None
    assert sheet.numeric_id is None

    v30_add_numeric_sheet_and_workbook_ids(session)
    session.refresh(workbook)
    session.refresh(sheet)

    assert workbook.numeric_id == 1
    assert sheet.numeric_id == 1



def test_independent_registration_excel_import_and_presave_use_authoritative_store(client, session, monkeypatch, tmp_path):
    from copy import deepcopy
    from types import SimpleNamespace
    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
    ensure_attendance_engine_importable()
    from xlsln.kq5034.engine.client import LocalAttendanceSheetClient
    from xlsln.kq5034.engine.db import get_engine, init_db
    from xlsln.kq5034.engine.models import SheetDocument as AttendanceSheet

    monkeypatch.setenv("KQ_DATABASE_PATH", str(tmp_path / "attendance.sqlite3"))
    init_db()
    user = _create_user(session, username="independent-import", is_superuser=True)
    _grant_feature_access(session, user_id=user.id, feature_key="notes.sheets")
    _override_user(user)
    columns = ["姓名", "手机号", "微信支付订单号", "备注"]
    original = {"columns": columns, "rows": [["旧学员", "13000000000", "old-order", "保留"]],
                "grid_rows": [columns, ["旧学员", "13000000000", "old-order", "保留"]],
                "data_start_row": 1, "field_row_index": 0}
    try:
        created = client.post("/api/note-sheets/sheets", json={"title": "报名表", "document_json": original})
        assert created.status_code == 200, created.text
        sheet_id = created.json()["id"]
        with Session(get_engine()) as attendance_session:
            attendance_session.add(AttendanceSheet(numeric_id=sheet_id, title="报名表", version=40,
                                                   document_json=deepcopy(original)))
            attendance_session.commit()
        store = LocalAttendanceSheetClient()
        ref = SimpleNamespace(sheet_id=sheet_id)
        before = store.get_document(ref)
        # Import first flushes the browser's current document; this used to fail.
        saved = client.put(f"/api/note-sheets/sheets/{sheet_id}", json={
            "base_version": 40, "document_json": original,
        })
        assert saved.status_code == 200, saved.text
        assert saved.json()["version"] >= 40
        version = store.get_document(ref)["version"]
        source = Workbook()
        source.active.append(["真实姓名（必填）", "手机号（必填）", "交易单号（必填）"])
        source.active.append(["新增学员", "13100000000", "new-order"])
        stream = io.BytesIO(); source.save(stream)
        def normalize(**kwargs):
            return [["新增学员", "13100000000", "new-order", ""]], [], [], []
        monkeypatch.setattr(note_sheets_api, "_run_note_sheet_excel_import_deepseek", normalize)
        def upload(base_version):
            return client.post(f"/api/note-sheets/sheets/{sheet_id}/import-excel-reset",
                               data={"mode": "append", "base_version": str(base_version)},
                               files={"file": ("registration.xlsx", stream.getvalue())})
        response = upload(version)
        assert response.status_code == 200, response.text
        assert response.json()["imported_count"] == 1
        live = store.get_table(ref)
        assert [r["姓名"] for r in live["rows"]] == ["旧学员", "新增学员"]
        assert live["rows"][0]["备注"] == "保留"
        assert response.json()["sheet"]["version"] == live["version"]
        assert upload(live["version"]).json()["skipped_duplicate_count"] == 1
        assert upload(version).status_code == 409
        # A writer racing with AI normalization must win, without stale overwrite.
        def racing_normalize(**kwargs):
            current = store.get_table(ref)
            store.write_fields(ref, key_field="姓名", fields=["备注"],
                               rows=[{"姓名": "旧学员", "备注": "并发更新"}],
                               expected_version=current["version"])
            return normalize(**kwargs)
        monkeypatch.setattr(note_sheets_api, "_run_note_sheet_excel_import_deepseek", racing_normalize)
        assert upload(store.get_table(ref)["version"]).status_code == 409
        assert store.get_table(ref)["rows"][0]["备注"] == "并发更新"
        session.expire_all()
        legacy = session.exec(select(SheetDocument).where(SheetDocument.numeric_id == sheet_id)).one()
        assert len(legacy.document_json["rows"]) == 1
        assert legacy.version < 40
    finally:
        _clear_user_override()



def test_excel_append_allows_repeat_registration_with_same_phone_and_new_order():
    columns = ["姓名", "手机号", "微信支付订单号"]
    existing = {"columns": columns, "rows": [["学员", "13000000000", "order-1"]]}
    rows, skipped = note_sheets_api._filter_duplicate_excel_import_payment_order_rows(
        existing, [["学员", "13000000000", "order-2"], ["学员", "13000000000", "order-1"]], columns,
    )
    assert rows == [["学员", "13000000000", "order-2"]]
    assert skipped == 1


def test_note_sheet_layout_patch_rebases_and_persists_without_overwriting_content(client, session):
    owner = _create_user(session, username="layout-rebase-owner")
    sheet = SheetDocument(
        numeric_id=9664, scope="notes", owner_type="note_sheet", owner_key="layout-rebase",
        sheet_key="main", title="Layout", owner_user_id=owner.id,
        created_by_user_id=owner.id, updated_by_user_id=owner.id,
        document_json={
            "schema_version": 1, "columns": ["Name", "Status"],
            "column_ids": ["name", "status"], "row_ids": ["student"],
            "rows": [["A", "pending"]], "column_widths": [100, 120],
        },
    )
    session.add(sheet)
    session.commit()
    _override_user(owner)
    url = "/api/note-sheets/sheets/9664/patch"
    try:
        response = client.post(url, json={"base_version": 1, "ops": [
            {"op": "set-cell-value", "row_index": 0, "column_index": 1, "value": "processed"},
            {"op": "set-column-config", "column_index": 1, "config": {"align": "center"}},
            {"op": "move-column", "column_id": "status", "after_column_id": None},
        ]})
        assert response.status_code == 200, response.text
        layout = [
            {"op": "set-column-width", "column_index": 1, "column_id": "status",
             "expected_width": 120, "width": 240},
            {"op": "set-column-config", "column_index": 1, "column_id": "status",
             "expected_config": {}, "config": {"display_mode": "wrap"}},
        ]
        for _ in range(2):  # retry after a lost response is harmless
            response = client.post(url, json={"base_version": 1, "ops": layout})
            assert response.status_code == 200, response.text
        session.refresh(sheet)
        assert sheet.document_json["columns"] == ["Status", "Name"]
        assert sheet.document_json["rows"] == [["processed", "A"]]
        assert sheet.document_json["column_widths"] == [240, 100]
        assert sheet.document_json["column_configs"]["Status"] == {"align": "center", "display_mode": "wrap"}
        # A real conflict must reject the entire batch, including preceding edits.
        conflict = client.post(url, json={"base_version": 1, "ops": [
            {"op": "set-column-config", "column_index": 0, "column_id": "status",
             "expected_config": {}, "config": {"font_size": 18}},
            {"op": "set-column-width", "column_index": 0, "column_id": "status",
             "expected_width": 120, "width": 300},
        ]})
        assert conflict.status_code == 409
        conflict = client.post(url, json={"base_version": 1, "ops": [
            {"op": "set-column-config", "column_index": 0, "column_id": "status",
             "expected_config": {}, "config": {"display_mode": "single_line"}},
        ]})
        assert conflict.status_code == 409
        session.refresh(sheet)
        assert "font_size" not in sheet.document_json["column_configs"]["Status"]
        assert sheet.document_json["column_widths"] == [240, 100]
    finally:
        _clear_user_override()
