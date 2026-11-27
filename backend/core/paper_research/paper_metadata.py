"""从原始 arXiv HTML 恢复署名和单位，不重新生成正文块。

支持常规 affiliation 节点，以及作者／贡献者上标引用的单位脚注。
后者只沿署名区和明确的作者贡献章节查找，避免把参考文献、致谢资助者、
邮箱或普通正文脚注当成作者单位。原始 HTML 的解析按文件版本缓存。
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from bs4 import BeautifulSoup
from filelock import FileLock

METADATA_VERSION = 1


def _text(node) -> str:
    copy = BeautifulSoup(str(node), "html.parser")
    for extra in copy.select(".ltx_note, .ltx_note_mark, .ltx_note_type, .ltx_sup, img"):
        extra.decompose()
    return re.sub(r"\s+", " ", copy.get_text(" ", strip=True)).strip()


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))


def _institution(text: str) -> str:
    text = re.sub(r"^(?:Affiliation|Address)\s*:\s*", "", text, flags=re.I).strip()
    if not text or len(text) > 240 or re.search(r"https?://|@", text):
        return ""
    if re.search(r"\b(?:equal contribution|corresponding author|supported by|acknowledge|work done|internship|funded by)\b", text, re.I):
        return ""
    return text


def extract_arxiv_metadata(html: str) -> dict:
    """解析结构化署名，不根据被引用机构或作者外部履历推断单位。"""
    soup = BeautifulSoup(html, "html.parser")
    author_areas = soup.select(".ltx_authors")
    byline = _unique([_text(node) for area in author_areas for node in area.select(".ltx_personname")])
    groups = [name for name in byline if re.search(r"\b(?:collaborators|consortium|team|collaboration|lab|laboratory)\b", name, re.I)]
    affiliations = []
    for area in author_areas:
        for node in area.select(".ltx_role_affiliation, .ltx_affiliation"):
            affiliations.append(_institution(_text(node)))

    # 贡献者可能放在附录；仅允许明确标记作者/贡献者信息的章节作为引用起点。
    areas = list(author_areas)
    for heading in soup.select(".ltx_title_section, .ltx_title_appendix"):
        if re.search(r"\b(?:contributions?|contributors?|author information|author affiliations?)\b", heading.get_text(" ", strip=True), re.I):
            section = heading.find_parent(["section", "div"], class_=re.compile(r"ltx_(?:section|appendix)"))
            if section:
                areas.append(section)
    labels: set[str] = set()
    targets: set[str] = set()
    for area in areas:
        # 参考文献和致谢正文不参与：只读署名或列表中的贡献者上标。
        supers = area.select(".ltx_personname .ltx_sup, .ltx_item .ltx_sup")
        if area in author_areas:
            supers += area.select(".ltx_sup, .ltx_note_mark")
        for sup in supers:
            mark = sup.get_text("", strip=True)
            if re.fullmatch(r"\d+(?:\s*[,，]\s*\d+)*", mark):
                labels.update(re.findall(r"\d+", mark))
                for link in sup.select('a[href^="#"]'):
                    targets.add(link["href"][1:])
    notes = []
    for note in soup.select(".ltx_role_footnotetext, .ltx_note[id]"):
        # 接受独立 footnotetext，以及作者上标直接链接的普通脚注。
        if "ltx_role_footnotetext" not in note.get("class", []) and note.get("id") not in targets:
            continue
        mark = note.select_one(".ltx_note_mark")
        label = mark.get_text("", strip=True) if mark else ""
        if label not in labels and note.get("id") not in targets:
            continue
        content = note.select_one(".ltx_note_content") or note
        text = _institution(_text(content))
        if text:
            affiliations.append(text)
            notes.append({"label": label, "name": text, "anchor": note.get("id", "")})
    return {"author_groups": groups, "affiliations": _unique(affiliations), "affiliation_notes": notes}


@lru_cache(maxsize=64)
def _cached_metadata(path: str, mtime_ns: int, size: int) -> dict:
    return extract_arxiv_metadata(Path(path).read_text(encoding="utf-8"))


def read_document_metadata(html_path: Path) -> dict | None:
    """Read the cached byline and affiliation extraction for the original HTML."""
    if not html_path.is_file():
        return None
    stat = html_path.stat()
    return _cached_metadata(str(html_path.resolve()), stat.st_mtime_ns, stat.st_size)


def merge_document_metadata(doc: dict, metadata: dict | None) -> dict:
    """兼容旧缓存：只补充元信息，完整保留正文、译文、块 id 和其他字段。"""
    if metadata is None:
        return dict(doc)
    original = _unique([*doc.get("affiliations_original", doc.get("affiliations", [])), *metadata["affiliations"]])
    return {
        **doc, "author_groups": _unique([*doc.get("author_groups", []), *metadata["author_groups"]]),
        "affiliations": _unique([*doc.get("affiliations", []), *metadata["affiliations"]]),
        "affiliations_original": original,
        "affiliation_notes": metadata["affiliation_notes"], "metadata_parser_version": METADATA_VERSION,
    }


def enrich_document(doc: dict, html_path: Path) -> dict:
    return merge_document_metadata(doc, read_document_metadata(html_path))


def refresh_metadata(key: str) -> dict:
    """修复指定论文已经落盘的元信息；幂等、原子写入，不重建或翻译正文。"""
    from .papers import sources
    root = sources(key) / "paper_html"
    path = root / "doc.json"
    with FileLock(str(root / "metadata.lock"), timeout=10):
        doc = json.loads(path.read_text(encoding="utf-8"))
        result = enrich_document(doc, root / "arxiv.html")
        if result != doc:
            tmp = path.with_suffix(".metadata.tmp")
            tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
    return {"paper": key, "changed": result != doc, "author_groups": result.get("author_groups", []), "affiliations": result.get("affiliations", [])}
