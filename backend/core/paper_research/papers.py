"""论文库接口：/api/data-platform/papers 列出所有论文（合集 + 每篇的元信息、质量指标、有没有网页版），
/papers/<id>/… 给单篇的 PDF、PDF 对照译文、网页版中英对照及图片、参考文献。论文 id 和目录见 paper_library.py。

各文件的生成脚本在 scripts/computer_use/boards/：fetch_papers.py（PDF、paper.meta.json）、translate_papers.py（paper.zh.json）、
paper_html.py（paper_html/doc.json + 图片）、paper_refs.py（paper_html/refs.json、sources/refs/<序号>.pdf）、paper_metrics.py（paper_metrics.json）。
"""

from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image

from backend.core.access.feature_access_guard import require_feature_access_dependency
from .settings import get_settings
from backend.models import User

from .paper_library import UnknownPaper, collections, key_by_arxiv, paper_dir
from . import pdf_html
from .people import people_for_paper, institution_name
from .paper_metadata import enrich_document

FEATURE_KEY = "paper-research.papers"
guard = Depends(require_feature_access_dependency(FEATURE_KEY))
router = APIRouter(prefix="/papers", tags=["papers"])


def sources(key: str) -> Path:
    try:
        return paper_dir(key) / "sources"
    except UnknownPaper:
        raise HTTPException(404, "没有这篇论文") from None


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def meta(key: str) -> dict[str, Any] | None:
    """paper.meta.json（arXiv 元信息、正式发表位置）带上论文本身的质量指标 metrics、作者和单位的中文名 people。"""
    src = sources(key)
    m = _json(src / "paper.meta.json")
    if m is not None:
        m["metrics"] = (_json(src / "paper_metrics.json") or {}).get("self")
        affiliations = [
            name for name in enrich_document(_json(src / 'paper_html' / 'doc.json') or {}, src / 'paper_html' / 'arxiv.html').get('affiliations', [])
            if institution_name(name) is not None
        ]
        m["people"] = people_for_paper(key, m.get('authors', []), affiliations, _json(src / "paper_people.json"))
    return m


@lru_cache(maxsize=256)
def _zh_title(path: str, mtime: float) -> str:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    title = next((b for b in doc["blocks"] if b["t"] == "title"), None)
    return re.sub(r"<[^>]+>", "", (title or {}).get("zh") or "").strip()


def summary(key: str) -> dict[str, Any]:
    src = sources(key)
    doc = src / "paper_html" / "doc.json"
    return {"has_pdf": (src / "paper.pdf").exists(), "has_html": doc.exists(), "meta": meta(key),
            "title_zh": _zh_title(str(doc), doc.stat().st_mtime) if doc.exists() else ""}


@router.get("")
def list_papers(user: Optional[User] = guard) -> dict[str, Any]:
    out = []
    for c in collections():
        out.append({**c, "papers": [{**p, **summary(p["id"])} for p in c["papers"]]})
    return {"collections": out}


@router.post("/html/build-missing")
def build_missing_html(force: bool = False, limit: int = 20, user: Optional[User] = guard) -> dict[str, Any]:
    """补齐 PDF 可读但尚无网页版的论文。

    默认跳过已有 doc.json，避免覆盖更成熟的 arXiv HTML；单次最多处理 100 篇。
    """
    return {"items": pdf_html.build_missing(force=force, limit=max(1, min(limit, 100)))}


@router.get("/{key}/html/build")
def get_html_build(key: str, user: Optional[User] = guard) -> dict[str, Any]:
    """报告 PDF 转网页的缓存与最近一次构建状态。"""
    source = sources(key)
    stats = pdf_html.manifest_for(source / "paper_html")
    return {
        "has_pdf": (source / "paper.pdf").is_file(),
        "has_html": (source / "paper_html" / "doc.json").is_file(),
        "manifest": stats,
    }


@router.post("/{key}/html/build")
def build_html(key: str, force: bool = False, user: Optional[User] = guard) -> dict[str, Any]:
    """用本地版面解析器把这篇 PDF 转成现有 doc.json。"""
    try:
        return pdf_html.build_paper_html(key, force=force)
    except FileNotFoundError as exc:
        raise HTTPException(404, "这篇论文还没有本地 PDF") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/{key}")
def get_paper(key: str, user: Optional[User] = guard) -> dict[str, Any]:
    for c in collections():
        for p in c["papers"]:
            if p["id"] == key:
                return {**p, "collection": {k: c[k] for k in ("id", "name")}, **summary(key)}
    raise HTTPException(404, "没有这篇论文")


@router.get("/{key}/pdf")
def get_pdf(key: str, user: Optional[User] = guard) -> FileResponse:
    path = sources(key) / "paper.pdf"
    if not path.exists():
        raise HTTPException(404, "这篇论文还没下载")
    return FileResponse(path, media_type="application/pdf", content_disposition_type="inline", filename=f"{key}.pdf")


@router.get("/{key}/zh")
def get_zh(key: str, user: Optional[User] = guard) -> FileResponse:
    """PDF 按段落的中文对照（translate_papers.py），没译就 404。"""
    path = sources(key) / "paper.zh.json"
    if not path.exists():
        raise HTTPException(404, "这篇论文还没翻译")
    return FileResponse(path, media_type="application/json")


@router.get("/{key}/html")
def get_html(key: str, user: Optional[User] = guard) -> JSONResponse:
    """网页版拆成的中英对照块（paper_html.py）。"""
    path = sources(key) / "paper_html" / "doc.json"
    if not path.exists():
        raise HTTPException(404, "这篇论文还没转成网页")
    doc = enrich_document(json.loads(path.read_text('utf-8')), path.with_name('arxiv.html'))
    # PDF extraction can mistake author lines and email addresses for institutions.
    # Filter only the response; the original extraction stays intact on disk.
    doc['affiliations'] = [name for name in doc.get('affiliations', []) if institution_name(name) is not None]
    return JSONResponse(doc, headers={"Cache-Control": "no-cache"})


DISPLAY_WIDTH = 1600  # 正文栏再宽、再高清的屏也用不到更宽
DISPLAY_BYTES = 300_000


def display_copy(path: Path) -> Path:
    """正文里显示用的图：宽过 DISPLAY_WIDTH 或大过 DISPLAY_BYTES 的位图转成 WebP（最宽 DISPLAY_WIDTH），
    缓存在运行数据目录、按原图路径 + 修改时间 + 大小命名，原图改了自动重做。论文图常有几 MB 的截图，经公网隧道（约 100KB/s）要取近一分钟。"""
    if path.suffix.lower() not in {".png", ".jpg", ".jpeg"} or path.stat().st_size <= DISPLAY_BYTES:
        return path
    st = path.stat()
    tag = hashlib.sha1(f"{path}|{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest()[:16]
    out = get_settings().data_dir / "cache" / "paper-img" / f"{tag}.webp"
    if out.is_file():
        return out if out.stat().st_size < st.st_size else path
    try:
        with Image.open(path) as im:
            im.load()
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGBA" if "transparency" in im.info or im.mode in ("LA", "P") else "RGB")
            if im.width > DISPLAY_WIDTH:
                im = im.resize((DISPLAY_WIDTH, round(im.height * DISPLAY_WIDTH / im.width)), Image.Resampling.LANCZOS)
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".tmp")
            im.save(tmp, "WEBP", quality=82, method=4)
            tmp.replace(out)
    except (OSError, ValueError):
        return path
    return out if out.stat().st_size < st.st_size else path


@router.get("/{key}/html/assets/{asset:path}")
def get_asset(key: str, asset: str, full: bool = False, user: Optional[User] = guard) -> FileResponse:
    """论文网页版里的图。默认给压缩后的显示版（display_copy），看大图时 full=1 取原图；浏览器缓存一天。"""
    root = (sources(key) / "paper_html").resolve()
    path = (root / asset).resolve()
    if root not in path.parents or not path.is_file() or path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}:
        raise HTTPException(404, "没有这张图")
    shown = path if full else display_copy(path)
    return FileResponse(shown, media_type="image/webp" if shown.suffix == ".webp" else None, headers={"Cache-Control": "private, max-age=86400"})


@router.get("/{key}/refs")
def get_refs(key: str, user: Optional[User] = guard) -> dict[str, Any]:
    """参考文献的中文简介和原文出处（paper_refs.py），按引用块 id 索引；还没生成时为空。
    文献正好是站里某篇论文时带 paper（那篇的 id），读论文页把它链到那篇的阅读页。"""
    src = sources(key)
    refs = _json(src / "paper_html" / "refs.json") or {}
    metrics = (_json(src / "paper_metrics.json") or {}).get("refs") or {}
    site = key_by_arxiv()
    for k, r in refs.items():
        # Cached reference PDFs are optional; retain the online source link when
        # this instance has only reference metadata (e.g. a portable deployment).
        if r.get("pdf"):
            r["pdf"] = (src / "refs" / f"{r.get('n')}.pdf").is_file()
        r["metrics"] = metrics.get(k)  # 引用量、录用级别、获奖，悬停卡和文献列表显示勋章
        if site.get(r.get("arxiv")) not in (None, key):
            r["paper"] = site[r["arxiv"]]
    return refs


@router.get("/{key}/refs/{n}.pdf")
def get_ref_pdf(key: str, n: int, user: Optional[User] = guard) -> FileResponse:
    path = sources(key) / "refs" / f"{n}.pdf"
    if not path.is_file():
        raise HTTPException(404, "这篇文献没有下到 PDF")
    return FileResponse(path, media_type="application/pdf")

