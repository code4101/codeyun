"""读论文页的高亮笔记：每人每篇论文一份，存在运行数据目录 paper-highlights/<论文 id>/<用户名>.json。

一条高亮 = 论文块 id + 语言（en/zh）+ 选中的原文 + 是该块该语言里第几处同样的文字（0 起）+ 笔记。
前端整份读，按条增改删。"""

from __future__ import annotations

import json
import threading
from typing import Optional

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .settings import get_settings
from backend.models import User

from .papers import accepts_local_paper_snapshot, guard, sources

router = APIRouter(prefix="/papers", tags=["papers"])
HIGHLIGHTS_READ_MEDIA_TYPE = "application/vnd.codeyun.paper-highlights+json"
PRIVATE_READ_HEADERS = {"Cache-Control": "private, no-store"}


class Highlight(BaseModel):
    id: str = Field(max_length=40)
    block: str = Field(max_length=200)
    lang: str = Field(pattern="^(en|zh)$")
    text: str = Field(min_length=1, max_length=4000)
    n: int = Field(default=0, ge=0)
    note: str = Field(default="", max_length=20000)
    created_at: float = 0


def _path(key: str, user: Optional[User]):
    if user is None:
        raise HTTPException(401, "登录后才能做高亮笔记")
    sources(key)  # 不认识的论文 id 404
    return get_settings().data_dir / "paper-highlights" / key / f"{user.username}.json"


def get_highlights(key: str, user: Optional[User] = guard) -> dict:
    if user is None:
        return {"items": [], "editable": False}
    return {"items": _read(_path(key, user)), "editable": True}


@router.get("/{key}/highlights", response_model=dict)
def read_highlights(key: str, request: Request, response: Response, user: Optional[User] = guard) -> dict | JSONResponse:
    response.headers.update(PRIVATE_READ_HEADERS)
    if user is None or not accepts_local_paper_snapshot(request, HIGHLIGHTS_READ_MEDIA_TYPE):
        return get_highlights(key, user)
    path = _path(key, user)
    try:
        root = get_settings().data_dir
        relative = path.relative_to(root)
        canonical = path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        pass
    else:
        # Only the canonical per-account file can be opened by Node.
        if relative == canonical and relative.parts == ("paper-highlights", key, f"{user.username}.json"):
            return JSONResponse(
                {"path": relative.as_posix(), "editable": True},
                media_type=HIGHLIGHTS_READ_MEDIA_TYPE,
                headers=PRIVATE_READ_HEADERS,
            )
    return {"items": _read(path), "editable": True}


def _read(p) -> list[dict]:
    return json.loads(p.read_text("utf-8"))["items"] if p.exists() else []


def _write(p, items: list[dict]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"items": items}, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(p)


# 按条存取：同一人开着几个标签各自改，不会互相覆盖
_lock = threading.Lock()


@router.put("/{key}/highlights/{hid}")
def put_highlight(key: str, hid: str, body: Highlight, user: Optional[User] = guard) -> dict:
    if body.id != hid:
        raise HTTPException(400, "id 不一致")
    p = _path(key, user)
    with _lock:
        items = _read(p)
        at = next((i for i, h in enumerate(items) if h["id"] == hid), None)
        if at is None:
            items.append(body.model_dump())
        else:
            items[at] = body.model_dump()
        _write(p, items)
    return {"ok": True}


@router.delete("/{key}/highlights/{hid}")
def delete_highlight(key: str, hid: str, user: Optional[User] = guard) -> dict:
    p = _path(key, user)
    with _lock:
        _write(p, [h for h in _read(p) if h["id"] != hid])
    return {"ok": True}
