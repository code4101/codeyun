import json

import pytest

from backend.core.fanxiu.activity import wanbao_draw_receipts as receipts


def test_reused_activity_id_only_counts_current_occurrence_receipts(tmp_path, monkeypatch):
    path = tmp_path / "receipts.json"
    monkeypatch.setattr(receipts, "_path", lambda: path)
    legacy_grand_prize = {
        "activity_id": 712,
        "created_at": "2026-10-19T21:58:34+08:00",
        "status": "verified",
        "effect": {"draw_count": 1, "grand_prize_count": 1},
    }
    path.write_text(json.dumps([legacy_grand_prize]), encoding="utf-8")
    before = {
        "activity_id": 712,
        "occurrence_start": "2026-12-21T00:00:10+08:00",
        "captured_at": "2026-12-21T03:43:53+08:00",
        "currency": 117,
        "progress": 0,
        "grand_prize_hits": 0,
    }
    assert receipts.begin_wanbao_single_draw(before)["status"] == "pending"
    with pytest.raises(RuntimeError, match="尚未结算"):
        receipts.begin_wanbao_single_draw(before)

    current_grand_prize = {
        **legacy_grand_prize,
        "created_at": before["occurrence_start"],
    }
    path.write_text(json.dumps([legacy_grand_prize, current_grand_prize]), encoding="utf-8")
    with pytest.raises(RuntimeError, match="当期首个大奖"):
        receipts.begin_wanbao_single_draw(before)
