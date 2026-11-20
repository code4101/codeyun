"""免费课程的打卡返款兼容规范化须与考勤提供方口径一致：保持 =0。"""
import pytest

from backend.api.routes.notes.note_sheets import _normalize_attendance_dual_clockin_refund_formulas

COLUMNS = ["学号", "姓名", "共学打卡", "共修打卡", "打卡应返款", "总应返款"]


def attendance(policy):
    rows = [["1", "甲", 3, 2, "=0", "=0"]]
    return {"columns": COLUMNS, "rows": rows, "grid_rows": [COLUMNS, *rows], "data_start_row": 1,
            "field_row_index": 0, "source_meta": {"incentive_policy": policy} if policy else {}}


@pytest.mark.parametrize("policy", ["disabled_hidden", "disabled", "none"])
def test_free_course_refund_formula_is_not_rewritten(policy):
    document, changed = _normalize_attendance_dual_clockin_refund_formulas(attendance(policy))
    assert changed == 0
    assert document["rows"][0][4:] == ["=0", "=0"]


def test_paid_course_formula_compatibility_is_kept():
    document, changed = _normalize_attendance_dual_clockin_refund_formulas(attendance(""))
    assert changed > 0 and document["rows"][0][4] != "=0"
