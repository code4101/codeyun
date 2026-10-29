import json
import sqlite3

from backend.api import wechat_bots
from backend.app import app
from backend.core.access.auth import get_current_user_from_token, get_optional_current_user_from_token
from backend.core.messaging.wechat_bot_overview import build_rows
from backend.models import User


def _build_root(tmp_path):
    root = tmp_path / "wechat-agent"
    root.mkdir()
    (root / "config.json").write_text(json.dumps({"hooks": [
        {"key": "g1", "name": "测试群", "kind": "group", "account_id": "a", "chat_id": "1@chatroom",
         "processor": "claude", "message_routing": {"enabled": True}, "wake_mode": "mentions"},
        {"key": "p1", "title": "老友", "kind": "private", "account_id": "a", "chat_id": "wxid_x",
         "processor": "lingnet", "enabled": False},
    ]}), encoding="utf-8")
    (root / "direct.json").write_text(json.dumps({"api_key": "sk-secret", "chats": [
        {"key": "d1", "title": "直连群", "kind": "group", "agent": "cx", "cwd": "C:/work", "wake_minutes": 6},
    ]}), encoding="utf-8")
    conn = sqlite3.connect(root / "events.sqlite")
    conn.executescript(
        "CREATE TABLE hooks(key TEXT, status TEXT, last_error TEXT);"
        "CREATE TABLE inbox(account_id TEXT, chat_id TEXT, timestamp REAL);"
        "CREATE TABLE outbox(hook_key TEXT, status TEXT, created_at REAL);"
        "INSERT INTO hooks VALUES('g1','failed','boom\nmore');"
        "INSERT INTO inbox VALUES('a','1@chatroom',1700000000);"
    )
    conn.commit()
    conn.close()
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"env": {"ANTHROPIC_MODEL": "claude-x", "ANTHROPIC_AUTH_TOKEN": "tok"}}), encoding="utf-8")
    codex = tmp_path / "config.toml"
    codex.write_text('model = "gpt-y"\n', encoding="utf-8")
    return root, settings, codex


def test_build_rows_merges_sources_without_secrets(tmp_path):
    root, settings, codex = _build_root(tmp_path)
    rows = build_rows(root, claude_settings=settings, codex_config=codex)

    assert [r["name"] for r in rows] == ["测试群", "老友", "直连群"]
    failed = rows[0]
    assert failed["status"] == "失败：boom"
    assert failed["model"] == "Claude（claude-x）"
    assert failed["router"] == "qwen3.5:4b（本地）"
    assert failed["wake"] == "仅 @"
    assert failed["last_message_at"]
    assert rows[1]["enabled"] == "否" and rows[1]["model"] == "转交 Mac 灵网" and rows[1]["chat_type"] == "私聊"
    direct = rows[2]
    assert direct["system"] == "直连" and direct["model"] == "GPT（gpt-y）"
    assert direct["router"] == "唤醒判断 qwen3.5:4b（6 分钟）" and direct["cwd"] == "C:/work"
    dumped = json.dumps(rows, ensure_ascii=False)
    for secret in ("sk-secret", "tok", "wxid_x", "1@chatroom"):
        assert secret not in dumped


def test_build_rows_tolerates_missing_files(tmp_path):
    assert build_rows(tmp_path / "none", claude_settings=tmp_path / "x", codex_config=tmp_path / "y") == []


def test_wechat_bots_api_requires_admin(client, tmp_path, monkeypatch):
    root, settings, codex = _build_root(tmp_path)
    monkeypatch.setattr(wechat_bots, "default_rows",
                        lambda: build_rows(root, claude_settings=settings, codex_config=codex))
    admin = User(id=1, username="admin", hashed_password="pw", is_active=True, is_superuser=True)
    member = User(id=2, username="m", hashed_password="pw", is_active=True, is_superuser=False)
    try:
        app.dependency_overrides[get_current_user_from_token] = lambda: admin
        app.dependency_overrides[get_optional_current_user_from_token] = lambda: admin
        resp = client.get("/api/wechat-bots")
        xlsx = client.get("/api/wechat-bots/xlsx")
        app.dependency_overrides[get_current_user_from_token] = lambda: member
        app.dependency_overrides[get_optional_current_user_from_token] = lambda: member
        denied = client.get("/api/wechat-bots")
    finally:
        app.dependency_overrides.pop(get_current_user_from_token, None)
        app.dependency_overrides.pop(get_optional_current_user_from_token, None)

    assert resp.status_code == 200 and len(resp.json()["rows"]) == 3
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"
    assert denied.status_code == 403


def _editable_root(tmp_path, monkeypatch):
    from backend.core.messaging import wechat_agent
    root = tmp_path / "edit"
    root.mkdir()
    monkeypatch.setattr(wechat_agent, "agent_root", lambda: root)
    account = wechat_agent.ATTENDANCE_ACCOUNT
    legacy = {"enabled": True, "zz_extra": {"keep": [1, 2]}, "accounts": [account], "hooks": [
        {"key": "gen", "name": "通用群", "domain": "general", "description": "测试", "account_id": account,
         "chat_id": "111@chatroom", "processor": "codex", "custom": "保留"},
        {"key": "gen2", "name": "通用群2", "domain": "general", "description": "测试", "account_id": account,
         "chat_id": "222@chatroom", "processor": "codex"},
    ]}
    (root / "config.json").write_text(json.dumps(legacy, ensure_ascii=False, indent=2), encoding="utf-8")
    direct = {"chats": [{"key": "direct-333", "account_id": account, "chat_id": "333@chatroom", "kind": "group",
                         "title": "直连", "bot_name": "机器人", "cwd": str(tmp_path),
                         "session_id": "00000000-0000-4000-8000-000000000001", "agent": "cc", "wake_minutes": 6}],
              "model": None}
    (root / "direct.json").write_text(json.dumps(direct, ensure_ascii=False, indent=2), encoding="utf-8")
    return root


def _ids(root, tmp_path):
    rows = build_rows(root, claude_settings=tmp_path / "x", codex_config=tmp_path / "y")
    return {r["name"]: r["id"] for r in rows}, rows


def test_update_entry_writes_only_that_field(tmp_path, monkeypatch):
    from backend.core.messaging.wechat_bot_overview import update_entry
    root = _editable_root(tmp_path, monkeypatch)
    ids, _ = _ids(root, tmp_path)
    before = json.loads((root / "config.json").read_text(encoding="utf-8"))
    reloads = []

    assert update_entry(root, ids["通用群"], "wake_mode", "default", reload=lambda: reloads.append(1)) == {"changed": False}
    result = update_entry(root, ids["通用群"], "wake_mode", "mentions", reload=lambda: reloads.append(1) or "ok")

    after = json.loads((root / "config.json").read_text(encoding="utf-8"))
    assert result == {"changed": True, "reload": "ok"} and reloads == [1]
    before["hooks"][0]["wake_mode"] = "mentions"
    assert after == before and list(after) == list(before) and list(after["hooks"][0])[:-1] == list(before["hooks"][0])[:-1]
    assert not (root / "config.tmp").exists()

    update_entry(root, ids["直连"], "wake_minutes", 0)
    chat = json.loads((root / "direct.json").read_text(encoding="utf-8"))["chats"][0]
    assert chat["wake_minutes"] == 0 and chat["session_id"].endswith("1")
    update_entry(root, ids["直连"], "agent", "cx")
    chat = json.loads((root / "direct.json").read_text(encoding="utf-8"))["chats"][0]
    assert chat["agent"] == "cx" and not chat["session_id"].endswith("0001")


def test_update_entry_rejects_invalid_values(tmp_path, monkeypatch):
    import pytest
    from backend.core.messaging.wechat_bot_overview import EditError, update_entry
    root = _editable_root(tmp_path, monkeypatch)
    ids, _ = _ids(root, tmp_path)
    original = (root / "config.json").read_text(encoding="utf-8")
    for row, field, value in [("通用群", "processor", "gpt"), ("通用群", "chat_id", "x"), ("通用群", "enabled", "yes"),
                              ("通用群", "processor", "lingnet"), ("直连", "wake_minutes", 61),
                              ("直连", "agent", "codex"), ("直连", "cwd", str(tmp_path / "missing"))]:
        with pytest.raises(EditError):
            update_entry(root, ids[row], field, value, reload=lambda: None)
    assert (root / "config.json").read_text(encoding="utf-8") == original

    conn = sqlite3.connect(root / "direct.sqlite")
    conn.executescript("CREATE TABLE turns(id INTEGER PRIMARY KEY, chat_key TEXT, status TEXT, error TEXT);"
                       "INSERT INTO turns(chat_key,status) VALUES('direct-333','running');")
    conn.commit()
    conn.close()
    with pytest.raises(EditError, match="正在处理"):
        update_entry(root, ids["直连"], "agent", "cx")


def test_save_order_persists_across_files(tmp_path, monkeypatch):
    import pytest
    from backend.core.messaging.wechat_bot_overview import EditError, save_order
    root = _editable_root(tmp_path, monkeypatch)
    ids, _ = _ids(root, tmp_path)
    save_order(root, [ids["直连"], ids["通用群2"], ids["通用群"]])
    _, rows = _ids(root, tmp_path)
    assert [r["name"] for r in rows] == ["直连", "通用群2", "通用群"]
    assert json.loads((root / "config.json").read_text(encoding="utf-8"))["zz_extra"] == {"keep": [1, 2]}
    with pytest.raises(EditError):
        save_order(root, [ids["直连"]])


def test_wechat_bots_write_api(client, tmp_path, monkeypatch):
    root = _editable_root(tmp_path, monkeypatch)
    ids, _ = _ids(root, tmp_path)
    monkeypatch.setattr(wechat_bots.overview, "default_root", lambda: root)
    admin = User(id=1, username="admin", hashed_password="pw", is_active=True, is_superuser=True)
    try:
        app.dependency_overrides[get_current_user_from_token] = lambda: admin
        app.dependency_overrides[get_optional_current_user_from_token] = lambda: admin
        bad = client.patch(f"/api/wechat-bots/{ids['直连']}", json={"field": "agent", "value": "gpt"})
        ok = client.patch(f"/api/wechat-bots/{ids['直连']}", json={"field": "enabled", "value": False})
        order = client.put("/api/wechat-bots/order", json={"ids": [ids["直连"], ids["通用群"], ids["通用群2"]]})
    finally:
        app.dependency_overrides.pop(get_current_user_from_token, None)
        app.dependency_overrides.pop(get_optional_current_user_from_token, None)
    assert bad.status_code == 400 and "agent" in bad.json()["detail"]
    assert ok.status_code == 200 and ok.json() == {"changed": True}
    assert order.status_code == 200


def test_group_written_back_without_reload(tmp_path, monkeypatch):
    from backend.core.messaging.wechat_bot_overview import EditError, update_entry
    import pytest
    root = _editable_root(tmp_path, monkeypatch)
    ids, _ = _ids(root, tmp_path)
    legacy_before = json.loads((root / "config.json").read_text(encoding="utf-8"))
    reloads = []

    assert update_entry(root, ids["通用群"], "group", " 考勤 ", reload=lambda: reloads.append(1)) == {"changed": True}
    assert update_entry(root, ids["直连"], "group", "考勤") == {"changed": True}
    assert update_entry(root, ids["通用群"], "group", "考勤", reload=lambda: reloads.append(1)) == {"changed": False}
    after = json.loads((root / "config.json").read_text(encoding="utf-8"))
    legacy_before["hooks"][0]["group"] = "考勤"
    assert after == legacy_before and reloads == []
    _, rows = _ids(root, tmp_path)
    assert {r["name"]: r["group"] for r in rows} == {"通用群": "考勤", "通用群2": "", "直连": "考勤"}

    update_entry(root, ids["通用群"], "group", "", reload=lambda: reloads.append(1))
    assert "group" not in json.loads((root / "config.json").read_text(encoding="utf-8"))["hooks"][0]
    with pytest.raises(EditError):
        update_entry(root, ids["直连"], "group", "长" * 41)
    with pytest.raises(EditError):
        update_entry(root, ids["直连"], "group", 3)
    assert reloads == []


def test_group_order_persists_and_groups_rows(tmp_path, monkeypatch):
    import pytest
    from backend.core.messaging.wechat_bot_overview import (EditError, grouped_rows, load_group_order,
                                                            rows_to_xlsx, save_group_order, update_entry)
    root = _editable_root(tmp_path, monkeypatch)
    ids, _ = _ids(root, tmp_path)
    update_entry(root, ids["通用群"], "group", "凡修", reload=lambda: None)
    update_entry(root, ids["直连"], "group", "考勤")
    assert load_group_order(root) == []
    save_group_order(root, ["考勤", "凡修"])
    assert load_group_order(root) == ["考勤", "凡修"]
    _, rows = _ids(root, tmp_path)
    assert [r["name"] for r in grouped_rows(rows, load_group_order(root))] == ["直连", "通用群", "通用群2"]
    assert rows_to_xlsx(rows)[:2] == b"PK"
    for bad in (["考勤", "考勤"], [""], "考勤"):
        with pytest.raises(EditError):
            save_group_order(root, bad)
    assert load_group_order(root) == ["考勤", "凡修"]
