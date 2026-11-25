from __future__ import annotations

import json
from pathlib import Path
from typing import Any


# TbGradeCfg rows 301-312 define weight/color 1-12. The outline hex values come
# from PackTipContrast.GetOutlineColor in Assembly-CSharp.dll (build 24123658).
GRADE_DEFINITIONS: dict[int, dict[str, Any]] = {
    int(key): value
    for key, value in json.loads(Path(__file__).with_name("grade_definitions.json").read_text(encoding="utf-8")).items()
}

# CommonConst.CraftingDrugDefaultCostTimeList indexed by TbGradeCfg.weight.
CRAFTING_DRUG_COST_DAYS_BY_GRADE_ORDER = {
    1: 3,
    2: 5,
    3: 10,
    4: 30,
    5: 60,
    6: 120,
    7: 360,
    8: 720,
    9: 1080,
    10: 1800,
    11: 3600,
    12: 7200,
}


def get_crafting_drug_cost_days(grade_id: Any, grade_name: Any = "") -> int:
    grade_order = int(get_grade_visual(grade_id, grade_name)["order"])
    return CRAFTING_DRUG_COST_DAYS_BY_GRADE_ORDER.get(grade_order, 3)


def get_grade_visual(grade_id: Any, grade_name: Any = "") -> dict[str, Any]:
    try:
        normalized_id = int(grade_id or 0)
    except (TypeError, ValueError):
        normalized_id = 0
    definition = GRADE_DEFINITIONS.get(normalized_id)
    if definition is not None:
        return dict(definition)
    return {
        "name": str(grade_name or "未命名"),
        "order": 10_000 + normalized_id,
        "color_index": 0,
        "color_hex": "#757575",
    }
