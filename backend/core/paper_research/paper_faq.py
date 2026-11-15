"""论文 FAQ：保存经过整理的问答快照与来源，和会话历史独立。

每篇论文的 sources/paper_faq.json 是唯一内容来源，所有有论文阅读权限的人可读，
管理员可编辑。研发可通过 list_entries/save_entry/delete_entry 公共接口维护，
无需拼文件路径。逐条写入、跨进程锁和版本检查避免多窗口互相覆盖。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException
from filelock import FileLock
from pydantic import BaseModel, Field, field_validator

from backend.models import User
from .auth import is_admin
from .papers import guard, sources

router = APIRouter(prefix="/papers", tags=["paper-faq"])


class FaqSource(BaseModel):
    ai: str = Field(default="", max_length=100)
    session: str = Field(default="", max_length=200)
    message_id: str = Field(default="", max_length=200)
    question_message_id: str = Field(default="", max_length=200)


class FaqBody(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    answer: str = Field(min_length=1, max_length=100_000)
    evidence: str = Field(default="", max_length=4000)
    source: FaqSource = Field(default_factory=FaqSource)
    base_version: Optional[str] = None

    @field_validator("question", "answer")
    @classmethod
    def require_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("问题和回答不能为空")
        return value


def list_entries(key: str) -> list[dict]:
    """读取论文的精选问答；文件损坏时显式报错，禁止当空列表覆盖。"""
    path = sources(key) / "paper_faq.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))["items"]


def save_entry(key: str, body: FaqBody, entry_id: str | None = None) -> dict:
    """新增或更新问答。更新必须提供读到的 base_version；重复收藏同一消息返回已有条目。"""
    return _mutate(key, entry_id, body=body)


def delete_entry(key: str, entry_id: str, base_version: str) -> None:
    """只删除指定版本，其他窗口已修改则返回 409。"""
    _mutate(key, entry_id, delete_version=base_version)


def _mutate(key: str, entry_id: str | None, *, body: FaqBody | None = None, delete_version: str = "") -> dict:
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
                return existing
        if body:
            now = datetime.now(timezone.utc).isoformat()
            entry = {
                **body.model_dump(exclude={"base_version"}),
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
        raise HTTPException(403, "只有管理员可以整理 FAQ")


@router.get("/{key}/faq")
def get_faq(key: str, user: Optional[User] = guard) -> dict:
    return {"items": list_entries(key), "editable": is_admin(user)}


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
