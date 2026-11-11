"""思考笔记：各项目页「思考笔记」的文章，每个项目一个笔记空间，文章是空间目录下的 Markdown 文件，目录可多层嵌套（树形目录）。

文章随源码入库：backend/standard/data_platform/data/notes/<空间>/**.md，标题取第一个「# 标题」，没有时取第一行；子目录即文件夹，可以是空的。
文件夹名、文件名可带「1-」这类序号前缀定顺序，页面上文件夹名不显示前缀。
页面上可直接新建、编辑、删除文章，建、改名、删除文件夹，拖动移动文章和文件夹（管理员），也可以直接改文件。新增空间在 SPACES 登记目录和页面权限。
"""

import os
import re
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session

from .auth import get_current_active_admin, get_optional_current_user
from backend.core.access.feature_access_guard import ensure_feature_access
from .auth import is_admin
from backend.db import get_session
from backend.models import User

from .settings import get_settings
NOTES_ROOT = get_settings().data_dir / "notes"
# 空间名 → 页面权限
SPACES: dict[str, str] = {
    "computer-use": "paper-research.computer-use",
}
LOCK = threading.Lock()
TITLE = re.compile(r"^# (.+)$", re.MULTILINE)
SLUG_PART = re.compile(r'^[^\\/:*?"<>|#%.\s][^\\/:*?"<>|#%]*$')
MAX_DEPTH = 8

router = APIRouter(prefix="/notes", tags=["notes"])


class NoteBody(BaseModel):
    markdown: str = Field(default="", max_length=2_000_000)
    # 新建时放进哪个文件夹（相对路径，可多层），空为根目录
    group: str = Field(default="", max_length=300)
    # 保存时带上读到的 updated_at，期间文件已被改过（另一个标签页或直接改了文件）则拒绝，避免互相覆盖
    base_updated_at: Optional[float] = None


class FolderBody(BaseModel):
    path: str = Field(max_length=300)


class MoveBody(BaseModel):
    # 文章用 slug（不带 .md），文件夹用相对路径；target 是移动后的完整路径，改名、换文件夹都用它
    kind: Literal["article", "folder"]
    source: str = Field(max_length=300)
    target: str = Field(max_length=300)


def space_dir(space: str) -> Path:
    return NOTES_ROOT / space


def _space(space: str, user: Optional[User], session: Session) -> Path:
    feature = SPACES.get(space)
    if feature is None:
        raise HTTPException(status_code=404, detail="没有这个笔记空间")
    ensure_feature_access(session, feature_key=feature, current_user=user)
    return space_dir(space)


def _article(root: Path, path: Path) -> dict[str, Any]:
    slug = path.relative_to(root).with_suffix("").as_posix()
    markdown = path.read_text(encoding="utf-8")
    return {
        "slug": slug,
        "group": slug.rpartition("/")[0],
        "title": note_title(markdown) or slug,
        "markdown": markdown,
        "updated_at": path.stat().st_mtime,
    }


def _natural(name: str) -> list[Any]:
    """按数字大小比较其中的数字，「10-」排在「2-」之后。"""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", name)]


def list_articles(root: Path) -> list[dict[str, Any]]:
    """同一文件夹按文件名排序（可用「1-」这类序号前缀定顺序），答疑（faq）放最前；目录树由前端按 group 组装，答疑之外文件夹排在文章之前。"""
    articles = [_article(root, p) for p in root.rglob("*.md") if not p.name.startswith(".")] if root.is_dir() else []
    return sorted(articles, key=lambda a: (a["group"], a["slug"].rpartition("/")[2] != "faq", _natural(a["slug"].rpartition("/")[2])))


def list_folders(root: Path) -> list[str]:
    """全部文件夹（含空的）的相对路径。"""
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_dir() and SLUG_PART.match(p.name)) if root.is_dir() else []


def _check_path(path: str, what: str) -> list[str]:
    parts = path.strip("/").split("/")
    if not path.strip("/") or not all(SLUG_PART.match(p) for p in parts) or len(parts) > MAX_DEPTH:
        raise HTTPException(status_code=400, detail=f"{what}名不能为空，不能以 . 开头，不能含 \\ : * ? \" < > | # % 等字符，最多 {MAX_DEPTH} 层")
    return parts


def _file(root: Path, slug: str) -> Path:
    parts = slug.split("/")
    if not all(SLUG_PART.match(p) for p in parts) or len(parts) > MAX_DEPTH:
        raise HTTPException(status_code=404, detail="文章不存在")
    return root.joinpath(*parts).with_suffix(".md")


def _slug_for(root: Path, group: str, title: str) -> str:
    name = re.sub(r'[\\/:*?"<>|#%\s]+', "-", title).strip("-.") or "未命名"
    base = f"{group}/{name}" if group else name
    slug, n = base, 2
    while _file(root, slug).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def note_title(markdown: str) -> str:
    """标题取第一个「# 标题」，没有时取第一行有字的内容（去掉 Markdown 标记）。"""
    match = TITLE.search(markdown)
    if match and match.group(1).strip():
        return match.group(1).strip()
    for line in markdown.splitlines():
        text = re.sub(r"<br\s*/?>|^[#>*+\-\s]+|[*_`\\]", "", line).strip()
        if text:
            return text
    return ""


def _require_title(markdown: str) -> str:
    title = note_title(markdown)
    if not title:
        raise HTTPException(status_code=400, detail="文章是空的")
    return title


@router.get("/{space}")
def get_notes(
    space: str,
    user: Optional[User] = Depends(get_optional_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    root = _space(space, user, session)
    return {"articles": list_articles(root), "folders": list_folders(root), "can_edit": is_admin(user)}


@router.post("/{space}")
def create_note(
    space: str,
    body: NoteBody,
    user: User = Depends(get_current_active_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    root = _space(space, user, session)
    title = _require_title(body.markdown)
    group = "/".join(_check_path(body.group, "文件夹")) if body.group.strip("/") else ""
    with LOCK:
        path = _file(root, _slug_for(root, group, title))
        _write_atomic(path, body.markdown)
        return _article(root, path)


@router.post("/{space}/folders")
def create_folder(
    space: str,
    body: FolderBody,
    user: User = Depends(get_current_active_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    root = _space(space, user, session)
    folder = root.joinpath(*_check_path(body.path, "文件夹"))
    with LOCK:
        if folder.exists():
            raise HTTPException(status_code=409, detail="已有同名文件夹或文章")
        folder.mkdir(parents=True)
    return {"folders": list_folders(root)}


@router.delete("/{space}/folders")
def delete_folder(
    space: str,
    path: str,
    user: User = Depends(get_current_active_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """只删空文件夹，里面的文章要先移走或删掉。"""
    root = _space(space, user, session)
    folder = root.joinpath(*_check_path(path, "文件夹"))
    with LOCK:
        if not folder.is_dir():
            raise HTTPException(status_code=404, detail="文件夹不存在")
        if any(folder.rglob("*.md")):
            raise HTTPException(status_code=409, detail="文件夹里还有文章，先移走或删掉")
        shutil.rmtree(folder)
    return {"folders": list_folders(root)}


@router.post("/{space}/move")
def move_entry(
    space: str,
    body: MoveBody,
    user: User = Depends(get_current_active_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """移动或改名文章、文件夹：target 是新的完整路径，目标已存在则拒绝。返回移动后的路径。"""
    root = _space(space, user, session)
    what = "文章" if body.kind == "article" else "文件夹"
    source_parts, target_parts = _check_path(body.source, what), _check_path(body.target, what)
    if body.kind == "article":
        source, target = root.joinpath(*source_parts).with_suffix(".md"), root.joinpath(*target_parts).with_suffix(".md")
    else:
        source, target = root.joinpath(*source_parts), root.joinpath(*target_parts)
        if target_parts[: len(source_parts)] == source_parts:
            raise HTTPException(status_code=400, detail="不能把文件夹移到它自己里面")
    with LOCK:
        if not (source.is_file() if body.kind == "article" else source.is_dir()):
            raise HTTPException(status_code=404, detail=f"{what}不存在")
        if source == target:
            return {"path": "/".join(target_parts)}
        if target.exists():
            raise HTTPException(status_code=409, detail=f"目标位置已有同名{what}")
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, target)
    return {"path": "/".join(target_parts)}


@router.put("/{space}/{slug:path}")
def update_note(
    space: str,
    slug: str,
    body: NoteBody,
    user: User = Depends(get_current_active_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    root = _space(space, user, session)
    _require_title(body.markdown)
    path = _file(root, slug)
    with LOCK:
        if not path.is_file():
            raise HTTPException(status_code=404, detail="文章不存在")
        if body.base_updated_at is not None and abs(path.stat().st_mtime - body.base_updated_at) > 1e-6:
            raise HTTPException(status_code=409, detail="文章已在别处修改，请刷新后再改")
        _write_atomic(path, body.markdown)
        return _article(root, path)


@router.delete("/{space}/{slug:path}")
def delete_note(
    space: str,
    slug: str,
    user: User = Depends(get_current_active_admin),
    session: Session = Depends(get_session),
) -> dict[str, bool]:
    root = _space(space, user, session)
    path = _file(root, slug)
    with LOCK:
        if not path.is_file():
            raise HTTPException(status_code=404, detail="文章不存在")
        path.unlink()
    return {"ok": True}
