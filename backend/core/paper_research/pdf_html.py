"""把论文 PDF 转成论文库现有的 doc.json。

这里只替换“PDF 版面 -> 文档块”这一步，阅读器、目录、高亮、参考文献和问答仍
复用现有实现。解析器以 PyMuPDF 的文字坐标和能力为基础，借鉴 Agentero 的
双栏阅读顺序、图题合并、表格区域合并与稳定缓存思路，不引入桌面端 UI 或外部
服务依赖。

关键约束：
- 输出始终是 sources/paper_html/doc.json，图片放在其相对 images/ 目录；
- PDF 内容哈希 + 解析器版本 + 参数共同组成缓存键；
- 原文、块 id 和阅读顺序可重复生成，临时文件完成后才原子替换 doc.json；
- 表格裁成清晰图片保留视觉结构，同时附提取文字供论文问答使用；
- 只有显式 force 才覆盖已有 doc.json，避免误伤更成熟的 arXiv HTML。
"""

from __future__ import annotations

import hashlib
import html
import json
import math
import re
import threading
import time
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import pymupdf


PARSER_NAME = "pymupdf-layout"
PARSER_VERSION = "1.0.0"
SCHEMA_VERSION = 1
CACHE_PREFIX = "pdf-html-v1"
CAPTION_RE = re.compile(r"^(Figure|Fig\.?|Table|Tab\.?|Algorithm)\s+([A-Z]?\d+(?:\.\d+)*)", re.I)
NUMBERED_HEADING_RE = re.compile(r"^(?:[A-Z]|\d+)(?:\.\d+)*\.?\s+\S")
PLAIN_HEADING_RE = re.compile(
    r"^(abstract|introduction|related work|background|method(?:ology)?|approach|experiments?|"
    r"evaluation|results?|analysis|discussion|conclusions?|limitations?|references|bibliography|"
    r"acknowledge?ments?|appendix|appendices|broader impacts?|ethics statement)$",
    re.I,
)
REF_START_RE = re.compile(r"(?=^\s*\[(\d+)\])", re.M)
CITE_RE = re.compile(r"\[(\d+(?:\s*[,–-]\s*\d+)*)\]")
LIGATURES = str.maketrans({"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl", "–": "–", "­": ""})

_LOCK_GUARD = threading.Lock()
_LOCKS: dict[str, threading.Lock] = {}


@dataclass(frozen=True)
class Rect:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def w(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def h(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def area(self) -> float:
        return self.w * self.h

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    def union(self, other: "Rect") -> "Rect":
        return Rect(min(self.x0, other.x0), min(self.y0, other.y0), max(self.x1, other.x1), max(self.y1, other.y1))

    def pad(self, value: float, page: "Rect | None" = None) -> "Rect":
        out = Rect(self.x0 - value, self.y0 - value, self.x1 + value, self.y1 + value)
        if page is not None:
            out = Rect(max(page.x0, out.x0), max(page.y0, out.y0), min(page.x1, out.x1), min(page.y1, out.y1))
        return out

    def contains(self, other: "Rect") -> bool:
        return other.x0 >= self.x0 and other.y0 >= self.y0 and other.x1 <= self.x1 and other.y1 <= self.y1

    def intersection(self, other: "Rect") -> "Rect | None":
        out = Rect(max(self.x0, other.x0), max(self.y0, other.y0), min(self.x1, other.x1), min(self.y1, other.y1))
        return out if out.w > 0 and out.h > 0 else None

    def to_dict(self) -> dict[str, float]:
        return {"x": round(self.x0, 2), "y": round(self.y0, 2), "w": round(self.w, 2), "h": round(self.h, 2)}

    def to_pymupdf(self) -> pymupdf.Rect:
        return pymupdf.Rect(self.x0, self.y0, self.x1, self.y1)


@dataclass
class TextLine:
    page_index: int
    rect: Rect
    text: str
    size: float
    bold: bool
    block_index: int
    line_index: int


@dataclass
class Region:
    page_index: int
    kind: str
    rect: Rect
    text: str = ""
    raw: Any = None
    reading_order: int = 0
    meta: dict[str, Any] = field(default_factory=dict)


def _lock_for(key: str) -> threading.Lock:
    with _LOCK_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def cache_key(pdf_sha256: str, *, dpi_scale: float = 1.6, enable_tables: bool = True) -> str:
    raw = json.dumps(
        {
            "parser": PARSER_NAME,
            "version": PARSER_VERSION,
            "pdf": pdf_sha256,
            "dpi_scale": dpi_scale,
            "tables": enable_tables,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _norm(text: str) -> str:
    text = text.translate(LIGATURES).replace("\u00ad", "")
    return re.sub(r"\s+", " ", text).strip()


def _join_lines(lines: list[str]) -> str:
    out = ""
    for value in lines:
        value = _norm(value)
        if not value:
            continue
        if out.endswith("-") and value[:1].islower():
            out = out[:-1] + value
        elif out:
            out += " " + value
        else:
            out = value
    return out


def _inside_line_key(text: str) -> str:
    return re.sub(r"\d+", "#", _norm(text).lower())


def _is_noise_line(line: TextLine, page_rect: Rect) -> bool:
    text = _norm(line.text)
    if not text:
        return True
    top = line.rect.y1 < page_rect.y0 + page_rect.h * 0.055
    bottom = line.rect.y0 > page_rect.y1 - page_rect.h * 0.055
    if (top or bottom) and re.fullmatch(r"(?:page\s*)?\d+(?:\s*/\s*\d+)?", text, re.I):
        return True
    # arXiv 左侧竖排编号条，不是正文。
    if line.rect.w < page_rect.w * 0.08 and line.rect.h > page_rect.h * 0.15:
        return True
    return False


def _extract_lines(page: pymupdf.Page, page_index: int) -> list[TextLine]:
    data = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)
    lines: list[TextLine] = []
    for bi, block in enumerate(data.get("blocks", [])):
        if block.get("type") != 0:
            continue
        for li, line in enumerate(block.get("lines", [])):
            spans = [s for s in line.get("spans", []) if str(s.get("text") or "").strip()]
            text = _norm("".join(str(s.get("text") or "") for s in spans))
            if not text:
                continue
            bbox = line.get("bbox") or block.get("bbox")
            if not bbox:
                continue
            rect = Rect(*map(float, bbox))
            sizes = [float(s.get("size") or 0) for s in spans if float(s.get("size") or 0) > 0]
            fonts = " ".join(str(s.get("font") or "") for s in spans).lower()
            lines.append(TextLine(
                page_index=page_index,
                rect=rect,
                text=text,
                size=max(sizes, default=0.0),
                bold=any(int(s.get("flags") or 0) & 16 for s in spans) or "bold" in fonts,
                block_index=bi,
                line_index=li,
            ))
    return lines


def _repeat_noise(lines: Iterable[TextLine], pages: int) -> set[str]:
    counts: Counter[str] = Counter()
    for line in lines:
        key = _inside_line_key(line.text)
        if len(key) >= 8:
            counts[key] += 1
    threshold = max(3, math.ceil(max(pages, 1) * 0.25))
    return {key for key, count in counts.items() if count >= threshold and count > 1}


def _body_font_size(lines: list[TextLine]) -> float:
    weighted: Counter[float] = Counter()
    for line in lines:
        weighted[round(line.size, 1)] += max(1, len(line.text))
    return weighted.most_common(1)[0][0] if weighted else 10.0


def _heading_level(text: str) -> int | None:
    clean = _norm(text).rstrip(".:")
    if re.fullmatch(r"abstract", clean, re.I):
        return 1
    if re.fullmatch(r"(references|bibliography)", clean, re.I):
        return 1
    m = re.match(r"^([A-Z]|\d+)((?:\.\d+)*)\.?\s+\S", clean)
    if m:
        return min(3, 1 + m.group(2).count("."))
    if PLAIN_HEADING_RE.fullmatch(clean):
        return 1
    return None


def _is_heading(line: TextLine, body_size: float) -> int | None:
    text = _norm(line.text)
    if len(text) > 140:
        return None
    level = _heading_level(text)
    if level is not None and (NUMBERED_HEADING_RE.match(text) or len(text.split()) <= 10):
        return level
    # 无编号短标题只接受明显大于正文或粗体的文字，避免把短语误判成章节。
    if len(text) <= 72 and len(text.split()) <= 10 and (line.size >= body_size * 1.08 or line.bold):
        return 3
    return None


def _paragraphs_from_block(
    block_lines: list[TextLine], body_size: float,
) -> list[tuple[str, str, Rect]]:
    """返回 (kind, text, bbox)。标题行独立，正文按行距和缩进并段。"""
    ordered = sorted(block_lines, key=lambda line: (line.rect.y0, line.rect.x0))
    out: list[tuple[str, str, Rect]] = []
    current: list[TextLine] = []

    def flush() -> None:
        nonlocal current
        if current:
            out.append(("p", _join_lines([line.text for line in current]), _union_rects([line.rect for line in current])))
            current = []

    for line in ordered:
        level = _is_heading(line, body_size)
        if level is not None:
            flush()
            out.append(("h", _norm(line.text).rstrip(".:"), line.rect))
            continue
        if current:
            prev = current[-1]
            gap = line.rect.y0 - prev.rect.y1
            median_h = sorted(max(1.0, x.rect.h) for x in current)[len(current) // 2]
            indent_jump = abs(line.rect.x0 - current[0].rect.x0) > max(18.0, median_h * 2.1)
            if gap > max(8.0, median_h * 0.9) or indent_jump:
                flush()
        current.append(line)
    flush()
    return out


def _union_rects(rects: Iterable[Rect]) -> Rect:
    values = list(rects)
    out = values[0]
    for rect in values[1:]:
        out = out.union(rect)
    return out


def _region_rect(region: Region) -> Rect:
    return region.rect


def _stored_order(region: Region) -> tuple[float, float, str]:
    return (region.reading_order or 9_999_999, region.rect.y0, region.kind)


def _column_order(page_regions: list[Region], page_rect: Rect, gutter: float) -> list[Region]:
    """按通栏块切带；每个带先左栏后右栏。FULL-WIDTH 图或标题作为天然分隔。"""
    spans = [r for r in page_regions if r.rect.x0 < gutter < r.rect.x1 and r.rect.w > page_rect.w * 0.55]
    spans.sort(key=lambda r: (r.rect.y0, _stored_order(r)))
    remaining = [r for r in page_regions if r not in spans]
    ordered: list[Region] = []
    for span in spans:
        before = [r for r in remaining if r.rect.y1 <= span.rect.y0 + 1]
        remaining = [r for r in remaining if r not in before]
        left = sorted((r for r in before if r.rect.cx < gutter), key=lambda r: (r.rect.y0, _stored_order(r)))
        right = sorted((r for r in before if r.rect.cx >= gutter), key=lambda r: (r.rect.y0, _stored_order(r)))
        ordered.extend(left + right + [span])
    left = sorted((r for r in remaining if r.rect.cx < gutter), key=lambda r: (r.rect.y0, _stored_order(r)))
    right = sorted((r for r in remaining if r.rect.cx >= gutter), key=lambda r: (r.rect.y0, _stored_order(r)))
    ordered.extend(left + right)
    return ordered


def _reading_order(page_regions: list[Region], page_rect: Rect) -> list[Region]:
    body = [r for r in page_regions if r.kind in {"p", "h"} and r.rect.w <= page_rect.w * 0.62]
    if not body:
        return sorted(page_regions, key=lambda r: (r.rect.y0, r.rect.x0, _stored_order(r)))
    intervals: list[list[float]] = []
    for rect in sorted((r.rect for r in body), key=lambda r: r.x0):
        if intervals and rect.x0 - intervals[-1][1] < page_rect.w * 0.02:
            intervals[-1][1] = max(intervals[-1][1], rect.x1)
        else:
            intervals.append([rect.x0, rect.x1])
    best_gap = 0.0
    gutter: float | None = None
    for left, right in zip(intervals, intervals[1:]):
        gap = right[0] - left[1]
        if gap <= best_gap or gap < page_rect.w * 0.025:
            continue
        mid = (left[1] + right[0]) / 2
        before = [r for r in body if r.rect.x1 <= mid]
        after = [r for r in body if r.rect.x0 >= mid]
        overlap = any(min(a.rect.y1, b.rect.y1) > max(a.rect.y0, b.rect.y0) for a in before for b in after)
        if overlap:
            gutter, best_gap = mid, gap
    if gutter is None:
        return sorted(page_regions, key=lambda r: (r.rect.y0, r.rect.x0, _stored_order(r)))
    return _column_order(page_regions, page_rect, gutter)


def _caption_kind(line: TextLine) -> str | None:
    match = CAPTION_RE.match(_norm(line.text))
    if not match:
        return None
    return "table" if match.group(1).lower().startswith("tab") else "fig"


def _caption_for(rect: Rect, captions: list[TextLine], page_rect: Rect) -> TextLine | None:
    candidates: list[tuple[float, TextLine]] = []
    for line in captions:
        vertical = line.rect.y1 <= rect.y0 + 4 and rect.y0 - line.rect.y1 < page_rect.h * 0.24
        vertical = vertical or (line.rect.y0 >= rect.y1 - 4 and line.rect.y0 - rect.y1 < page_rect.h * 0.18)
        horizontal_overlap = min(rect.x1, line.rect.x1) - max(rect.x0, line.rect.x0)
        if vertical and horizontal_overlap > min(rect.w, line.rect.w) * 0.18:
            candidates.append((abs(line.rect.cy - rect.cy), line))
    return min(candidates, key=lambda pair: pair[0])[1] if candidates else None


def _table_regions(page: pymupdf.Page, page_index: int, page_rect: Rect) -> list[Region]:
    try:
        finder = page.find_tables(strategy="lines_strict")
        tables = list(finder.tables)
    except Exception:
        return []
    rects: list[Rect] = []
    for table in tables:
        rect = Rect(*map(float, table.bbox))
        if rect.area > page_rect.area * 0.0015 and rect.w > 40 and rect.h > 12:
            rects.append(rect)
    rects.sort(key=lambda r: (r.y0, r.x0))
    merged: list[Rect] = []
    for rect in rects:
        if merged:
            prev = merged[-1]
            same_column = abs(prev.x0 - rect.x0) < 8 and abs(prev.x1 - rect.x1) < 8
            if same_column and rect.y0 - prev.y1 <= 12:
                merged[-1] = prev.union(rect)
                continue
        merged.append(rect)
    return [Region(page_index=page_index, kind="table", rect=r) for r in merged]


def _image_candidates(page: pymupdf.Page, page_rect: Rect) -> list[Rect]:
    result: list[Rect] = []
    for info in page.get_image_info(xrefs=True):
        rect = Rect(*map(float, info["bbox"]))
        if rect.w < 12 or rect.h < 12 or rect.area < page_rect.area * 0.0005:
            continue
        if rect.w > page_rect.w * 0.96 and rect.h > page_rect.h * 0.96:
            continue
        result.append(rect)
    return result


def _figure_regions(
    page: pymupdf.Page,
    page_index: int,
    page_rect: Rect,
    captions: list[TextLine],
    tables: list[Region],
    masked_lines: list[TextLine],
) -> list[Region]:
    images = _image_candidates(page, page_rect)
    figures: list[Region] = []
    used: set[int] = set()
    for caption in (line for line in captions if _caption_kind(line) == "fig"):
        candidates: list[tuple[float, int, Rect]] = []
        for index, rect in enumerate(images):
            if index in used:
                continue
            above = caption.rect.y1 <= rect.y0 + 10 and rect.y0 - caption.rect.y1 < page_rect.h * 0.4
            below = rect.y1 <= caption.rect.y0 + 10 and caption.rect.y0 - rect.y1 < page_rect.h * 0.3
            horizontal = min(caption.rect.x1, rect.x1) - max(caption.rect.x0, rect.x0) > 0
            if (above or below) and horizontal:
                candidates.append((abs(caption.rect.cy - rect.cy), index, rect))
        nearby = [item for item in candidates if item[0] <= page_rect.h * 0.4]
        if nearby:
            for _, index, _ in nearby:
                used.add(index)
            visual = _union_rects([item[2] for item in nearby]).pad(7, page_rect)
            figures.append(Region(page_index=page_index, kind="fig", rect=visual, text=caption.text, raw=caption))
    # 没有图题的图形只在足够大时保留，避免把图标和装饰线当成论文图。
    for index, rect in enumerate(images):
        if index in used or rect.area < page_rect.area * 0.012:
            continue
        if any(table.rect.intersection(rect) for table in tables):
            continue
        figures.append(Region(page_index=page_index, kind="fig", rect=rect.pad(4, page_rect), text="", raw=None))
    return figures


def _render_region(page: pymupdf.Page, rect: Rect, path: Path, scale: float) -> None:
    safe = rect.pad(2, Rect(*map(float, page.rect)))
    width = max(1.0, safe.w)
    dynamic = max(1.2, min(scale, 1800.0 / width))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(dynamic, dynamic), clip=safe.to_pymupdf(), alpha=False, annots=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    pix.save(str(path))


def _base_block_id(page_index: int, ordinal: int, kind: str) -> str:
    return f"P{page_index + 1}.{kind}.{ordinal}"


def _inline_html(text: str, refs: set[int]) -> str:
    raw = html.escape(text, quote=False)
    # 链接只加在确实解析出的参考文献编号上；其他方括号保持原样。
    def citation(match: re.Match[str]) -> str:
        numbers = [int(part) for part in re.findall(r"\d+", match.group(1))]
        if not numbers or any(number not in refs for number in numbers):
            return match.group(0)
        inner = ", ".join(f'<a class="ltx_ref" href="#bib.bib{number}">{number}</a>' for number in numbers)
        return f'<cite class="ltx_cite">[{inner}]</cite>'
    return CITE_RE.sub(citation, raw)


def _split_references(lines: list[TextLine]) -> list[dict[str, Any]]:
    text = "\n".join(line.text for line in lines)
    starts = list(re.finditer(r"(?m)^\s*\[(\d+)\]\s*", text))
    result: list[dict[str, Any]] = []
    for index, match in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(text)
        body = _join_lines(text[match.end():end].splitlines())
        if body:
            result.append({"n": int(match.group(1)), "text": body})
    return result


def _resolve_title(pdf: pymupdf.Document, title: str | None) -> str:
    candidate = _norm(title or "")
    if candidate and candidate.lower() not in {"untitled", "thesis", "paper", "document"}:
        return candidate
    metadata_title = _norm(str((pdf.metadata or {}).get("title") or ""))
    return metadata_title or "Untitled paper"


def analyze_pdf(
    pdf_path: Path,
    asset_dir: Path,
    *,
    title: str | None = None,
    source_url: str | None = None,
    scale: float = 1.6,
    enable_tables: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """解析 PDF，不决定最终落盘位置；返回 doc 与构建统计。"""
    warnings: list[str] = []
    started = time.monotonic()
    with pymupdf.open(pdf_path) as pdf:
        if not pdf.is_pdf:
            raise ValueError("文件不是 PDF")
        pages = list(pdf)
        page_rects = [Rect(*map(float, page.rect)) for page in pages]
        all_lines = [_extract_lines(page, index) for index, page in enumerate(pages)]
        repeated = _repeat_noise((line for lines in all_lines for line in lines), len(pages))
        filtered_lines: list[list[TextLine]] = []
        for page_index, lines in enumerate(all_lines):
            page_rect = page_rects[page_index]
            filtered = [line for line in lines if not _is_noise_line(line, page_rect) and _inside_line_key(line.text) not in repeated]
            filtered_lines.append(filtered)
        all_filtered = [line for lines in filtered_lines for line in lines]
        body_size = _body_font_size(all_filtered)
        title_text = _resolve_title(pdf, title)

        page_regions: list[list[Region]] = []
        ref_lines: list[TextLine] = []
        references_seen = False
        for page_index, page in enumerate(pages):
            page_rect = page_rects[page_index]
            lines = filtered_lines[page_index]
            captions = [line for line in lines if _caption_kind(line)]
            tables = _table_regions(page, page_index, page_rect) if enable_tables else []
            figures = _figure_regions(page, page_index, page_rect, captions, tables, lines)
            visual_regions = tables + figures
            visual_masks = [region.rect.pad(3, page_rect) for region in visual_regions]
            caption_masks = [line.rect.pad(2, page_rect) for line in captions]

            def masked(line: TextLine) -> bool:
                return any(mask.contains(line.rect) or (
                    (intersection := mask.intersection(line.rect)) is not None and intersection.area >= line.rect.area * 0.55
                ) for mask in visual_masks + caption_masks)

            texts = [line for line in lines if not masked(line)]
            # 首页最大的短文本通常是标题；标题由元信息或 PDF metadata 单独生成。
            if page_index == 0:
                title_key = re.sub(r"\s+", "", title_text.lower())
                texts = [line for line in texts if re.sub(r"\s+", "", line.text.lower()) != title_key]

            by_block: dict[int, list[TextLine]] = defaultdict(list)
            for line in texts:
                by_block[line.block_index].append(line)
            page_region_list: list[Region] = []
            ordinal = 0
            for block_index in sorted(by_block, key=lambda bi: min(line.rect.y0 for line in by_block[bi])):
                for kind, text, rect in _paragraphs_from_block(by_block[block_index], body_size):
                    if not text:
                        continue
                    ordinal += 1
                    page_region_list.append(Region(page_index, kind, rect, text, meta={"ordinal": ordinal}))
                    if kind == "h" and re.fullmatch(r"(references|bibliography)", text.rstrip(".:"), re.I):
                        references_seen = True
                    elif kind == "h" and references_seen:
                        references_seen = False
                    elif references_seen and kind == "p":
                        ref_lines.append(TextLine(page_index, rect, text, body_size, False, block_index, ordinal))
                        page_region_list.pop()
            # 参考文献按引用号拆；只对已识别到 References 标题之后的文字执行。
            for region in visual_regions:
                ordinal += 1
                region.meta["ordinal"] = ordinal
                if region.kind == "table":
                    caption = _caption_for(region.rect, [line for line in captions if _caption_kind(line) == "table"], page_rect)
                else:
                    caption = _caption_for(region.rect, [line for line in captions if _caption_kind(line) == "fig"], page_rect)
                    if caption is None and region.raw is not None:
                        caption = region.raw
                region.meta["caption"] = caption
                page_region_list.append(region)
            ordered = _reading_order(page_region_list, page_rect)
            for index, region in enumerate(ordered):
                region.reading_order = index
            page_regions.append(ordered)

        # 第 0 页作者/单位文字在 title 和 Abstract 之间保留，便于元信息与人员翻译。
        author_lines: list[TextLine] = []
        if pages:
            first = page_rects[0]
            for line in filtered_lines[0]:
                if line.rect.y0 < first.y0 + first.h * 0.08 or line.rect.y0 > first.y1 - first.h * 0.1:
                    continue
                if re.match(r"(abstract|1[.\s]+introduction)", line.text, re.I):
                    continue
            authors = _norm(str((pdf.metadata or {}).get("author") or ""))

        blocks: list[dict[str, Any]] = [{
            "id": "title",
            "t": "title",
            "en": html.escape(title_text, quote=False),
            "zh": None,
            "pdf": {"pageIndex": 0, "bbox": Rect(*map(float, page[0].rect)).to_dict(), "provider": PARSER_NAME},
        }]
        if authors:
            blocks.append({"id": "authors", "t": "p", "en": html.escape(authors, quote=False), "zh": None})
        if not pages:
            warnings.append("PDF 没有页面")

        asset_cache = asset_dir / "images" / CACHE_PREFIX
        asset_cache.mkdir(parents=True, exist_ok=True)
        figure_count = table_count = 0
        for page_index, regions in enumerate(page_regions):
            page = pages[page_index]
            for ordinal, region in enumerate(regions, 1):
                locator = {
                    "pageIndex": page_index,
                    "bbox": region.rect.to_dict(),
                    "provider": PARSER_NAME,
                    "readingOrder": region.reading_order,
                }
                if region.kind in {"p", "h"}:
                    block_id = _base_block_id(page_index, ordinal, region.kind)
                    level = _heading_level(region.text) if region.kind == "h" else None
                    if level == 1 and re.fullmatch(r"(references|bibliography)", region.text.rstrip(".:"), re.I):
                        block_id = "bib"
                    block: dict[str, Any] = {
                        "id": block_id,
                        "t": region.kind,
                        "en": "",
                        "zh": None,
                        "pdf": locator,
                    }
                    if level is not None and region.kind == "h":
                        block["level"] = level
                    block["_source"] = _inline_html(region.text, set())
                    blocks.append(block)
                elif region.kind in {"fig", "table"}:
                    caption = region.meta.get("caption")
                    tag_match = CAPTION_RE.match(_norm(caption.text if isinstance(caption, TextLine) else ""))
                    tag = tag_match.group(0) if tag_match else ("表" if region.kind == "table" else "图")
                    name = f"p{page_index + 1:03d}-{region.kind}-{ordinal:02d}.png"
                    _render_region(page, region.rect, asset_cache / name, scale)
                    text = _norm(page.get_textbox(region.rect.to_pymupdf())) if region.kind == "table" else ""
                    relative = f"images/{CACHE_PREFIX}/{name}"
                    block = {
                        "id": _base_block_id(page_index, ordinal, region.kind),
                        "t": region.kind,
                        "en": html.escape(tag, quote=False),
                        "zh": None,
                        "tag": tag,
                        "pdf": locator,
                    }
                    if region.kind == "fig":
                        block["imgs"] = [relative]
                        figure_count += 1
                    else:
                        block["html"] = f'<img src="{html.escape(relative)}" alt="{html.escape(tag)}">'
                        block["text"] = text
                        table_count += 1
                    if isinstance(caption, TextLine):
                        caption_text = CAPTION_RE.sub("", _norm(caption.text)).lstrip(":.- ")
                        block["en"] = _inline_html(caption_text or tag, set())
                        block["tag"] = tag
                    blocks.append(block)

        ref_blocks: list[dict[str, Any]] = []
        refs: list[dict[str, Any]] = _split_references(ref_lines)
        ref_numbers = {item["n"] for item in refs}
        for item in refs:
            ref_blocks.append({
                "id": f"bib.bib{item['n']}",
                "t": "ref",
                "en": _inline_html(item["text"], ref_numbers),
                "zh": None,
            })
        for block in blocks:
            if "_source" in block:
                block["en"] = _inline_html(str(block.pop("_source")), ref_numbers)

        if not refs:
            warnings.append("没有识别出编号参考文献；论文问答仍保留正文")
        if table_count:
            warnings.append(f"{table_count} 个表格区域使用 PDF 裁图保留结构，并附提取文字")

        doc = {
            "arxiv": "",
            "url": source_url or "",
            "model": PARSER_NAME,
            "affiliations": [],
            "blocks": blocks + ref_blocks,
        }
        stats = {
            "schema_version": SCHEMA_VERSION,
            "parser": PARSER_NAME,
            "parser_version": PARSER_VERSION,
            "pages": len(pages),
            "blocks": len(blocks) + len(ref_blocks),
            "references": len(ref_blocks),
            "figures": figure_count,
            "tables": table_count,
            "body_font_size": round(body_size, 2),
            "warnings": warnings,
            "duration_ms": round((time.monotonic() - started) * 1000),
        }
        return doc, stats


def _atomic_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    temporary.replace(path)


def _manifest_path(paper_html: Path) -> Path:
    return paper_html / "pdf_html.manifest.json"


def build_paper_html(key: str, *, force: bool = False) -> dict[str, Any]:
    """为论文库中的单篇 PDF 生成网页版；已有 doc.json 默认原样保留。"""
    from .paper_library import paper_dir

    sources = paper_dir(key) / "sources"
    pdf_path = sources / "paper.pdf"
    if not pdf_path.is_file():
        raise FileNotFoundError(f"{key} 没有本地 PDF")
    paper_html = sources / "paper_html"
    doc_path = paper_html / "doc.json"
    pdf_sha = _sha256(pdf_path)
    key_hash = cache_key(pdf_sha)
    manifest_path = _manifest_path(paper_html)
    lock = _lock_for(str(doc_path.resolve()))
    with lock:
        if doc_path.exists() and not force:
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                manifest = {}
            if manifest.get("cache_key") == key_hash:
                return {"key": key, "status": "cached", "doc": str(doc_path.resolve()), "manifest": manifest}
            return {"key": key, "status": "existing", "doc": str(doc_path.resolve()), "manifest": manifest}

        meta_path = sources / "paper.meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        title = meta.get("title")
        source_url = meta.get("url") or meta.get("html_url") or ""
        doc, stats = analyze_pdf(pdf_path, paper_html, title=title, source_url=source_url)
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "parser": PARSER_NAME,
            "parser_version": PARSER_VERSION,
            "cache_key": key_hash,
            "pdf_sha256": pdf_sha,
            "generated_at": _now(),
            **stats,
        }
        _atomic_json(doc_path, doc)
        _atomic_json(manifest_path, manifest)
        return {"key": key, "status": "built", "doc": str(doc_path.resolve()), "manifest": manifest}


def build_missing(*, force: bool = False, limit: int | None = None) -> list[dict[str, Any]]:
    """批量补齐论文库中只有 PDF、没有 HTML 的论文。"""
    from .paper_library import papers, paper_dir

    results: list[dict[str, Any]] = []
    for key in papers():
        sources = paper_dir(key) / "sources"
        if not (sources / "paper.pdf").is_file():
            continue
        if (sources / "paper_html" / "doc.json").is_file() and not force:
            continue
        try:
            results.append(build_paper_html(key, force=force))
        except Exception as exc:  # 保留其他论文，批次结束后汇总
            results.append({"key": key, "status": "failed", "error": f"{type(exc).__name__}: {exc}"})
        if limit is not None and len(results) >= limit:
            break
    return results
