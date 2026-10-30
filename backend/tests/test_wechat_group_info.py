from types import SimpleNamespace

import pytest

from backend.core.messaging import wechat_group_info as info

ROOM = "44577659873@chatroom"


def line(text, y, x=700):
    return {"text": text, "x": x, "y": y}


def test_panel_parser_reads_unset_text_and_missing():
    assert info.announcement_from_panel([line("群公告", 300), line("群主未设置", 330), line("备注", 380)]) == ""
    assert info.announcement_from_panel([line("备注", 400), line("仙府升级", 330), line("1、先升10级", 352), line("昨天20:34", 340, 625), line(">", 330, 930),
                                         line("群公告", 300)]) == "仙府升级\n1、先升10级"
    assert info.announcement_from_panel([line("群聊名称", 200)]) is None


def fake_storage(monkeypatch, found):
    calls = []
    storage = SimpleNamespace(sync_from_live=lambda **kw: calls.append("sync"),
                              group_announcement=lambda chat_id: found)
    monkeypatch.setattr("pyxllib.autogui.wechat_accounts.get_account_storage", lambda account_id: storage)
    return calls


def test_db_result_wins_and_gui_not_touched(monkeypatch):
    found = {"chat_id": ROOM, "text": "", "editor": "", "published_at": 0, "announcement_id": "", "source": "db"}
    calls = fake_storage(monkeypatch, found)
    assert info.group_announcement(ROOM, account_id="wxid_a", gui=lambda c: pytest.fail("gui used")) == found
    assert calls == ["sync"]


def test_gui_fallback_only_when_archive_lacks_group(monkeypatch):
    fake_storage(monkeypatch, None)
    with pytest.raises(LookupError):
        info.group_announcement(ROOM, account_id="wxid_a")
    assert info.group_announcement(ROOM, account_id="wxid_a", gui=lambda c: "公告预览")["source"] == "gui"
    with pytest.raises(LookupError):
        info.group_announcement(ROOM, account_id="wxid_a", gui=lambda c: None)
