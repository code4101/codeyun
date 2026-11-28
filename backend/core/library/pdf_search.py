"""Search completed OCR only. Compact sidecars avoid rereading character geometry.

The PDF is never rendered or recognized by search. Each sidecar is invalidated
by its source page JSON timestamp and cached in a bounded in-process LRU.
"""
import json
import os
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from backend.core.library.pdf_ocr import pdf_ocr_cache_directory


@lru_cache(maxsize=2048)
def _blocks(path: str, mtime: int, size: int):
    source = Path(path)
    sidecar = source.with_suffix(".search.json")
    if sidecar.exists() and sidecar.stat().st_mtime_ns >= mtime:
        try:
            return json.loads(sidecar.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    result = json.loads(source.read_text(encoding="utf-8"))
    lines = {line["line_id"]: line["text"] for line in result["lines"]}
    groups = result.get("layout", {}).get("blocks")
    texts = ["".join(lines.get(id, "") for id in block["line_ids"]) for block in groups] if groups else list(lines.values())
    blocks = ["".join(text.lower().split()) for text in texts]
    fd, temporary = tempfile.mkstemp(dir=source.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(blocks, stream, ensure_ascii=False)
        os.replace(temporary, sidecar)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return blocks


@dataclass(frozen=True)
class PdfSearchScope:
    term: str
    pages: list[tuple[int, Path]]
    scope_pages: int
    offset: int


def read_pdf_search_scope(source: Path, revision: str, query: str, start: int, end: int, offset: int) -> PdfSearchScope:
    """Resolve cached pages and normalize the query with the existing OCR text rules."""
    term = "".join(query.lower().split())
    folder = pdf_ocr_cache_directory(source, revision)
    pages = sorted((int(p.stem), p) for p in folder.glob("*.json")
                   if p.stem.isdecimal() and start <= int(p.stem) <= end)
    return PdfSearchScope(term, pages, end - start + 1, offset)


def iter_pdf_search_blocks(scope: PdfSearchScope):
    """Yield normalized paragraphs for each readable cached page in file order."""
    for page, path in scope.pages:
        try:
            stat = path.stat()
            yield page, _blocks(str(path), stat.st_mtime_ns, stat.st_size)
        except (OSError, ValueError, KeyError):
            continue


def render_pdf_search(scope: PdfSearchScope):
    """Return bounded results plus coverage; matches never cross paragraph boundaries."""
    term, offset = scope.term, scope.offset
    hits, count, indexed = [], 0, 0
    page_matches = []
    if not term:
        return {"hits": [], "pages": [], "total": 0, "indexed_pages": len(scope.pages), "scope_pages": scope.scope_pages}
    for page, blocks in iter_pdf_search_blocks(scope):
        indexed += 1
        occurrence = 0
        first_snippet = ""
        for block_index, text in enumerate(blocks):
            position = text.find(term) if term else -1
            while position >= 0:
                if occurrence == 0:
                    first_snippet = text[max(0, position-24):position+len(term)+40]
                if offset <= count < offset + 50:
                    hits.append({"page": page, "occurrence": occurrence,
                                 "block": block_index, "start": max(0, position-24),
                                 "end": min(len(text), position+len(term)+40),
                                 "snippet": text[max(0, position-24):position+len(term)+40]})
                occurrence += 1
                count += 1
                position = text.find(term, position + len(term))
        if occurrence:
            page_matches.append({"page": page, "count": occurrence, "snippet": first_snippet})
    return {"hits": hits, "pages": page_matches, "total": count, "indexed_pages": indexed, "scope_pages": scope.scope_pages}


def search_pdf_ocr(source: Path, revision: str, query: str, start: int, end: int, offset: int = 0):
    return render_pdf_search(read_pdf_search_scope(source, revision, query, start, end, offset))
