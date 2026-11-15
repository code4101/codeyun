"""Refresh verified author metadata, institution labels, and paper caches.

Usage: uv run python scripts/paper_research/refresh_people.py
The operation is local and deterministic. It never guesses a Chinese name.
"""
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import xlproject.loadenv  # noqa: E402

from backend.core.paper_research import authors  # noqa: E402
from backend.core.paper_research.paper_library import papers, paper_dir  # noqa: E402
from backend.core.paper_research.people import people_for_paper, institution_name  # noqa: E402
from backend.core.paper_research.paper_metadata import enrich_document  # noqa: E402


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(path)


def refresh() -> None:
    # Force seed synchronization before derived files are rebuilt.
    authors.search_authors(limit=1)
    papers_with_zh = 0
    cleaned_docs = 0
    for key in papers():
        source = paper_dir(key) / "sources"
        meta_path = source / "paper.meta.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text("utf-8"))
        doc_path = source / "paper_html" / "doc.json"
        stored_doc = json.loads(doc_path.read_text("utf-8")) if doc_path.exists() else {}
        doc = enrich_document(stored_doc, doc_path.with_name("arxiv.html"))
        original = doc.get("affiliations_original", doc.get("affiliations", []))
        cleaned = [name for name in original if institution_name(name) is not None]
        if doc_path.exists() and (
            doc != stored_doc or doc.get("affiliations_original") != original or doc.get("affiliations") != cleaned
        ):
            doc["affiliations_original"] = original
            doc["affiliations"] = cleaned
            _write_json(doc_path, doc)
            cleaned_docs += 1

        people = people_for_paper(key, meta.get("authors", []), original, None)
        _write_json(source / "paper_people.json", people)
        if any(item.get("zh") for item in people["authors"].values()):
            papers_with_zh += 1

    from backend.core.paper_research.discovery import rebuild_discovery_cache

    rebuild_discovery_cache()
    print(
        f"已刷新作者库、{cleaned_docs} 篇论文的机构缓存、"
        f"{papers_with_zh} 篇论文的中文作者显示；discovery cache 已重建。"
    )


if __name__ == "__main__":
    refresh()
