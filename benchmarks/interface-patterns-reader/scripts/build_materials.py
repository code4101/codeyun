"""Build the CodeYun Bench materials package for 《界面设计模式》.

Stage 1 (``assemble``) merges the existing reader JSON into one clean
``materials/book.json``: chapters -> sections -> patterns, five-part content or
raw short-form text, figure captions with image paths, no printed page numbers.

Stage 2 (``figures``) crops the remaining figures from the scanned PDF.  OCR
boxes are produced on a 3x render of the page (``pix = pt * 3``), so a page is
rendered once at scale 3 and each figure caption's block box is used to locate
the artwork directly above (or below) it.

Run from the repository root:
    uv run python benchmarks/interface-patterns-reader/scripts/build_materials.py assemble
    uv run python benchmarks/interface-patterns-reader/scripts/build_materials.py figures
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve()
OUT = HERE.parents[1]
ROOT = HERE.parents[3]
SRC = ROOT / "frontend/public/demo/interface-patterns"
FIG54 = ROOT / "frontend/public/demo/interface-patterns-5.4"
MATERIALS = OUT / "materials"
REPORTS = OUT / "reports"
CACHE = REPORTS / ".cache"
PDF = Path(r"C:\home\chenkunze\data\m2603codeyun\codepc_mf\pdf-documents\user_2\4234852928ae49d2df87b328424e2fa4d5d6010ccd4a8627fdd4ef154a0b5995.pdf")
PDF_ID = 1071775612099501
API = "http://localhost:8000"
DROP_SECTIONS = {"sec-front-1", "sec-front-2", "sec-front-3", "sec-front-5"}
PHOTO_SCALE = 3.0

CJK = r"\u4e00-\u9fff"


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


def clean(text: str) -> str:
    """Remove print-page artefacts without rewriting the prose."""
    value = (text or "").replace("\u00a0", " ")
    value = re.sub(r"原书\s*[pP]\.\s*\d+", "", value)
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\s+([，。；：！？、）】》”’])", r"\1", value)
    return value.strip()


def paragraphs(items: Any) -> list[str]:
    out: list[str] = []
    for item in items or []:
        if isinstance(item, dict):
            kind = item.get("type")
            if kind not in {"p", "li"}:
                continue
            text = item.get("text") or ""
            out.append(("· " if kind == "li" else "") + text)
        elif isinstance(item, str):
            out.append(item)
    return [clean(value) for value in out if clean(value)]


def figure_entry(raw: dict[str, Any]) -> dict[str, Any]:
    entry: dict[str, Any] = {"caption": clean(raw.get("caption") or "")}
    if raw.get("page"):
        entry["_page"] = raw["page"]
    image = raw.get("image")
    if image:
        entry["image"] = image
        entry["confidence"] = "high"
    else:
        entry["image"] = None
        entry["confidence"] = "missing"
    if raw.get("w") and raw.get("h"):
        entry["w"], entry["h"] = raw["w"], raw["h"]
    return entry


def pattern_payload(pid: str) -> dict[str, Any]:
    raw = load(SRC / "patterns" / f"{pid}.json")
    payload: dict[str, Any] = {"id": pid, "no": raw.get("no") or "", "title": clean(raw.get("title") or "")}
    content = []
    for block in raw.get("content") or []:
        figures = [figure_entry(item) for item in block.get("figures") or []]
        paras = paragraphs(block.get("paras"))
        if not paras and not figures:
            continue
        content.append({"label": block.get("label") or "", "paras": paras, "figures": figures})
    if content:
        payload["content"] = content
        payload["raw"] = []
    else:
        payload["content"] = []
        payload["raw"] = paragraphs(raw.get("raw"))
    # Figures that live outside the five-part blocks still belong to the pattern.
    loose = [figure_entry(item) for item in raw.get("figures") or []]
    if loose and not any(f.get("image") for block in payload["content"] for f in block["figures"]):
        payload["rawFigures"] = loose
    return payload


def build_book() -> tuple[dict[str, Any], dict[str, Any]]:
    index = load(SRC / "index.json")
    chapters = []
    appendix = []
    defects: list[dict[str, Any]] = []
    structured = short = figure_total = image_total = 0
    pattern_ids: set[str] = set()

    for chapter in index["chapters"]:
        if chapter["id"] == "ch-front":
            for section in chapter["sections"]:
                if section["id"] != "sec-front-4":
                    continue
                parts = []
                for ref in section["patterns"]:
                    pattern = pattern_payload(ref["id"])
                    parts.append({"id": pattern["id"], "title": pattern["title"], "paras": pattern["raw"]})
                appendix.append({"id": "appendix-preface", "title": "前言与致谢", "parts": parts})
            continue
        if chapter["id"] == "ch-refs":
            for section in chapter["sections"]:
                intro = paragraphs(load(SRC / "sections" / f"{section['id']}.json").get("intro"))
                appendix.append({"id": "appendix-references", "title": "参考文献", "paras": intro})
            continue

        sections = []
        for section in chapter["sections"]:
            source = load(SRC / "sections" / f"{section['id']}.json")
            patterns = []
            for ref in section["patterns"]:
                payload = pattern_payload(ref["id"])
                if payload["id"] in pattern_ids:
                    defects.append({"kind": "duplicate-id", "pattern": payload["id"]})
                pattern_ids.add(payload["id"])
                if payload["content"]:
                    structured += 1
                else:
                    short += 1
                blocks = payload["content"] + [{"figures": payload.get("rawFigures") or []}]
                for block in blocks:
                    for figure in block.get("figures") or []:
                        figure_total += 1
                        if figure.get("image"):
                            image_total += 1
                        else:
                            defects.append({"kind": "figure-missing", "pattern": payload["id"], "caption": figure["caption"]})
                patterns.append(payload)
            sections.append({
                "id": section["id"],
                "no": section.get("no") or "",
                "title": clean(section["title"]),
                "intro": paragraphs(source.get("intro")),
                "introFigures": [figure_entry(item) for item in source.get("introFigures") or []],
                "patterns": patterns,
            })
        chapters.append({"id": chapter["id"], "title": clean(chapter["title"]), "sections": sections})

    book = {
        "meta": {
            "title": "界面设计模式",
            "subtitle": "Designing Interfaces",
            "edition": "第2版",
            "author": "Jenifer Tidwell",
            "translator": "De Dream",
            "chapterCount": len(chapters),
            "sectionCount": sum(len(chapter["sections"]) for chapter in chapters),
            "patternCount": sum(len(section["patterns"]) for chapter in chapters for section in chapter["sections"]),
        },
        "chapters": chapters,
        "appendices": appendix,
    }
    stats = {
        "structured": structured,
        "short": short,
        "figures": figure_total,
        "images": image_total,
        "defects": defects,
    }
    return book, stats


def copy_54() -> int:
    target = MATERIALS / "figures/5.4"
    target.mkdir(parents=True, exist_ok=True)
    count = 0
    for source in sorted(FIG54.glob("*.webp")):
        shutil.copy2(source, target / source.name)
        count += 1
    return count


def rewrite_image_paths(book: dict[str, Any]) -> None:
    def fix(entry: dict[str, Any]) -> None:
        image = entry.get("image")
        if image and image.startswith("interface-patterns-5.4/"):
            entry["image"] = "figures/5.4/" + image.split("/", 1)[1]

    for chapter in book["chapters"]:
        for section in chapter["sections"]:
            for entry in section.get("introFigures") or []:
                fix(entry)
            for pattern in section["patterns"]:
                for entry in pattern.get("rawFigures") or []:
                    fix(entry)
                for block in pattern["content"]:
                    for entry in block.get("figures") or []:
                        fix(entry)


def assemble() -> None:
    book, stats = build_book()
    copied = copy_54()
    rewrite_image_paths(book)
    pages: dict[str, int] = {}
    for chapter in book["chapters"]:
        for section in chapter["sections"]:
            for pattern in section["patterns"]:
                index = 0
                for block in pattern["content"]:
                    for entry in block.get("figures") or []:
                        index += 1
                        page = entry.pop("_page", None)
                        if page:
                            pages[f"{pattern['id']}|{index}"] = int(page)
                for entry in pattern.get("rawFigures") or []:
                    index += 1
                    page = entry.pop("_page", None)
                    if page:
                        pages[f"{pattern['id']}|{index}"] = int(page)
            for entry in section.get("introFigures") or []:
                entry.pop("_page", None)
    dump(REPORTS / "figure-pages.json", pages)
    dump(MATERIALS / "book.json", book)
    report = {
        "book": book["meta"],
        "structuredPatterns": stats["structured"],
        "shortPatterns": stats["short"],
        "figureEntries": stats["figures"],
        "figureImages": stats["images"],
        "figures54Copied": copied,
        "defects": stats["defects"],
    }
    dump(REPORTS / "quality-report.json", report)
    dump(REPORTS / "defects.internal.json", stats["defects"])
    print(json.dumps({k: v for k, v in report.items() if k != "defects"}, ensure_ascii=False))


def page_blocks(page: int) -> list[dict[str, Any]]:
    cached = CACHE / "pages" / f"{page}.json"
    if cached.exists():
        return load(cached)
    import requests

    response = requests.get(f"{API}/api/pdf-documents/{PDF_ID}/reading-pages", params={"start": page, "end": page}, timeout=120)
    response.raise_for_status()
    rows = response.json()
    blocks = rows[0]["blocks"] if rows else []
    dump(cached, blocks)
    return blocks


def norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def locate_caption(blocks: list[dict[str, Any]], caption: str) -> dict[str, Any] | None:
    wanted = norm(caption)
    head = wanted[:14]
    for block in blocks:
        text = norm(block.get("text"))
        if head and head in text:
            return block
    return None


def crop_figure(document, page: int, caption: str, target: Path) -> dict[str, Any]:
    import pymupdf

    blocks = page_blocks(page)
    caption_block = locate_caption(blocks, caption)
    if not caption_block:
        return {"confidence": "missing", "reason": "caption-not-found"}
    box = caption_block.get("box") or []
    if len(box) != 4:
        return {"confidence": "missing", "reason": "caption-box-missing"}
    cx, cy, cw, ch = box
    text_blocks = [b for b in blocks if b.get("box") and norm(b.get("text"))]
    above = [b for b in text_blocks if b["box"][1] + b["box"][3] <= cy + 2 and b is not caption_block]
    below = [b for b in text_blocks if b["box"][1] >= cy + ch - 2 and b is not caption_block]
    column = [b for b in text_blocks if b["box"][0] < cx + cw and b["box"][0] + b["box"][2] > cx]

    def region(top: float, bottom: float) -> tuple[float, float, float, float] | None:
        if bottom - top < 90:
            return None
        left = min(b["box"][0] for b in column) - 6
        right = max(b["box"][0] + b["box"][2] for b in column) + 6
        return left, top, right, bottom

    candidates = []
    if above:
        previous = max(above, key=lambda b: b["box"][1] + b["box"][3])
        top = previous["box"][1] + previous["box"][3] + 8
        candidates.append(("above", region(top, cy - 6)))
    if below:
        following = min(below, key=lambda b: b["box"][1])
        bottom = following["box"][1] - 8
        candidates.append(("below", region(cy + ch + 6, bottom)))
    for where, rect in candidates:
        if not rect:
            continue
        left, top, right, bottom = rect
        target_page = document.load_page(page - 1)
        pix = target_page.get_pixmap(matrix=pymupdf.Matrix(PHOTO_SCALE, PHOTO_SCALE), clip=pymupdf.Rect(left / PHOTO_SCALE, top / PHOTO_SCALE, right / PHOTO_SCALE, bottom / PHOTO_SCALE), alpha=False)
        target.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(target.with_suffix(".png")))
        return {"confidence": "medium", "where": where, "rect": [round(v) for v in rect]}
    return {"confidence": "missing", "reason": "no-gap"}


def figures() -> None:
    book = load(MATERIALS / "book.json")
    import pymupdf

    manifest: list[dict[str, Any]] = []
    pages = load(REPORTS / "figure-pages.json")
    document = pymupdf.open(str(PDF))
    for chapter in book["chapters"]:
        for section in chapter["sections"]:
            for pattern in section["patterns"]:
                blocks = pattern["content"] + [{"figures": pattern.get("rawFigures") or []}]
                index = 0
                for block in blocks:
                    for entry in block.get("figures") or []:
                        if entry.get("image"):
                            continue
                        index += 1
                        target = MATERIALS / "figures/ocr" / pattern["id"] / f"fig-{index}.webp"
                        page = pages.get(f"{pattern['id']}|{index}")
                        if not page:
                            manifest.append({"pattern": pattern["id"], "caption": entry["caption"], "confidence": "missing", "reason": "page-unknown"})
                            continue
                        info = crop_figure(document, int(page), entry["caption"], target)
                        manifest.append({"pattern": pattern["id"], "caption": entry["caption"], "page": page, **info})
                        if info.get("confidence") != "missing":
                            entry["image"] = f"figures/ocr/{pattern['id']}/fig-{index}.webp"
                            entry["confidence"] = info["confidence"]
                        else:
                            entry["confidence"] = "missing"
    document.close()
    dump(MATERIALS / "book.json", book)
    dump(REPORTS / "figure-manifest.json", manifest)
    summary = {}
    for row in manifest:
        summary[row["confidence"]] = summary.get(row["confidence"], 0) + 1
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["assemble", "figures"])
    args = parser.parse_args()
    if args.stage == "assemble":
        assemble()
    else:
        figures()
