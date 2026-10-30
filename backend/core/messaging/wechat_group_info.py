"""Read-only WeChat group info: announcement from the account archive, GUI as fallback."""
from __future__ import annotations

from typing import Any, Callable

UNSET_TEXT = "群主未设置"
PANEL_LABELS = {"备注", "我在本群的昵称", "群二维码", "查找聊天内容", "消息免打扰", "群聊名称"}


def announcement_from_panel(lines: list[dict]) -> str | None:
    """Pick the announcement preview from chat-info panel OCR lines.

    Lines in the label's column between "群公告" and the next panel label.
    None when the label is absent; "" when WeChat shows it is unset.
    """
    lines = sorted(lines, key=lambda line: (line["y"], line["x"]))
    starts = [i for i, line in enumerate(lines) if line["text"].strip() == "群公告"]
    if len(starts) != 1:
        return None
    left = lines[starts[0]]["x"] - 12  # the panel column; chat timestamps sit further left
    body = []
    for line in lines[starts[0] + 1:]:
        text = line["text"].strip()
        if line["x"] < left or text in {">", "›"}:
            continue
        if text in PANEL_LABELS:
            break
        body.append(text)
    text = "\n".join(t for t in body if t)
    return "" if text == UNSET_TEXT else text


def group_announcement(chat_id: str, *, account_id: str, refresh: bool = True,
                       gui: Callable[[str], str | None] | None = None) -> dict[str, Any]:
    """Read one group's announcement without modifying anything.

    The account archive is authoritative (full text, editor, edit time). Only
    when it has no row for the group and ``gui`` is given, ``gui(chat_id)``
    returns the info-panel preview (possibly truncated) as source "gui".
    """
    from pyxllib.autogui.wechat_accounts import get_account_storage

    storage = get_account_storage(account_id)
    if refresh:
        storage.sync_from_live(export_media=False)
    found = storage.group_announcement(chat_id)
    if found is not None:
        return found
    if gui is None:
        raise LookupError(f"账号归档中没有群 {chat_id} 的公告记录")
    text = gui(chat_id)
    if text is None:
        raise LookupError(f"群信息侧栏未识别到群 {chat_id} 的公告")
    return {"chat_id": chat_id, "text": text, "editor": "", "published_at": 0,
            "announcement_id": "", "source": "gui"}
