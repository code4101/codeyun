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
PARSER_VERSION = "1.1.1"
SCHEMA_VERSION = 1
CACHE_PREFIX = "pdf-html-v1"
CAPTION_RE = re.compile(r"^(Figure|Fig\.?|Table|Tab\.?|Algorithm)\s*([A-Z]?\d+[a-z]?(?:\.\d+)*)(?=\s*(?:[:.\-–—]|$))", re.I)
NUMBERED_HEADING_RE = re.compile(r"^(?:[A-Z]|\d+)(?:\.\d+)*\.?\s+\S")
PLAIN_HEADING_RE = re.compile(
    r"^(abstract|introduction|related work|background|method(?:ology)?|approach|experiments?|"
    r"evaluation|results?|analysis|discussion|conclusions?|limitations?|references|bibliography|"
    r"acknowledge?ments?|appendix|appendices|broader impacts?|ethics statement)$",
    re.I,
)
REF_ITEM_RE = re.compile(r"(?:^|(?<=\s))\[(\d+)\]\s+")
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


def _compact(text: str) -> str:
    return re.sub(r"\W+", "", _norm(text).lower())


def _title_source_lines(lines: list[TextLine], title: str, page_rect: Rect, body_size: float) -> list[TextLine]:
    """Locate the actual title glyphs instead of linking the whole first page."""
    ordered = sorted((line for line in lines if line.rect.y0 < page_rect.y1 * 0.52), key=lambda line: (line.rect.y0, line.rect.x0))
    target = _compact(title)
    if target:
        for start in range(len(ordered)):
            chosen: list[TextLine] = []
            for line in ordered[start:start + 10]:
                if chosen and line.rect.y0 - chosen[-1].rect.y1 > page_rect.h * 0.07:
                    break
                chosen.append(line)
                if target in _compact(" ".join(item.text for item in chosen)):
                    return chosen
    # Metadata can disagree with the rendered title. In that case keep the
    # dominant large-font cluster near the top, before authors and abstract.
    pool = [line for line in ordered if line.size >= body_size * 1.25 and len(line.text) <= 220]
    if not pool:
        return []
    seed = max(pool, key=lambda line: (line.size, len(line.text)))
    return [line for line in pool if abs(line.rect.cy - seed.rect.cy) <= page_rect.h * 0.1]


def _is_noise_line(line: TextLine, page_rect: Rect) -> bool:
    text = _norm(line.text)
    if not text:
        return True
    top = line.rect.y1 < page_rect.y0 + page_rect.h * 0.055
    bottom = line.rect.y0 > page_rect.y1 - page_rect.h * 0.08
    if (top or bottom) and re.fullmatch(r"(?:page\s*)?\d+(?:\s*/\s*\d+)?", text, re.I):
        return True
    # arXiv 左侧竖排编号条，不是正文。
    if line.rect.w < page_rect.w * 0.08 and line.rect.h > page_rect.h * 0.15:
        return True
    return False


def _spans_text(spans: list[dict[str, Any]]) -> str:
    """Join spans while recovering spaces represented only by layout gaps."""
    parts: list[str] = []
    previous: dict[str, Any] | None = None
    previous_bbox: list[float] | None = None
    for span in spans:
        value = str(span.get("text") or "")
        bbox = span.get("bbox")
        current_bbox = [float(x) for x in bbox] if bbox else None
        if (
            parts
            and value
            and not parts[-1].endswith((" ", "\t", "\n"))
            and not value.startswith((" ", "\t", "\n"))
            and previous_bbox
            and current_bbox
        ):
            gap = current_bbox[0] - previous_bbox[2]
            size = min(
                float(previous.get("size") or 0) if previous else 0,
                float(span.get("size") or 0),
            )
            if gap > max(0.75, size * 0.08):
                parts.append(" ")
        parts.append(value)
        previous = span
        previous_bbox = current_bbox
    return _norm("".join(parts))


def _extract_lines(page: pymupdf.Page, page_index: int) -> list[TextLine]:
    data = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)
    lines: list[TextLine] = []
    for bi, block in enumerate(data.get("blocks", [])):
        if block.get("type") != 0:
            continue
        for li, line in enumerate(block.get("lines", [])):
            spans = [s for s in line.get("spans", []) if str(s.get("text") or "").strip()]
            text = _spans_text(spans)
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
    # A visual line can be emitted as several PyMuPDF lines when justified text
    # moves the final fragment to a separate text run. Merge only adjacent
    # fragments on the same baseline; separate rows and columns stay distinct.
    merged: list[TextLine] = []
    for line in sorted(lines, key=lambda item: (item.block_index, item.rect.cy, item.rect.x0)):
        if merged:
            prev = merged[-1]
            vertical_overlap = min(prev.rect.y1, line.rect.y1) - max(prev.rect.y0, line.rect.y0)
            same_baseline = prev.block_index == line.block_index and vertical_overlap >= min(prev.rect.h, line.rect.h) * 0.6
            gap = line.rect.x0 - prev.rect.x1
            if same_baseline and -1 <= gap <= max(12.0, max(prev.size, line.size) * 2.5):
                joiner = " " if gap > 0.75 else ""
                merged[-1] = TextLine(
                    page_index=page_index,
                    rect=prev.rect.union(line.rect),
                    text=_norm(prev.text + joiner + line.text),
                    size=max(prev.size, line.size),
                    bold=prev.bold or line.bold,
                    block_index=prev.block_index,
                    line_index=min(prev.line_index, line.line_index),
                )
                continue
        merged.append(line)
    return merged


def _repeat_noise(lines: Iterable[TextLine], page_rects: list[Rect]) -> set[tuple[int, int, int]]:
    """Identify repeated headers and footers by both text and page position.

    Repeated citation fragments inside the body (``arXiv preprint arXiv:...``)
    are common and must never be treated as furniture merely because their
    digits normalize to the same string.
    """
    margin_lines: list[TextLine] = []
    counts: Counter[str] = Counter()
    for line in lines:
        page_rect = page_rects[line.page_index] if line.page_index < len(page_rects) else None
        if page_rect is None:
            continue
        in_margin = (
            line.rect.y0 < page_rect.y0 + page_rect.h * 0.08
            or line.rect.y1 > page_rect.y1 - page_rect.h * 0.1
        )
        if not in_margin:
            continue
        key = _inside_line_key(line.text)
        if len(key) >= 8:
            margin_lines.append(line)
            counts[key] += 1
    threshold = max(3, math.ceil(max(len(page_rects), 1) * 0.25))
    repeated = {key for key, count in counts.items() if count >= threshold and count > 1}
    return {
        (line.page_index, line.block_index, line.line_index)
        for line in margin_lines
        if _inside_line_key(line.text) in repeated
    }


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
    if len(text) > 140 or len(text.split()) > 18:
        return None
    level = _heading_level(text)
    if level is not None:
        # Known structural names are safe. Numbered list items are common in
        # papers, so number prefixes need corroboration from type size/weight.
        if PLAIN_HEADING_RE.fullmatch(text.rstrip(".:")) or re.fullmatch(r"(abstract|references|bibliography)", text.rstrip(".:"), re.I):
            return level
        numbered = re.match(r"^(?:[A-Z]|\d+)(?:\.\d+)*\.?\s+", text)
        if numbered and not (":" in text or len(text.split()) > 9) and (line.size >= body_size * 1.04 or line.bold):
            return level
    # Unnumbered headings are accepted only when visibly larger. Bold emphasis
    # alone occurs constantly in code snippets, labels, and paragraph lead-ins.
    if len(text) <= 72 and len(text.split()) <= 10 and line.size >= body_size * 1.18:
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
    spans = [
        r for r in page_regions
        if r.kind in {"fig", "table"} and r.rect.x0 < gutter < r.rect.x1 and r.rect.w > page_rect.w * 0.55
    ]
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
    body = [r for r in page_regions if r.kind in {"p", "h"} and r.rect.w <= page_rect.w * 0.52]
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
    text = _norm(line.text)
    match = CAPTION_RE.match(text)
    if not match:
        return None
    # A sentence such as "Table 9. After switching..." is a body reference,
    # not a caption. Period-separated captions are retained when the line uses
    # visibly smaller caption typography.
    separator = text[match.end():match.end() + 1]
    if separator == "." and line.size >= 9.8:
        return None
    return "table" if match.group(1).lower().startswith("tab") else "fig"


def _caption_for(
    rect: Rect,
    captions: list[TextLine],
    page_rect: Rect,
    *,
    above_ratio: float = 0.24,
    below_ratio: float = 0.18,
) -> TextLine | None:
    candidates: list[tuple[float, TextLine]] = []
    for line in captions:
        vertical = line.rect.y1 <= rect.y0 + 4 and rect.y0 - line.rect.y1 < page_rect.h * above_ratio
        vertical = vertical or (line.rect.y0 >= rect.y1 - 4 and line.rect.y0 - rect.y1 < page_rect.h * below_ratio)
        horizontal_overlap = min(rect.x1, line.rect.x1) - max(rect.x0, line.rect.x0)
        if vertical and horizontal_overlap > min(rect.w, line.rect.w) * 0.18:
            candidates.append((abs(line.rect.cy - rect.cy), line))
    return min(candidates, key=lambda pair: pair[0])[1] if candidates else None


def _fallback_table_region(
    page: pymupdf.Page, page_index: int, page_rect: Rect, caption: TextLine, lines: list[TextLine],
) -> Region | None:
    """Crop a captioned table that has no detected ruling lines.

    The fallback deliberately uses only nearby content with horizontal overlap
    and stops at a clear vertical gap. It is more conservative than treating
    every wide drawing or code block as a table.
    """
    if caption.rect.y1 < page_rect.y0 + page_rect.h * 0.75:
        window_top, window_bottom = caption.rect.y1 + 4, min(page_rect.y1, caption.rect.y1 + page_rect.h * 0.24)
    else:
        window_top, window_bottom = max(page_rect.y0, caption.rect.y0 - page_rect.h * 0.24), caption.rect.y0 - 4
    candidates: list[Rect] = []
    ordered = sorted(
        (line for line in lines if line.rect.cy >= window_top and line.rect.cy <= window_bottom),
        key=lambda line: (line.rect.y0, line.rect.x0),
    )
    previous_y: float | None = None
    for line in ordered:
        if line is not caption and _caption_kind(line):
            break
        overlap = min(caption.rect.x1, line.rect.x1) - max(caption.rect.x0, line.rect.x0)
        if overlap < min(caption.rect.w, line.rect.w) * 0.08:
            continue
        if previous_y is not None and abs(line.rect.y0 - previous_y) > page_rect.h * 0.025:
            break
        candidates.append(line.rect)
        previous_y = line.rect.y0
    if not candidates:
        return None
    content_rect = _union_rects(candidates)
    drawing_limit = content_rect.pad(10, page_rect)
    for drawing in _drawing_candidates(page, page_rect):
        if drawing.intersection(drawing_limit) is not None:
            candidates.append(drawing)
    rect = _union_rects(candidates).union(caption.rect).pad(4, page_rect)
    if rect.h < 20 or rect.area < page_rect.area * 0.003:
        return None
    return Region(page_index=page_index, kind="table", rect=rect, raw=caption)


def _caption_groups(lines: list[TextLine], page_rect: Rect, body_size: float) -> list[TextLine]:
    """Merge a caption start with its wrapped lines, excluding prose references."""
    starts = sorted((line for line in lines if _caption_kind(line)), key=lambda line: (line.rect.y0, line.rect.x0))
    groups: list[TextLine] = []
    for start in starts:
        group = [start]
        previous = start
        for line in sorted((item for item in lines if item.rect.y0 > start.rect.y0), key=lambda item: (item.rect.y0, item.rect.x0)):
            if line.rect.y0 - start.rect.y0 > page_rect.h * 0.12:
                break
            if _caption_kind(line):
                break
            overlap = min(previous.rect.x1, line.rect.x1) - max(previous.rect.x0, line.rect.x0)
            if overlap <= min(previous.rect.w, line.rect.w) * 0.2:
                continue
            if line.rect.y0 - previous.rect.y1 > max(5.0, body_size * 0.8):
                break
            group.append(line)
            previous = line
        groups.append(TextLine(
            page_index=start.page_index,
            rect=_union_rects(line.rect for line in group),
            text=_join_lines([line.text for line in group]),
            size=start.size,
            bold=start.bold,
            block_index=start.block_index,
            line_index=start.line_index,
        ))
    return groups


def _table_regions(
    page: pymupdf.Page, page_index: int, page_rect: Rect, captions: list[TextLine], lines: list[TextLine],
) -> list[Region]:
    try:
        finder = page.find_tables(strategy="lines_strict")
        tables = list(finder.tables)
    except Exception:
        return []
    table_captions = [line for line in captions if _caption_kind(line) == "table"]
    rects: list[Rect] = []
    for table in tables:
        rect = Rect(*map(float, table.bbox))
        if rect.area <= page_rect.area * 0.0015 or rect.w <= 40 or rect.h <= 12:
            continue
        captioned = any(
            min(rect.x1, cap.rect.x1) - max(rect.x0, cap.rect.x0) > rect.w * 0.2
            and (rect.y0 - cap.rect.y1 < page_rect.h * 0.12 or cap.rect.y0 - rect.y1 < page_rect.h * 0.12)
            for cap in table_captions
        )
        substantial = rect.w >= page_rect.w * 0.28 and rect.area >= page_rect.area * 0.008
        if captioned or substantial:
            rects.append(rect)
    rects.sort(key=lambda r: (r.y0, r.x0))
    merged: list[Rect] = []
    for rect in rects:
        if merged:
            prev = merged[-1]
            same_column = abs(prev.x0 - rect.x0) < 8 and abs(prev.x1 - rect.x1) < 8
            gap = rect.y0 - prev.y1
            caption_between = any(prev.y1 < cap.rect.cy < rect.y0 for cap in table_captions)
            # Large tables are often emitted as one band per row group. Merge
            # those bands while keeping a caption that starts a new table as a
            # hard boundary.
            if same_column and 0 <= gap <= page_rect.h * 0.12 and not caption_between:
                merged[-1] = prev.union(rect)
                continue
        merged.append(rect)
    regions = [Region(page_index=page_index, kind="table", rect=r) for r in merged]
    # Some LaTeX tables contain only spacing and text, so find_tables cannot see
    # their grid. Recover those from their caption instead of dropping them.
    for caption in table_captions:
        if any(
            caption.rect.intersection(region.rect)
            or _caption_for(region.rect, [caption], page_rect, above_ratio=0.12, below_ratio=0.09) is caption
            for region in regions
        ):
            continue
        fallback = _fallback_table_region(page, page_index, page_rect, caption, lines)
        if fallback is not None:
            regions.append(fallback)
    regions.sort(key=lambda region: (region.rect.y0, region.rect.x0))
    return regions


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


def _drawing_candidates(page: pymupdf.Page, page_rect: Rect) -> list[Rect]:
    """Rects for vector-only figures and background/panel containers."""
    result: list[Rect] = []
    try:
        drawings = page.get_drawings()
    except Exception:
        return result
    for drawing in drawings:
        rect = Rect(*map(float, drawing["rect"]))
        if rect.w < 32 or rect.h < 22 or rect.area < page_rect.area * 0.001:
            continue
        if rect.x1 < page_rect.x0 - 2 or rect.x0 > page_rect.x1 + 2 or rect.y1 < page_rect.y0 - 2 or rect.y0 > page_rect.y1 + 2:
            continue
        result.append(Rect(max(page_rect.x0, rect.x0), max(page_rect.y0, rect.y0),
                           min(page_rect.x1, rect.x1), min(page_rect.y1, rect.y1)))
    return result


def _near_caption(rect: Rect, caption: Rect, page_rect: Rect, *, image: bool = False) -> bool:
    above_limit = page_rect.h * (0.4 if image else 0.35)
    below_limit = page_rect.h * (0.3 if image else 0.18)
    above = caption.y1 <= rect.y0 + 10 and rect.y0 - caption.y1 < above_limit
    below = rect.y1 <= caption.y0 + 10 and caption.y0 - rect.y1 < below_limit
    overlap = min(caption.x1, rect.x1) - max(caption.x0, rect.x0)
    return (above or below) and overlap > min(caption.w, rect.w) * 0.12


def _figure_regions(
    page: pymupdf.Page,
    page_index: int,
    page_rect: Rect,
    captions: list[TextLine],
    tables: list[Region],
    drawings: list[Rect],
) -> list[Region]:
    images = _image_candidates(page, page_rect)
    figures: list[Region] = []
    used_images: set[int] = set()
    used_drawings: set[int] = set()
    for caption in (line for line in captions if _caption_kind(line) == "fig"):
        nearby_images = [
            (abs(caption.rect.cy - rect.cy), index, rect)
            for index, rect in enumerate(images)
            if index not in used_images and _near_caption(rect, caption.rect, page_rect, image=True)
        ]
        nearby_drawings = [
            (index, rect) for index, rect in enumerate(drawings)
            if index not in used_drawings
            and _near_caption(rect, caption.rect, page_rect)
            and not any(table.rect.intersection(rect) for table in tables)
        ]
        # A large nearby box is usually the figure background. Some vector
        # figures (for example, side-by-side stacked bars) instead expose only
        # small primitives and let their background span the caption below.
        # In that case, union the primitives rather than keeping one bar.
        plot_boxes = [
            (index, rect) for index, rect in nearby_drawings
            if rect.area >= page_rect.area * 0.025 and rect.w >= caption.rect.w * 0.35
        ]
        primary_drawing = max(plot_boxes, key=lambda item: item[1].area, default=None)
        if primary_drawing is None and len(nearby_drawings) >= 2:
            chosen_drawings = list(nearby_drawings)
        else:
            primary_drawing = primary_drawing or max(
                nearby_drawings, key=lambda item: item[1].area, default=None
            )
            chosen_drawings: list[tuple[int, Rect]] = []
            if primary_drawing:
                primary = primary_drawing[1].pad(5, page_rect)
                chosen_drawings = [
                    (index, rect) for index, rect in nearby_drawings
                    if primary.contains(rect) or (intersection := primary.intersection(rect)) is not None
                    and intersection.area >= rect.area * 0.55
                ] or [primary_drawing]
        rects = [item[2] for item in nearby_images]
        rects.extend(item[1] for item in chosen_drawings)
        if rects:
            for _, index, _ in nearby_images:
                used_images.add(index)
            for index, _ in chosen_drawings:
                used_drawings.add(index)
            figures.append(Region(page_index=page_index, kind="fig", rect=_union_rects(rects).pad(7, page_rect), text=caption.text, raw=caption))
    # 没有图题的图形只在足够大时保留，避免把图标和装饰线当成论文图。
    for index, rect in enumerate(images):
        if index in used_images or rect.area < page_rect.area * 0.012:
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


def _split_references(lines: list[TextLine], page_rects: list[Rect]) -> list[dict[str, Any]]:
    """Group the already-ordered bibliography fragments into reference entries.

    PyMuPDF splits a reference into fragments with two stable margins: a new
    entry starts at the column margin, while wrapped lines move inward by about
    10 points. The upstream reading-order pass already handles column and page
    transitions, so this function must preserve that order. Re-sorting by a
    guessed column breaks the not-uncommon case where a reference continues at
    the top of the next column.
    """
    if not lines:
        return []

    def column(line: TextLine) -> int:
        page = page_rects[line.page_index] if line.page_index < len(page_rects) else Rect(0, 0, 1, 1)
        # Use the starting margin rather than the centre: wrapped blocks can
        # have a stale right edge from their preceding text block.
        return 0 if line.rect.x0 < page.cx else 1

    baselines: dict[tuple[int, int], float] = {}
    for line in lines:
        key = (line.page_index, column(line))
        baselines[key] = min(baselines.get(key, line.rect.x0), line.rect.x0)

    grouped: list[str] = []
    current: list[str] = []
    for line in lines:
        key = (line.page_index, column(line))
        starts_entry = line.rect.x0 <= baselines[key] + 4
        if current and starts_entry:
            grouped.append(_join_lines(current))
            current = []
        current.append(line.text)
    if current:
        grouped.append(_join_lines(current))

    result: list[dict[str, Any]] = []
    for index, body in enumerate((_norm(item) for item in grouped), 1):
        if not body:
            continue
        match = re.match(r"^\[(\d+)\]\s*", body)
        number = int(match.group(1)) if match else index
        result.append({
            "n": number,
            "text": body[match.end():] if match else body,
            "numbered": bool(match),
        })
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
        repeated = _repeat_noise((line for lines in all_lines for line in lines), page_rects)
        filtered_lines: list[list[TextLine]] = []
        for page_index, lines in enumerate(all_lines):
            page_rect = page_rects[page_index]
            filtered = [
                line for line in lines
                if not _is_noise_line(line, page_rect)
                and (line.page_index, line.block_index, line.line_index) not in repeated
            ]
            filtered_lines.append(filtered)
        all_filtered = [line for lines in filtered_lines for line in lines]
        body_size = _body_font_size(all_filtered)
        title_text = _resolve_title(pdf, title)
        title_lines = _title_source_lines(filtered_lines[0], title_text, page_rects[0], body_size) if pages else []
        title_line_ids = {(line.block_index, line.line_index) for line in title_lines}
        title_rect = _union_rects(line.rect for line in title_lines) if title_lines else (page_rects[0] if pages else Rect(0, 0, 0, 0))

        page_regions: list[list[Region]] = []
        reference_lines: list[TextLine] = []
        references_seen = False
        for page_index, page in enumerate(pages):
            page_rect = page_rects[page_index]
            lines = filtered_lines[page_index]
            captions = _caption_groups(lines, page_rect, body_size)
            tables = _table_regions(page, page_index, page_rect, captions, lines) if enable_tables else []
            drawings = _drawing_candidates(page, page_rect)
            figures = _figure_regions(page, page_index, page_rect, captions, tables, drawings)
            visual_regions = tables + figures
            visual_masks = [region.rect.pad(3, page_rect) for region in visual_regions]
            caption_masks = [line.rect.pad(2, page_rect) for line in captions]

            def masked(line: TextLine) -> bool:
                return any(mask.contains(line.rect) or (
                    (intersection := mask.intersection(line.rect)) is not None and intersection.area >= line.rect.area * 0.55
                ) for mask in visual_masks + caption_masks)

            texts = [line for line in lines if not masked(line)]
            if page_index == 0:
                texts = [line for line in texts if (line.block_index, line.line_index) not in title_line_ids]
                abstract_heading = next(
                    (line for line in texts if re.fullmatch(r"abstract", _norm(line.text).rstrip(".:"), re.I)),
                    None,
                )
                if abstract_heading is not None:
                    texts = [line for line in texts if line.rect.y0 >= abstract_heading.rect.y0 - 1]
            by_block: dict[int, list[TextLine]] = defaultdict(list)
            for line in texts:
                by_block[line.block_index].append(line)
            page_region_list: list[Region] = []
            ordinal = 0
            for block_index in sorted(by_block, key=lambda bi: min(line.rect.y0 for line in by_block[bi])):
                block_text = _join_lines([line.text for line in by_block[block_index]])
                if page_index == 0 and re.search(
                    r"(?:work done during internship|correspondence to:|proceedings of the .*conference|"
                    r"copyright \d{4} by the author)",
                    block_text,
                    re.I,
                ):
                    continue
                for kind, text, rect in _paragraphs_from_block(by_block[block_index], body_size):
                    if not text:
                        continue
                    ordinal += 1
                    region = Region(page_index, kind, rect, text, meta={"ordinal": ordinal})
                    page_region_list.append(region)
                    if kind == "h" and re.fullmatch(r"(references|bibliography)", text.rstrip(".:"), re.I):
                        references_seen = True
                    elif kind == "h" and references_seen:
                        references_seen = False
                    elif references_seen and kind == "p":
                        region.meta["reference"] = True
            # Bind one caption to one visual region. A fallback table already
            # carries the caption that produced its crop, so it must win over
            # proximity matching (otherwise a nearby next-table caption can
            # replace it and duplicate the following table).
            claimed_captions: set[int] = set()
            for region in sorted(visual_regions, key=lambda item: (item.rect.y0, item.rect.x0)):
                ordinal += 1
                region.meta["ordinal"] = ordinal
                kind = "table" if region.kind == "table" else "fig"
                caption = region.raw
                if caption is None:
                    available = [
                        line for line in captions
                        if _caption_kind(line) == kind and id(line) not in claimed_captions
                    ]
                    caption = _caption_for(region.rect, available, page_rect)
                if caption is not None:
                    claimed_captions.add(id(caption))
                region.meta["caption"] = caption
                page_region_list.append(region)
            ordered = _reading_order(page_region_list, page_rect)
            merged_ordered: list[Region] = []
            terminal = re.compile(r"[.!?](?:[\"'”’)\]]+)?$")
            continuation = re.compile(r"^(?:[,;:&)\]…-]|[a-z])")
            for region in ordered:
                if merged_ordered and region.kind == "p" and merged_ordered[-1].kind == "p":
                    prev = merged_ordered[-1]
                    if not terminal.search(_norm(prev.text)) and continuation.match(_norm(region.text)):
                        prev.text = _join_lines([prev.text, region.text])
                        prev.rect = prev.rect.union(region.rect)
                        continue
                merged_ordered.append(region)
            ordered = merged_ordered
            for index, region in enumerate(ordered):
                region.reading_order = index
            for region in ordered:
                if region.meta.get("reference"):
                    reference_lines.append(TextLine(
                        page_index, region.rect, region.text, body_size, False,
                        int(region.meta.get("ordinal") or 0), 0,
                    ))
            page_regions.append(ordered)

        blocks: list[dict[str, Any]] = [{
            "id": "title",
            "t": "title",
            "en": html.escape(title_text, quote=False),
            "zh": None,
            "pdf": {"pageIndex": 0, "bbox": title_rect.to_dict(), "provider": PARSER_NAME},
        }]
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
                    if region.meta.get("reference"):
                        continue
                    effective_kind = region.kind
                    level = _heading_level(region.text) if region.kind == "h" else None
                    block_id = _base_block_id(page_index, ordinal, effective_kind)
                    if level == 1 and re.fullmatch(r"(references|bibliography)", region.text.rstrip(".:"), re.I):
                        block_id = "bib"
                    block: dict[str, Any] = {
                        "id": block_id,
                        "t": effective_kind,
                        "en": "",
                        "zh": None,
                        "pdf": locator,
                    }
                    if level is not None and effective_kind == "h":
                        block["level"] = level
                    block["_source"] = region.text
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
                        # Use the same authenticated PaperImg path as figures.
                        # Raw HTML <img> would resolve against the SPA route and
                        # fail to load the PDF asset on the paper reader page.
                        block["imgs"] = [relative]
                        block["text"] = text
                        table_count += 1
                    if isinstance(caption, TextLine):
                        caption_text = CAPTION_RE.sub("", _norm(caption.text)).lstrip(":.- ")
                        block["en"] = _inline_html(caption_text or tag, set())
                        block["tag"] = tag
                    blocks.append(block)

        ref_blocks: list[dict[str, Any]] = []
        refs: list[dict[str, Any]] = _split_references(reference_lines, page_rects)
        ref_numbers = {item["n"] for item in refs}
        for item in refs:
            ref_blocks.append({
                "id": f"bib.bib{item['n']}" if item.get("numbered") else f"bib.ref{item['n']}",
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


def manifest_for(paper_html: Path) -> dict[str, Any]:
    """Read the last completed build manifest without exposing private paths."""
    try:
        value = json.loads(_manifest_path(paper_html).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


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
                if manifest.get("translation_complete"):
                    return {"key": key, "status": "cached", "doc": str(doc_path.resolve()), "manifest": manifest}
                # Layout and illustrations are already cached. Only retry the
                # translation cache/model, preserving the existing document.
                try:
                    from .paper_translation import translate_document, translation_complete

                    doc = json.loads(doc_path.read_text(encoding="utf-8"))
                    translation = translate_document(doc)
                    complete = translation_complete(doc)
                    if complete:
                        _atomic_json(doc_path, doc)
                    manifest.update({
                        "translation": {**translation, "complete": complete},
                        "translation_complete": complete,
                    })
                    _atomic_json(manifest_path, manifest)
                    return {
                        "key": key,
                        "status": "translated" if complete else "cached",
                        "doc": str(doc_path.resolve()),
                        "manifest": manifest,
                    }
                except Exception as exc:
                    return {
                        "key": key,
                        "status": "cached",
                        "doc": str(doc_path.resolve()),
                        "manifest": manifest,
                        "translation_error": f"{type(exc).__name__}: {exc}",
                    }
            return {"key": key, "status": "existing", "doc": str(doc_path.resolve()), "manifest": manifest}

        meta_path = sources / "paper.meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        title = meta.get("title")
        source_url = meta.get("url") or meta.get("html_url") or ""
        doc, stats = analyze_pdf(pdf_path, paper_html, title=title, source_url=source_url)
        translation: dict[str, Any] = {"total": 0, "translated": 0, "complete": False}
        try:
            from .paper_translation import translate_document, translation_complete

            translation = translate_document(doc)
            translation["complete"] = translation_complete(doc)
            if not translation["complete"]:
                raise ValueError("仍有译文缺失")
        except Exception as exc:
            stats.setdefault("warnings", []).append(f"中文翻译未完成：{type(exc).__name__}: {exc}")
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "parser": PARSER_NAME,
            "parser_version": PARSER_VERSION,
            "cache_key": key_hash,
            "pdf_sha256": pdf_sha,
            "generated_at": _now(),
            "translation": translation,
            "translation_complete": bool(translation.get("complete")),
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
