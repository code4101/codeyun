"""论文库接口：/api/data-platform/papers 列出所有论文（合集 + 每篇的元信息、质量指标、有没有网页版），
/papers/<id>/… 给单篇的 PDF、PDF 对照译文、网页版中英对照及图片、参考文献。论文 id 和目录见 paper_library.py。

各文件的生成脚本在 scripts/computer_use/boards/：fetch_papers.py（PDF、paper.meta.json）、translate_papers.py（paper.zh.json）、
paper_html.py（paper_html/doc.json + 图片）、paper_refs.py（paper_html/refs.json、sources/refs/<序号>.pdf）、paper_metrics.py（paper_metrics.json）。
"""

from __future__ import annotations

import hashlib
import json
import re
import stat
from contextlib import suppress
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image

from backend.core.access.feature_access_guard import require_feature_access_dependency
from .settings import get_settings
from backend.models import User

from .paper_library import UnknownPaper, collections, key_by_arxiv, paper_dir
from . import pdf_html
from .people import people_for_paper, institution_name
from .paper_metadata import METADATA_VERSION, enrich_document, merge_document_metadata, read_document_metadata

FEATURE_KEY = "paper-research.papers"
guard = Depends(require_feature_access_dependency(FEATURE_KEY))
router = APIRouter(prefix="/papers", tags=["papers"])
PAPER_FILE_MEDIA_TYPE = "application/vnd.codeyun.paper-file+json"
PAPER_REFERENCES_MEDIA_TYPE = "application/vnd.codeyun.paper-references-snapshot+json"
PAPER_REFERENCES_MAX_BYTES = 2 * 1024 * 1024
PAPER_ARTICLE_MEDIA_TYPE = "application/vnd.codeyun.paper-article-snapshot+json"
PAPER_ARTICLE_MAX_BYTES = 8 * 1024 * 1024
PAPER_CATALOG_MEDIA_TYPE = "application/vnd.codeyun.paper-catalog-snapshot+json"
PAPER_CATALOG_MAX_BYTES = 8 * 1024 * 1024


def accepts_local_paper_snapshot(request: Request, media_type: str) -> bool:
    return (
        request.headers.get("accept") == media_type
        and request.client is not None
        and request.client.host == "127.0.0.1"
        and request.url.hostname == "127.0.0.1"
        and "x-forwarded-for" not in request.headers
        and "x-forwarded-proto" not in request.headers
    )


def _paper_file_response(
    request: Request, path: Path, media_type: str | None, *, filename: str | None = None,
    headers: dict[str, str] | None = None,
):
    file = FileResponse(path, media_type=media_type, filename=filename, content_disposition_type="inline", headers=headers)
    if accepts_local_paper_snapshot(request, PAPER_FILE_MEDIA_TYPE):
        try:
            resolved = path.resolve(strict=True)
            relative = resolved.relative_to(get_settings().data_dir.resolve())
            file_stat = resolved.stat()
        except (OSError, ValueError):
            pass
        else:
            if stat.S_ISREG(file_stat.st_mode):
                file.set_stat_headers(file_stat)
                return JSONResponse(
                    {"path": relative.as_posix(), "mtime_ns": str(file_stat.st_mtime_ns),
                     "content_type": file.headers["content-type"],
                     "disposition": file.headers.get("content-disposition", ""), "cache_control": file.headers.get("cache-control"),
                     "size": file_stat.st_size, "modified": file.headers["last-modified"], "etag": file.headers["etag"]},
                    media_type=PAPER_FILE_MEDIA_TYPE,
                    headers={"Cache-Control": "private, no-store", "Vary": "Accept"},
                )
    return file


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
def _zh_title_markup(path: str, mtime: float) -> str:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    title = next((b for b in doc["blocks"] if b["t"] == "title"), None)
    markup = (title or {}).get("zh") or ""
    if not isinstance(markup, str):
        raise TypeError("Paper title markup must be text")
    return markup


def _summary_inputs(key: str) -> dict[str, Any]:
    src = sources(key)
    doc = src / "paper_html" / "doc.json"
    return {"has_pdf": (src / "paper.pdf").exists(), "has_html": doc.exists(), "meta": meta(key),
            "title_markup": _zh_title_markup(str(doc), doc.stat().st_mtime) if doc.exists() else ""}


def _render_summary(inputs: dict[str, Any]) -> dict[str, Any]:
    result = dict(inputs)
    result["title_zh"] = re.sub(r"<[^>]+>", "", result.pop("title_markup")).strip()
    return result


def summary(key: str) -> dict[str, Any]:
    return _render_summary(_summary_inputs(key))


def _catalog_snapshot(request: Request | None, body: dict[str, Any]) -> JSONResponse | None:
    if request is None or not accepts_local_paper_snapshot(request, PAPER_CATALOG_MEDIA_TYPE):
        return None
    if not _uses_safe_json_numbers(body):
        return None
    response = JSONResponse(body, media_type=PAPER_CATALOG_MEDIA_TYPE)
    return response if len(response.body) <= PAPER_CATALOG_MAX_BYTES else None


@router.get("", response_model=dict[str, Any])
def list_papers(user: Optional[User] = guard, *, request: Request = None) -> dict[str, Any] | JSONResponse:
    catalog = collections()
    keys = dict.fromkeys(paper["id"] for collection in catalog for paper in collection["papers"])
    inputs = {key: _summary_inputs(key) for key in keys}
    snapshot = _catalog_snapshot(request, {"collections": catalog, "summaries": inputs})
    if snapshot is not None:
        return snapshot
    summaries = {key: _render_summary(value) for key, value in inputs.items()}
    return {"collections": [
        {**collection, "papers": [{**paper, **summaries[paper["id"]]} for paper in collection["papers"]]}
        for collection in catalog
    ]}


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


@router.get("/{key}", response_model=dict[str, Any])
def get_paper(key: str, user: Optional[User] = guard, *, request: Request = None) -> dict[str, Any] | JSONResponse:
    for c in collections():
        for p in c["papers"]:
            if p["id"] == key:
                collection = {k: c[k] for k in ("id", "name")}
                inputs = _summary_inputs(key)
                snapshot = _catalog_snapshot(request, {"paper": p, "collection": collection, "summary": inputs})
                if snapshot is not None:
                    return snapshot
                return {**p, "collection": collection, **_render_summary(inputs)}
    raise HTTPException(404, "没有这篇论文")


@router.get("/{key}/pdf")
def get_pdf(key: str, request: Request, user: Optional[User] = guard):
    path = sources(key) / "paper.pdf"
    if not path.exists():
        raise HTTPException(404, "这篇论文还没下载")
    return _paper_file_response(request, path, "application/pdf", filename=f"{key}.pdf")


@router.get("/{key}/zh")
def get_zh(key: str, request: Request, user: Optional[User] = guard):
    """PDF 按段落的中文对照（translate_papers.py），没译就 404。"""
    path = sources(key) / "paper.zh.json"
    if not path.exists():
        raise HTTPException(404, "这篇论文还没翻译")
    return _paper_file_response(request, path, "application/json")


def _article_snapshot(doc: dict, metadata: dict | None) -> JSONResponse | None:
    fields = ("affiliations", "affiliations_original", "author_groups") if metadata is not None else ("affiliations",)
    for field in fields:
        values = doc.get(field, [])
        if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
            return None
    if not _uses_safe_json_numbers(doc):
        return None
    candidates = [*doc.get("affiliations", []), *metadata["affiliations"]] if metadata is not None else doc.get("affiliations", [])
    valid = [name for name in dict.fromkeys(candidates) if institution_name(name) is not None]
    response = JSONResponse(
        {"document": doc, "recovered": metadata, "metadata_version": METADATA_VERSION, "valid_affiliations": valid},
        media_type=PAPER_ARTICLE_MEDIA_TYPE,
        headers={"Cache-Control": "no-cache"},
    )
    return response if len(response.body) <= PAPER_ARTICLE_MAX_BYTES else None


@router.get("/{key}/html")
def get_html(key: str, request: Request, user: Optional[User] = guard) -> JSONResponse:
    """网页版拆成的中英对照块（paper_html.py）。"""
    path = sources(key) / "paper_html" / "doc.json"
    if not path.exists():
        raise HTTPException(404, "这篇论文还没转成网页")
    doc = json.loads(path.read_text("utf-8"))
    metadata = read_document_metadata(path.with_name("arxiv.html"))
    if isinstance(doc, dict) and accepts_local_paper_snapshot(request, PAPER_ARTICLE_MEDIA_TYPE):
        snapshot = _article_snapshot(doc, metadata)
        if snapshot is not None:
            return snapshot
    doc = merge_document_metadata(doc, metadata)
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
    tmp: Path | None = None
    try:
        with Image.open(path) as im:
            im.load()
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGBA" if "transparency" in im.info or im.mode in ("LA", "P") else "RGB")
            if im.width > DISPLAY_WIDTH:
                im = im.resize((DISPLAY_WIDTH, round(im.height * DISPLAY_WIDTH / im.width)), Image.Resampling.LANCZOS)
            out.parent.mkdir(parents=True, exist_ok=True)
            # Concurrent misses each encode to a separate file before publishing.
            with NamedTemporaryFile(dir=out.parent, suffix=".tmp", delete=False) as stream:
                tmp = Path(stream.name)
                im.save(stream, "WEBP", quality=82, method=4)
            tmp.replace(out)
    except (OSError, ValueError):
        # Windows can refuse a simultaneous replace after another reader publishes the cache.
        if not out.is_file():
            return path
    finally:
        if tmp is not None:
            with suppress(OSError):
                tmp.unlink(missing_ok=True)
    return out if out.stat().st_size < st.st_size else path


@router.get("/{key}/html/assets/{asset:path}")
def get_asset(key: str, asset: str, request: Request, full: bool = False, user: Optional[User] = guard):
    """论文网页版里的图。默认给压缩后的显示版（display_copy），看大图时 full=1 取原图；浏览器缓存一天。"""
    root = (sources(key) / "paper_html").resolve()
    path = (root / asset).resolve()
    if root not in path.parents or not path.is_file() or path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}:
        raise HTTPException(404, "没有这张图")
    shown = path if full else display_copy(path)
    return _paper_file_response(
        request, shown, "image/webp" if shown.suffix == ".webp" else None,
        headers={"Cache-Control": "private, max-age=86400"},
    )


def _reference_inputs(key: str):
    src = sources(key)
    refs = _json(src / "paper_html" / "refs.json") or {}
    metrics = (_json(src / "paper_metrics.json") or {}).get("refs") or {}
    # Portable deployments can have metadata and online links without the PDFs.
    cached_pdfs = {k: (src / "refs" / f"{r.get('n')}.pdf").is_file() for k, r in refs.items() if r.get("pdf")}
    return refs, metrics, key_by_arxiv(), cached_pdfs


def _merge_references(key: str, refs: dict, metrics: dict, site: dict, cached_pdfs: dict) -> dict[str, Any]:
    for k, r in refs.items():
        if k in cached_pdfs:
            r["pdf"] = cached_pdfs[k]
        r["metrics"] = metrics.get(k)  # 引用量、录用级别、获奖，悬停卡和文献列表显示勋章
        if site.get(r.get("arxiv")) not in (None, key):
            r["paper"] = site[r["arxiv"]]
    return refs


def get_refs(key: str, user: Optional[User] = None) -> dict[str, Any]:
    """参考文献按引用块 id 索引；已有站内论文时附阅读页 id。"""
    return _merge_references(key, *_reference_inputs(key))


def _uses_safe_json_numbers(value: Any) -> bool:
    if isinstance(value, int):
        return abs(value) <= 2**53 - 1
    if isinstance(value, dict):
        return all(_uses_safe_json_numbers(item) for item in value.values())
    if isinstance(value, list):
        return all(_uses_safe_json_numbers(item) for item in value)
    return True


@router.get("/{key}/refs", response_model=dict[str, Any])
def get_reference_metadata(key: str, request: Request, user: Optional[User] = guard) -> dict[str, Any] | JSONResponse:
    if not accepts_local_paper_snapshot(request, PAPER_REFERENCES_MEDIA_TYPE):
        return get_refs(key)
    refs, metrics, site, cached_pdfs = _reference_inputs(key)
    snapshot = {"key": key, "refs": refs, "metrics": metrics, "site": site, "cached_pdfs": cached_pdfs}
    if (isinstance(metrics, dict) and _uses_safe_json_numbers(snapshot)
            and all(r.get("arxiv") is None or isinstance(r["arxiv"], str) for r in refs.values())):
        response = JSONResponse(snapshot, media_type=PAPER_REFERENCES_MEDIA_TYPE)
        if len(response.body) <= PAPER_REFERENCES_MAX_BYTES:
            return response
    return _merge_references(key, refs, metrics, site, cached_pdfs)


@router.get("/{key}/refs/{n}.pdf")
def get_ref_pdf(key: str, n: int, request: Request, user: Optional[User] = guard):
    path = sources(key) / "refs" / f"{n}.pdf"
    if not path.is_file():
        raise HTTPException(404, "这篇文献没有下到 PDF")
    return _paper_file_response(request, path, "application/pdf")

