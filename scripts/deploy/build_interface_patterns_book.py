"""Build the public structured edition of 《界面设计模式》 from the hosted PDF.

The library outline supplies chapter, section and pattern boundaries.  OCR
blocks supply the prose; figure captions stay attached to the pattern that
mentions them.  The reviewed 5.4 text and cropped figures override OCR for that
section.  This script uses public PDF APIs only and writes a small index plus
one JSON file per section and pattern, so the reader only downloads the route it
is showing.  ``--from-book`` can re-split an older single-file snapshot without
reading the PDF again.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_TITLE = "界面设计模式"
DEFAULT_OUT = ROOT / "frontend/public/demo/interface-patterns/index.json"
DEFAULT_CURATED = ROOT / "frontend/public/demo/interface-patterns/curated-5.4.json"
PAGE_BATCH = 24
INDEX_SCHEMA = 3
LABELS = ("它是什么", "什么时候使用", "为什么使用", "如何使用", "示例")
LABEL_BY_NORM = {re.sub(r"\s+", "", label): label for label in LABELS}


def norm(value: str) -> str:
    return re.sub(r"\s+", "", value or "").replace("－", "-").replace("—", "-")


def clean(value: str) -> str:
    text = (value or "").replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n\s*", " ", text)
    text = re.sub(r"\s+([，。；：！？、）】》”’])", r"\1", text)
    text = re.sub(r"([（【《“‘])\s+", r"\1", text)
    return text.strip()


def is_figure(text: str) -> bool:
    text = clean(text)
    return bool(re.match(r"^图\s*\d+\s*[-－—]\s*\d+", text)) and len(text) <= 80 and "。" not in text


def is_url(text: str) -> bool:
    return bool(re.match(r"^https?://", clean(text)))


def is_noise(block: dict[str, Any], *, examples: bool = False) -> bool:
    text = clean(block.get("text", ""))
    if not text or block.get("kind") == "marginal":
        return True
    if re.fullmatch(r"[\d\s第章节页]+", text):
        return True
    font_size = block.get("font_size_estimate_pt") or 0
    if font_size and font_size < 7.0:
        return True
    if examples and not re.search(r"[\u4e00-\u9fff]", text) and len(text) < 100:
        return True
    if examples and font_size and font_size < 8.2 and len(text) < 100 and not re.search(r"[。；！？]", text):
        return True
    if examples and len(text) < 12 and not re.search(r"[。，；：！？、“”]", text) and not text.startswith("·"):
        return True
    return False


def merge_paragraphs(texts: list[str]) -> list[str]:
    merged: list[str] = []
    for value in texts:
        text = clean(value)
        if not text:
            continue
        if merged and not re.search(r"[。！？；：…””』】]$", merged[-1]) and not text.startswith(("·", "•")):
            merged[-1] += text
        else:
            merged.append(text)
    return merged


def api_get(base_url: str, headers: dict[str, str], path: str, params: dict[str, Any] | None = None) -> Any:
    response = requests.get(base_url.rstrip("/") + path, headers=headers, params=params, timeout=120)
    response.raise_for_status()
    return response.json()


def find_book(base_url: str, headers: dict[str, str], title: str) -> dict[str, Any]:
    rows = api_get(base_url, headers, "/api/pdf-documents")
    matches = [row for row in rows if (row.get("display_title") or row.get("title")) == title]
    if not matches:
        raise SystemExit(f"未找到书名为 {title!r} 的 PDF 文档")
    if len(matches) > 1:
        raise SystemExit(f"书名 {title!r} 对应多本 PDF，请改用更明确的标题")
    return matches[0]


def fetch_pages(base_url: str, headers: dict[str, str], pdf_id: int, page_count: int) -> dict[int, dict[str, Any]]:
    pages: dict[int, dict[str, Any]] = {}
    for start in range(1, page_count + 1, PAGE_BATCH):
        end = min(start + PAGE_BATCH - 1, page_count)
        batch = api_get(
            base_url,
            headers,
            f"/api/pdf-documents/{pdf_id}/reading-pages",
            {"start": start, "end": end},
        )
        for page in batch:
            pages[int(page["page"])] = page
        print(f"读取 OCR {start}-{end} / {page_count}", flush=True)
    return pages


def build_outline(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    chapters: list[dict[str, Any]] = []
    chapter: dict[str, Any] | None = None
    section: dict[str, Any] | None = None
    for entry in entries:
        level = int(entry.get("level") or 0)
        if level == 0:
            chapter = {"title": entry["title"], "page": entry.get("page"), "sections": []}
            chapters.append(chapter)
            section = None
            continue
        if chapter is None:
            chapter = {"title": "正文", "page": entry.get("page"), "sections": []}
            chapters.append(chapter)
        if level == 1:
            section = {"title": entry["title"], "page": entry.get("page"), "patterns": []}
            chapter["sections"].append(section)
            continue
        if section is None:
            section = {"title": "模式", "page": entry.get("page"), "patterns": []}
            chapter["sections"].append(section)
        if entry.get("page"):
            section["patterns"].append({"title": entry["title"], "page": entry["page"]})
    return chapters


def split_curated(value: str) -> list[dict[str, str]]:
    chunks = [chunk.strip() for chunk in (value or "").split("·") if chunk.strip()]
    if not chunks:
        return []
    return [{"type": "p", "text": chunks[0]}] + [{"type": "li", "text": chunk} for chunk in chunks[1:]]


def curated_content(pattern: dict[str, Any]) -> list[dict[str, Any]]:
    content = []
    for label, key in (("它是什么", "what"), ("什么时候使用", "when"), ("为什么使用", "why"), ("如何使用", "how")):
        content.append({"label": label, "paras": split_curated(pattern.get(key, "")), "figures": []})
    paragraphs: list[dict[str, str]] = []
    figures: list[dict[str, Any]] = []
    for item in pattern.get("example") or []:
        if item.get("type") == "figure":
            figures.append({
                "image": item.get("image"),
                "caption": item.get("caption"),
                "w": item.get("w"),
                "h": item.get("h"),
            })
        elif item.get("text"):
            paragraphs.append({"type": "p", "text": item["text"]})
    content.append({"label": "示例", "paras": paragraphs, "figures": figures})
    return content


def blocks_between(pages: dict[int, dict[str, Any]], start: int, end: int) -> list[tuple[int, dict[str, Any]]]:
    blocks: list[tuple[int, dict[str, Any]]] = []
    for page_number in range(start, end + 1):
        for block in pages.get(page_number, {}).get("blocks", []):
            blocks.append((page_number, block))
    return blocks


def find_title(blocks: list[tuple[int, dict[str, Any]]], title: str) -> list[int]:
    target = norm(title)
    return [index for index, (_page, block) in enumerate(blocks) if norm(block.get("text", "")) == target]


def extract_standard(blocks: list[tuple[int, dict[str, Any]]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    label_positions: list[tuple[int, str]] = []
    seen: set[str] = set()
    for index, (_page, block) in enumerate(blocks):
        label = LABEL_BY_NORM.get(norm(block.get("text", "")))
        if label and label not in seen:
            seen.add(label)
            label_positions.append((index, label))
    if len(label_positions) < 2:
        return [], [], []

    content: list[dict[str, Any]] = []
    figures: list[dict[str, Any]] = []
    links: list[str] = []
    for position, (start, label) in enumerate(label_positions):
        end = label_positions[position + 1][0] if position + 1 < len(label_positions) else len(blocks)
        paragraphs: list[str] = []
        for page_number, block in blocks[start + 1:end]:
            text = clean(block.get("text", ""))
            if not text or block.get("kind") == "marginal":
                continue
            if is_figure(text):
                figures.append({"page": page_number, "caption": text})
                continue
            if is_url(text):
                links.append(text)
                continue
            if is_noise(block, examples=label == "示例"):
                continue
            paragraphs.append(text)
        content.append({"label": label, "paras": merge_paragraphs(paragraphs), "figures": []})
    return content, figures, links


def extract_raw(blocks: list[tuple[int, dict[str, Any]]]) -> tuple[list[str], list[dict[str, Any]]]:
    paragraphs: list[str] = []
    figures: list[dict[str, Any]] = []
    for page_number, block in blocks:
        text = clean(block.get("text", ""))
        if not text or block.get("kind") == "marginal":
            continue
        if is_figure(text):
            figures.append({"page": page_number, "caption": text})
            continue
        if is_noise(block):
            continue
        paragraphs.append(text)
    return merge_paragraphs(paragraphs), figures


def drop_pattern_list(paragraphs: list[str]) -> list[str]:
    return [text for text in paragraphs if not re.match(r"^\s*\d+\s*[.、]", text)]


def assign_ids(chapters: list[dict[str, Any]]) -> None:
    for chapter_index, chapter in enumerate(chapters):
        match = re.search(r"第(\d+)章", chapter["title"])
        chapter["key"] = match.group(1) if match else (
            "front" if chapter_index == 0 else ("refs" if "参考" in chapter["title"] else str(chapter_index))
        )
        chapter["id"] = "ch-" + chapter["key"]
        for section_index, section in enumerate(chapter["sections"]):
            match = re.match(r"(\d+\.\d+)", section["title"])
            section["key"] = match.group(1) if match else f'{chapter["key"]}-{section_index + 1}'
            section["id"] = "sec-" + section["key"]
            section["no"] = section["key"] if match else ""
            for pattern_index, pattern in enumerate(section["patterns"]):
                pattern["no"] = f"{pattern_index + 1:02d}"
                pattern["chapterId"] = chapter["id"]
                pattern["sectionId"] = section["id"]


def next_section_page(chapters: list[dict[str, Any]], chapter_index: int, section_index: int) -> int:
    chapter = chapters[chapter_index]
    for later in chapter["sections"][section_index + 1:]:
        if later.get("page"):
            return int(later["page"])
    for later_chapter in chapters[chapter_index + 1:]:
        for section in later_chapter["sections"]:
            if section.get("page"):
                return int(section["page"])
    return 543


def add_content(
    chapters: list[dict[str, Any]],
    pages: dict[int, dict[str, Any]],
    curated_by_title: dict[str, dict[str, Any]],
) -> None:
    for chapter_index, chapter in enumerate(chapters):
        for section_index, section in enumerate(chapter["sections"]):
            patterns = section["patterns"]
            section_start = int(section.get("page") or (patterns[0]["page"] if patterns else 0))
            first_pattern_page = int(patterns[0]["page"]) if patterns else None
            boundary = next_section_page(chapters, chapter_index, section_index)
            intro_end = (first_pattern_page - 1) if first_pattern_page else (boundary - 1)
            if section_start and intro_end >= section_start:
                intro, intro_figures = extract_raw(blocks_between(pages, section_start, intro_end))
                section["intro"] = drop_pattern_list(intro)
                section["introFigures"] = intro_figures
            else:
                section["intro"] = []
                section["introFigures"] = []

            for pattern_index, pattern in enumerate(patterns):
                start = int(pattern["page"])
                next_pattern = patterns[pattern_index + 1] if pattern_index + 1 < len(patterns) else None
                end = start if next_pattern and next_pattern["page"] == start else (
                    int(next_pattern["page"]) - 1 if next_pattern else boundary - 1
                )
                blocks = blocks_between(pages, start, end)

                title_hits = find_title(blocks, pattern["title"])
                if title_hits:
                    blocks = blocks[title_hits[0] + 1:]
                if next_pattern and next_pattern["page"] == start:
                    next_hits = find_title(blocks, next_pattern["title"])
                    if next_hits:
                        blocks = blocks[:next_hits[0]]

                curated = curated_by_title.get(pattern["title"])
                pattern["curated"] = curated is not None
                pattern["content"] = []
                pattern["raw"] = []
                pattern["figures"] = []
                pattern["links"] = []
                if curated:
                    pattern["id"] = curated["id"]
                    pattern["content"] = curated_content(curated)
                    pattern["image"] = curated.get("image")
                    pattern["caption"] = curated.get("caption")
                    pattern["w"] = curated.get("w")
                    pattern["h"] = curated.get("h")
                    continue

                pattern["id"] = f'{section["key"]}-{pattern_index + 1:02d}'
                content, figures, links = extract_standard(blocks)
                if content:
                    pattern["content"] = content
                    pattern["figures"] = figures
                    pattern["links"] = links
                else:
                    raw, raw_figures = extract_raw(blocks)
                    pattern["raw"] = raw
                    pattern["figures"] = raw_figures


def summarise(chapters: list[dict[str, Any]]) -> None:
    for chapter in chapters:
        chapter["sectionCount"] = len(chapter["sections"])
        chapter["patternCount"] = sum(len(section["patterns"]) for section in chapter["sections"])
        for section in chapter["sections"]:
            section["patternCount"] = len(section["patterns"])


def drop_redundant_sections(chapters: list[dict[str, Any]]) -> None:
    """Drop the printed table of contents; the reader supplies its own navigation."""

    for chapter in chapters:
        chapter["sections"] = [
            section for section in chapter["sections"] if section.get("key") != "front-5"
        ]


def text_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return str(value.get("text") or "")
    return ""


def pattern_excerpt(pattern: dict[str, Any]) -> str:
    content = pattern.get("content") or []
    chosen = next((item for item in content if item.get("label") == "它是什么"), content[0] if content else None)
    for paragraph in (chosen or {}).get("paras") or []:
        text = text_value(paragraph).strip()
        if text:
            return text[:92] + "…" if len(text) > 92 else text
    for paragraph in pattern.get("raw") or []:
        text = text_value(paragraph).strip()
        if text:
            return text[:92] + "…" if len(text) > 92 else text
    return ""


def section_excerpt(section: dict[str, Any]) -> str:
    for paragraph in section.get("intro") or []:
        text = text_value(paragraph).strip()
        if text:
            return text[:90] + "…" if len(text) > 90 else text
    return ""


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def write_split_data(out: Path, book: dict[str, Any], chapters: list[dict[str, Any]]) -> str:
    """Write the route-sized data files and return the content version."""
    source = (str(INDEX_SCHEMA) + json_text({"book": book, "chapters": chapters})).encode("utf-8")
    version = hashlib.sha256(source).hexdigest()[:12]
    base = out.parent
    sections_dir = base / "sections"
    patterns_dir = base / "patterns"
    sections_dir.mkdir(parents=True, exist_ok=True)
    patterns_dir.mkdir(parents=True, exist_ok=True)

    index_chapters: list[dict[str, Any]] = []
    for chapter in chapters:
        index_chapter = {key: chapter.get(key) for key in ("title", "page", "key", "id", "sectionCount", "patternCount")}
        index_chapter["sections"] = []
        for section in chapter["sections"]:
            index_section = {
                key: section.get(key)
                for key in ("title", "page", "key", "id", "no", "patternCount")
            }
            index_section["excerpt"] = section_excerpt(section)
            index_section["patterns"] = []
            for pattern in section["patterns"]:
                index_section["patterns"].append({
                    "id": pattern["id"],
                    "title": pattern.get("title"),
                    "no": pattern.get("no"),
                    "page": pattern.get("page"),
                    "curated": bool(pattern.get("curated")),
                    "excerpt": pattern_excerpt(pattern),
                })
                (patterns_dir / f'{pattern["id"]}.json').write_text(json_text(pattern), encoding="utf-8")
            index_chapter["sections"].append(index_section)
            section_payload = {
                "schema": INDEX_SCHEMA,
                "version": version,
                "id": section["id"],
                "intro": section.get("intro") or [],
                "introFigures": section.get("introFigures") or [],
            }
            (sections_dir / f'{section["id"]}.json').write_text(json_text(section_payload), encoding="utf-8")
        index_chapters.append(index_chapter)

    index = {"schema": INDEX_SCHEMA, "version": version, "book": book, "chapters": index_chapters}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json_text(index), encoding="utf-8")
    return version


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title", default=DEFAULT_TITLE)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--curated", type=Path, default=DEFAULT_CURATED)
    parser.add_argument("--from-book", type=Path, help="re-split an older single-file book.json without reading the PDF")
    args = parser.parse_args()

    if args.from_book:
        output = json.loads(args.from_book.read_text(encoding="utf-8"))
        book = output["book"]
        chapters = output["chapters"]
        drop_redundant_sections(chapters)
        summarise(chapters)
    else:
        from backend.core.access.auth import create_local_owner_session

        session = create_local_owner_session(username="code4101")
        headers = {"Authorization": "Bearer " + session["access_token"]}
        row = find_book(args.base_url, headers, args.title)
        pdf_id = int(row["id"])
        detail = api_get(args.base_url, headers, f"/api/pdf-documents/{pdf_id}")
        outline = api_get(args.base_url, headers, f"/api/pdf-documents/{pdf_id}/outline")
        page_count = int((detail.get("metadata") or {}).get("page_count") or 0)
        if page_count <= 0:
            raise SystemExit("PDF 缺少页数元数据，无法生成全书结构")
        pages = fetch_pages(args.base_url, headers, pdf_id, page_count)
        chapters = build_outline(outline.get("entries") or [])
        for chapter in chapters:
            if not chapter["sections"] and chapter.get("page"):
                chapter["sections"].append({"title": chapter["title"], "page": chapter["page"], "patterns": []})
        assign_ids(chapters)

        curated = json.loads(args.curated.read_text(encoding="utf-8")) if args.curated.is_file() else []
        curated_by_title = {item["cn"]: item for item in curated}
        add_content(chapters, pages, curated_by_title)
        drop_redundant_sections(chapters)
        summarise(chapters)
        book = {
            "title": detail.get("display_title") or detail.get("title") or args.title,
            "subtitle": detail.get("display_subtitle") or "",
            "edition": detail.get("display_edition") or "",
            "author": detail.get("display_author") or "",
            "description": detail.get("description") or "",
            "pageCount": page_count,
            "pdfId": pdf_id,
            "readerUrl": f"/reader?id={pdf_id}",
            "chapterCount": sum(1 for chapter in chapters if str(chapter.get("key", "")).isdigit()),
            "patternCount": sum(chapter["patternCount"] for chapter in chapters),
        }

    version = write_split_data(args.out, book, chapters)

    structured = sum(1 for chapter in chapters for section in chapter["sections"] for pattern in section["patterns"] if pattern["content"])
    raw_only = sum(1 for chapter in chapters for section in chapter["sections"] for pattern in section["patterns"] if pattern["raw"])
    print(
        f"已生成 {args.out.parent} (索引 {args.out.stat().st_size / 1024:.0f} KB，版本 {version})："
        f"{len(chapters)} 章，{sum(len(c['sections']) for c in chapters)} 节，"
        f"{sum(c['patternCount'] for c in chapters)} 个模式；标准结构 {structured}，短文 {raw_only}"
    )


if __name__ == "__main__":
    main()
