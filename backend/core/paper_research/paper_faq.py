"""论文 FAQ 与正文讲解：共用问答快照，通过 in_faq 和 anchors 提供两种索引。

每篇论文的 sources/paper_faq.json 是唯一内容来源，所有有论文阅读权限的人可读，
管理员可编辑。研发可通过 list_entries/save_entry/delete_entry 公共接口维护，
无需拼文件路径。逐条写入、跨进程锁和版本检查避免多窗口互相覆盖。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from filelock import FileLock
from pydantic import BaseModel, Field, field_validator

from backend.models import User
from .auth import is_admin
from .papers import accepts_local_paper_snapshot, guard, sources
from .settings import get_settings

router = APIRouter(prefix="/papers", tags=["paper-faq"])
FAQ_READ_MEDIA_TYPE = "application/vnd.codeyun.paper-faq+json"


class FaqSource(BaseModel):
    ai: str = Field(default="", max_length=100)
    session: str = Field(default="", max_length=200)
    message_id: str = Field(default="", max_length=200)
    question_message_id: str = Field(default="", max_length=200)


class PaperAnchor(BaseModel):
    block: str = Field(min_length=1, max_length=300)
    excerpt: str = Field(default="", max_length=1000)


class FaqBody(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    answer: str = Field(min_length=1, max_length=100_000)
    evidence: str = Field(default="", max_length=4000)
    source: FaqSource = Field(default_factory=FaqSource)
    base_version: Optional[str] = None
    in_faq: bool = True
    anchors: list[PaperAnchor] = Field(default_factory=list, max_length=100)

    @field_validator("question", "answer")
    @classmethod
    def require_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("问题和回答不能为空")
        return value


def list_entries(key: str) -> list[dict]:
    """读取全部问答快照（含仅挂正文的条目）；文件损坏时禁止当空列表覆盖。"""
    path = sources(key) / "paper_faq.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))["items"]


def save_entry(key: str, body: FaqBody, entry_id: str | None = None) -> dict:
    """新增或更新问答。更新必须提供读到的 base_version；重复收藏同一消息返回已有条目。"""
    return _mutate(key, entry_id, body=body)


def delete_entry(key: str, entry_id: str, base_version: str) -> None:
    """移除 FAQ 索引，保留正文仍引用的条目；版本冲突返回 409。"""
    _mutate(key, entry_id, delete_version=base_version)


class AttachmentBody(BaseModel):
    entry: FaqBody
    block: str = Field(min_length=1, max_length=300)


def attach_entry(key: str, body: AttachmentBody) -> dict:
    """将回答关联到真实正文块；同一消息共用一份内容，重复关联幂等。"""
    path = sources(key) / "paper_html" / "doc.json"
    if not path.is_file():
        raise HTTPException(404, "这篇论文还没有可关联的正文")
    doc = json.loads(path.read_text(encoding="utf-8"))
    block = next((b for b in doc["blocks"] if b["id"] == body.block and b["t"] in ("p", "h", "fig", "table")), None)
    if block is None:
        raise HTTPException(404, "正文段落不存在，请重新选择")
    from bs4 import BeautifulSoup
    excerpt = BeautifulSoup(block.get("en") or block.get("text") or "", "html.parser").get_text(" ", strip=True)[:1000]
    return _mutate(key, None, body=body.entry, attach_anchor={"block": body.block, "excerpt": excerpt})


def detach_entry(key: str, entry_id: str, block: str, base_version: str) -> dict:
    """移除一处关联；保留 FAQ 或其他段落仍在引用的内容。"""
    return _mutate(key, entry_id, delete_version=base_version, detach_block=block)


def _mutate(key: str, entry_id: str | None, *, body: FaqBody | None = None, delete_version: str = "", attach_anchor: dict | None = None, detach_block: str = "") -> dict:
    path = sources(key) / "paper_faq.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path.with_suffix(".lock")), timeout=10):
        items = list_entries(key)
        old = next((item for item in items if item["id"] == entry_id), None)
        if entry_id:
            if old is None:
                raise HTTPException(404, "问答不存在")
            version = body.base_version if body else delete_version
            if version != old["version"]:
                raise HTTPException(409, "问答已在别处修改，请重新打开后编辑")
        elif body and body.source.message_id:
            identity = ("ai", "session", "message_id")
            existing = next((item for item in items if all(
                item.get("source", {}).get(field, "") == getattr(body.source, field) for field in identity
            )), None)
            if existing:
                if not attach_anchor:
                    # 收藏原本只挂正文的条目：同一内容进入 FAQ，不复制正文快照。
                    if existing.get("in_faq", True) or not body.in_faq:
                        return existing
                    body = FaqBody(**{**existing, "in_faq": True})
                old, entry_id = existing, existing["id"]
        if attach_anchor and old and any(a["block"] == attach_anchor["block"] for a in old.get("anchors", [])):
            return old
        if attach_anchor and old and len(old.get("anchors", [])) >= 100:
            raise HTTPException(400, "同一条讲解最多关联 100 处正文")
        if detach_block:
            remaining = [a for a in old.get("anchors", []) if a["block"] != detach_block]
            if remaining or old.get("in_faq", True):
                body = FaqBody(**{**old, "anchors": remaining})
            else:
                body = None
        elif body is None and old and old.get("anchors"):
            # 删除 FAQ 索引不应顺带删除正文仍在引用的讲解。
            body = FaqBody(**{**old, "in_faq": False})
        if body:
            now = datetime.now(timezone.utc).isoformat()
            content = body.model_dump(exclude={"base_version"})
            if old:
                for field in ("anchors", "in_faq"):
                    if field not in body.model_fields_set:
                        content[field] = old.get(field, [] if field == "anchors" else True)
            if attach_anchor:
                if old:
                    content = {field: old.get(field, content[field]) for field in content}
                content["anchors"] = [*content.get("anchors", []), attach_anchor]
            entry = {
                **content,
                "id": entry_id or uuid.uuid4().hex,
                "version": uuid.uuid4().hex,
                "created_at": old["created_at"] if old else now,
                "updated_at": now,
            }
            items = [entry if item["id"] == entry_id else item for item in items] if old else [entry, *items]
        else:
            entry = {}
            items = [item for item in items if item["id"] != entry_id]
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"items": items}, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        return entry


def _require_editor(user: Optional[User]) -> None:
    if not is_admin(user):
        raise HTTPException(403, "只有管理员可以整理问答和讲解")


@router.get("/{key}/faq", response_model=dict)
def get_faq(key: str, request: Request, user: Optional[User] = guard) -> dict | JSONResponse:
    editable = is_admin(user)
    if accepts_local_paper_snapshot(request, FAQ_READ_MEDIA_TYPE):
        path = sources(key) / "paper_faq.json"
        try:
            relative = path.resolve().relative_to(get_settings().data_dir.resolve())
        except (OSError, ValueError):
            pass
        else:
            return JSONResponse(
                {"path": relative.as_posix(), "editable": editable},
                media_type=FAQ_READ_MEDIA_TYPE,
                headers={"Cache-Control": "private, no-store"},
            )
    return {"items": list_entries(key), "editable": editable}


@router.post("/{key}/faq")
def create_faq(key: str, body: FaqBody, user: Optional[User] = guard) -> dict:
    _require_editor(user)
    return save_entry(key, body)


@router.put("/{key}/faq/{entry_id}")
def update_faq(key: str, entry_id: str, body: FaqBody, user: Optional[User] = guard) -> dict:
    _require_editor(user)
    return save_entry(key, body, entry_id)


@router.delete("/{key}/faq/{entry_id}")
def remove_faq(key: str, entry_id: str, base_version: str, user: Optional[User] = guard) -> dict:
    _require_editor(user)
    delete_entry(key, entry_id, base_version)
    return {"ok": True}


@router.post("/{key}/attachments")
def create_attachment(key: str, body: AttachmentBody, user: Optional[User] = guard) -> dict:
    _require_editor(user)
    return attach_entry(key, body)


@router.delete("/{key}/attachments/{entry_id}/{block}")
def remove_attachment(key: str, entry_id: str, block: str, base_version: str, user: Optional[User] = guard) -> dict:
    _require_editor(user)
    return detach_entry(key, entry_id, block, base_version)
