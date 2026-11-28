"""作者库：稳定身份、中文署名、机构、论文角色、外部 ID 与证据。

昵称和拼音只参与召回，不用来认定身份。论文页面只有在作者库里存在明确
paper association 时才会自动使用中文名；没有关联的论文不会跨篇猜测。
数据库按运行实例保存，仓库内 JSON 只是可审计、可版本化的初始种子。
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import fnmatch
import json
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Iterator

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from backend.core.access.feature_access_guard import require_feature_access_dependency
from .settings import get_settings
from backend.core.services.gateway_snapshots import accepts_local_gateway_snapshot, uses_safe_json_numbers

FEATURE_KEY = "paper-research.papers"
guard = Depends(require_feature_access_dependency(FEATURE_KEY))
router = APIRouter(prefix="/authors", tags=["paper-authors"])
AUTHOR_SEARCH_MEDIA_TYPE = "application/vnd.codeyun.paper-author-search-snapshot+json"
AUTHOR_SEARCH_MAX_BYTES = 4 * 1024 * 1024
SEED_PATH = Path(__file__).parent / "data" / "authors.json"
_LOCK = threading.RLock()


@dataclass(frozen=True)
class AuthorStore:
    path: Path


def store() -> AuthorStore:
    return AuthorStore(get_settings().data_dir / "authors.sqlite3")


def _json_dump(value: Any) -> str:
    return json.dumps(value or [], ensure_ascii=False, separators=(",", ":"))


def _json_load(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def _normalize(value: Any) -> str:
    """检索键：忽略大小写、空白与常见标点，保留汉字和字母数字。"""
    return re.sub(r"[^0-9a-z\u3400-\u9fff]+", "", str(value or "").casefold())


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def _initialize(connection: sqlite3.Connection, seed_path: Path = SEED_PATH) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS authors (
          id TEXT PRIMARY KEY,
          canonical_name_en TEXT NOT NULL,
          canonical_name_zh TEXT,
          aliases_json TEXT NOT NULL,
          pinyin_variants_json TEXT NOT NULL,
          external_ids_json TEXT NOT NULL,
          homepage TEXT,
          affiliations_json TEXT NOT NULL,
          identity_confidence TEXT NOT NULL,
          zh_name_status TEXT NOT NULL,
          notes TEXT NOT NULL,
          verified_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          paper_patterns_json TEXT NOT NULL DEFAULT '[]'
        );
        CREATE TABLE IF NOT EXISTS author_papers (
          author_id TEXT NOT NULL,
          paper_id TEXT NOT NULL,
          role TEXT NOT NULL,
          author_order INTEGER,
          name_as_published TEXT NOT NULL,
          affiliation_as_published TEXT,
          PRIMARY KEY (author_id, paper_id)
        );
        CREATE TABLE IF NOT EXISTS author_evidence (
          author_id TEXT NOT NULL,
          source_type TEXT NOT NULL,
          title TEXT NOT NULL,
          url TEXT NOT NULL,
          quote TEXT NOT NULL,
          checked_at TEXT NOT NULL,
          PRIMARY KEY (author_id, source_type, url, quote)
        );
        CREATE INDEX IF NOT EXISTS authors_name_zh_idx ON authors(canonical_name_zh);
        CREATE INDEX IF NOT EXISTS author_papers_paper_idx ON author_papers(paper_id);
        """
    )
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    version = str(seed.get("version", 1))
    row = connection.execute("SELECT value FROM metadata WHERE key='seed_version'").fetchone()
    if row and row["value"] == version:
        return
    seeded_ids = [str(author["id"]) for author in seed.get("authors", [])]
    connection.execute("BEGIN IMMEDIATE")
    for author in seed.get("authors", []):
        connection.execute(
            """
            INSERT INTO authors (
              id, canonical_name_en, canonical_name_zh, aliases_json,
              pinyin_variants_json, external_ids_json, homepage,
              affiliations_json, identity_confidence, zh_name_status, notes,
              verified_at, updated_at, paper_patterns_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              canonical_name_en=excluded.canonical_name_en,
              canonical_name_zh=excluded.canonical_name_zh,
              aliases_json=excluded.aliases_json,
              pinyin_variants_json=excluded.pinyin_variants_json,
              external_ids_json=excluded.external_ids_json,
              homepage=excluded.homepage,
              affiliations_json=excluded.affiliations_json,
              identity_confidence=excluded.identity_confidence,
              zh_name_status=excluded.zh_name_status,
              notes=excluded.notes,
              verified_at=excluded.verified_at,
              updated_at=excluded.updated_at,
              paper_patterns_json=excluded.paper_patterns_json
            """,
            (
                author["id"], author["canonical_name_en"], author.get("canonical_name_zh"),
                _json_dump(author.get("aliases")), _json_dump(author.get("pinyin_variants")),
                _json_dump(author.get("external_ids")), author.get("homepage"),
                _json_dump(author.get("affiliations")), author.get("identity_confidence", "supported"),
                author.get("zh_name_status", "not_found"), author.get("notes", ""),
                author.get("verified_at", seed.get("updated_at", "")), seed.get("updated_at", ""),
                _json_dump(author.get("paper_patterns")),
            ),
        )
        connection.execute("DELETE FROM author_papers WHERE author_id=?", (author["id"],))
        for paper in author.get("papers", []):
            connection.execute(
                "INSERT INTO author_papers VALUES (?, ?, ?, ?, ?, ?)",
                (
                    author["id"], paper["paper_id"], paper.get("role", "contributor"),
                    paper.get("author_order"), paper.get("name_as_published", author["canonical_name_en"]),
                    paper.get("affiliation_as_published"),
                ),
            )
        connection.execute("DELETE FROM author_evidence WHERE author_id=?", (author["id"],))
        for evidence in author.get("evidence", []):
            connection.execute(
                "INSERT INTO author_evidence VALUES (?, ?, ?, ?, ?, ?)",
                (
                    author["id"], evidence.get("source_type", "other"), evidence.get("title", ""),
                    evidence.get("url", ""), evidence.get("quote", ""), evidence.get("checked_at", ""),
                ),
            )
    # The JSON seed is the audited source of truth for this first version. Remove
    # rows no longer present so a renamed/rejected identity cannot survive an
    # otherwise successful version bump.
    placeholders = ",".join("?" for _ in seeded_ids)
    if seeded_ids:
        stale = [row["id"] for row in connection.execute(
            f"SELECT id FROM authors WHERE id NOT IN ({placeholders})", seeded_ids
        ).fetchall()]
        for author_id in stale:
            connection.execute("DELETE FROM author_evidence WHERE author_id=?", (author_id,))
            connection.execute("DELETE FROM author_papers WHERE author_id=?", (author_id,))
            connection.execute("DELETE FROM authors WHERE id=?", (author_id,))
    connection.execute(
        "INSERT INTO metadata(key, value) VALUES('seed_version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (version,),
    )
    connection.commit()


@contextmanager
def _database() -> Iterator[sqlite3.Connection]:
    current = store()
    with _LOCK:
        connection = _connect(current.path)
        try:
            _initialize(connection)
            yield connection
        finally:
            connection.close()


def _paper_titles(paper_ids: set[str]) -> dict[str, str]:
    if not paper_ids:
        return {}
    try:
        from .paper_library import papers
        registry = papers()
    except Exception:
        registry = {}
    return {paper_id: (registry.get(paper_id) or {}).get("topic") or paper_id for paper_id in paper_ids}


def _author_from_row(row: sqlite3.Row, papers: list[dict[str, Any]] | None = None,
                     evidence: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "id": row["id"],
        "canonical_name_en": row["canonical_name_en"],
        "canonical_name_zh": row["canonical_name_zh"],
        "aliases": _json_load(row["aliases_json"], []),
        "pinyin_variants": _json_load(row["pinyin_variants_json"], []),
        "external_ids": _json_load(row["external_ids_json"], {}),
        "homepage": row["homepage"],
        "affiliations": _json_load(row["affiliations_json"], []),
        "identity_confidence": row["identity_confidence"],
        "zh_name_status": row["zh_name_status"],
        "notes": row["notes"],
        "verified_at": row["verified_at"],
        "updated_at": row["updated_at"],
        "paper_patterns": _json_load(row["paper_patterns_json"], []),
        **({"papers": papers} if papers is not None else {}),
        **({"evidence": evidence} if evidence is not None else {}),
    }


def _searchable_fields(author: dict[str, Any], papers: list[dict[str, Any]] | None = None) -> list[str]:
    fields = [
        author["id"], author["canonical_name_en"], author.get("canonical_name_zh") or "",
        *author.get("aliases", []), *author.get("pinyin_variants", []), *author.get("affiliations", []),
        # Account handles and persistent IDs help find the evidence-backed person.
        # They are search fields only, never aliases for matching paper signatures.
        *(author.get("external_ids") or {}).values(),
    ]
    for paper in papers or []:
        fields.extend([
            paper.get("paper_id", ""), paper.get("title", ""), paper.get("role_label", ""),
            paper.get("name_as_published", ""), paper.get("affiliation_as_published", ""),
        ])
    # A paper can identify an author without establishing their affiliation at
    # publication time. SQLite returns that optional column as None; do not
    # invent an institution just to make full-text search work.
    return [str(field) for field in fields if field is not None]


def _name_search_keys(author: dict[str, Any]) -> list[str]:
    names = [author["id"], author["canonical_name_en"], author.get("canonical_name_zh") or "",
             *author.get("aliases", []), *author.get("pinyin_variants", [])]
    return [_normalize(name) for name in names if name]


def _matches_paper(author: dict[str, Any], papers: list[dict[str, Any]], paper_id: str) -> bool:
    return (
        not paper_id
        or any(paper.get("paper_id") == paper_id for paper in papers)
        or any(fnmatch.fnmatchcase(paper_id, pattern) for pattern in author.get("paper_patterns", []))
    )


def _score(author: dict[str, Any], papers: list[dict[str, Any]], query: str, affiliation: str,
           paper_id: str) -> int | None:
    q = _normalize(query)
    if q:
        normalized_names = _name_search_keys(author)
        if q in normalized_names:
            score = 120
        elif any(name.startswith(q) for name in normalized_names):
            score = 95
        elif any(q in name for name in normalized_names):
            score = 80
        elif q in _normalize(" ".join(_searchable_fields(author, papers))):
            score = 55
        else:
            return None
    else:
        score = 0
    if affiliation:
        a = _normalize(affiliation)
        if not any(a in _normalize(item) for item in author.get("affiliations", [])):
            return None
        score += 20
    if paper_id:
        if not _matches_paper(author, papers, paper_id):
            return None
        score += 20
    return score


def search_authors(query: str = "", affiliation: str = "", paper_id: str = "", limit: int = 100) -> list[dict[str, Any]]:
    """Return the first search page; use search_author_page to browse the full registry."""
    return search_author_page(query, affiliation, paper_id, limit)["items"]


def _search_author_records() -> Iterator[dict[str, Any]]:
    """Read author identities and explicit paper associations from one store generation."""
    with _database() as connection:
        rows = connection.execute("SELECT * FROM authors").fetchall()
        associations = connection.execute("SELECT * FROM author_papers").fetchall()
    by_author: dict[str, list[dict[str, Any]]] = {}
    for association in associations:
        by_author.setdefault(association["author_id"], []).append(dict(association))
    title_map = _paper_titles({item["paper_id"] for items in by_author.values() for item in items})
    for row in rows:
        author = _author_from_row(row)
        papers = []
        for item in by_author.get(author["id"], []):
            papers.append({**item, "title": title_map.get(item["paper_id"], item["paper_id"]),
                           "role_label": ROLE_LABELS.get(item["role"], item["role"])})
        if papers:
            author["papers"] = papers
        yield author


def search_author_page(query: str = "", affiliation: str = "", paper_id: str = "",
                       limit: int = 100, offset: int = 0) -> dict[str, Any]:
    """Page over the ranked matches without losing the total at the per-request limit."""
    result: list[tuple[int, dict[str, Any]]] = []
    for author in _search_author_records():
        score = _score(author, author.get("papers", []), query, affiliation, paper_id)
        if score is not None:
            result.append((score, author))
    result.sort(key=lambda entry: (
        -entry[0], entry[1]["zh_name_status"] != "verified",
        entry[1]["canonical_name_zh"] is None, entry[1]["canonical_name_en"].casefold(),
    ))
    limit, offset = max(1, min(limit, 200)), max(0, offset)
    items = [author for _, author in result[offset:offset + limit]]
    return {"items": items, "count": len(items), "total": len(result), "offset": offset, "limit": limit}


def _author_search_snapshot(query: str, affiliation: str, paper_id: str, limit: int, offset: int) -> JSONResponse | None:
    """Supply records and identity keys for website ranking without duplicating Unicode case folding."""
    normalized_query = _normalize(query)
    records = []
    for author in _search_author_records():
        papers = author.get("papers", [])
        records.append({
            "author": author,
            "names": _name_search_keys(author) if normalized_query else [],
            "searchable": _normalize(" ".join(_searchable_fields(author, papers))) if normalized_query else "",
            "affiliations": [_normalize(item) for item in author["affiliations"]] if affiliation else [],
            "matches_paper": _matches_paper(author, papers, paper_id),
            "sort_name": author["canonical_name_en"].casefold(),
        })
    body = {
        "records": records, "query": query, "normalized_query": normalized_query,
        "affiliation": _normalize(affiliation) if affiliation else None,
        "has_paper_filter": bool(paper_id), "limit": limit, "offset": offset,
    }
    if not uses_safe_json_numbers(body):
        return None
    response = JSONResponse(body, media_type=AUTHOR_SEARCH_MEDIA_TYPE)
    return response if len(response.body) <= AUTHOR_SEARCH_MAX_BYTES else None


ROLE_LABELS = {
    "main_author": "主要作者",
    "lead_contributor": "共同领导",
    "corresponding_author": "通讯作者",
    "core_contributor": "核心贡献者",
    "referenced_author": "被引作者",
    "contributor": "作者",
}


def author_detail(author_id: str) -> dict[str, Any] | None:
    with _database() as connection:
        row = connection.execute("SELECT * FROM authors WHERE id=?", (author_id,)).fetchone()
        if not row:
            return None
        papers = [dict(item) for item in connection.execute(
            "SELECT * FROM author_papers WHERE author_id=? ORDER BY author_order, paper_id", (author_id,)
        ).fetchall()]
        evidence = [dict(item) for item in connection.execute(
            "SELECT * FROM author_evidence WHERE author_id=? ORDER BY checked_at DESC, title", (author_id,)
        ).fetchall()]
    title_map = _paper_titles({paper["paper_id"] for paper in papers})
    for paper in papers:
        paper["title"] = title_map.get(paper["paper_id"], paper["paper_id"])
        paper["role_label"] = ROLE_LABELS.get(paper["role"], paper["role"])
    return _author_from_row(row, papers, evidence)


def authors_for_paper(paper_id: str, published_names: list[str]) -> dict[str, dict[str, Any]]:
    """Return only identities supported by a paper association.

    Explicit author_papers rows are the strongest evidence and use the exact
    name published on that paper. paper_patterns are reserved for collections
    such as DeepSeek where one reviewed person appears across a stable family
    of papers; even there the full name must match. A Chinese name is returned
    only when the person's zh_name_status is verified.
    """
    with _database() as connection:
        rows = connection.execute("SELECT * FROM authors").fetchall()
        associations = connection.execute(
            "SELECT * FROM author_papers WHERE paper_id=?", (paper_id,)
        ).fetchall()
    names = {_normalize(name): name for name in published_names if name}
    by_id = {row["id"]: row for row in rows}

    def display(author: dict[str, Any], published: str, association: sqlite3.Row | None = None) -> dict[str, Any]:
        zh = author.get("canonical_name_zh") if author["zh_name_status"] == "verified" else None
        return {
            "id": author["id"],
            "zh": zh,
            "url": author.get("homepage"),
            "role": association["role"] if association is not None else None,
            "author_order": association["author_order"] if association is not None else None,
            "identity_confidence": author["identity_confidence"],
            "zh_name_status": author["zh_name_status"],
            "checked": author["verified_at"],
        }

    matched: dict[str, dict[str, Any]] = {}
    # Exact per-paper links normally point directly at name_as_published. This
    # also handles publisher spelling changes without requiring an alias.
    for association in associations:
        row = by_id.get(association["author_id"])
        if row is None:
            continue
        author = _author_from_row(row)
        published = association["name_as_published"]
        if _normalize(published) not in names:
            published = next((
                names.get(_normalize(candidate)) for candidate in
                [author["canonical_name_en"], *author.get("aliases", [])]
                if names.get(_normalize(candidate))
            ), None)
        if published:
            matched[published] = display(author, published, association)

    # Paper-family patterns still require an exact full-name alias match.
    matched_ids = {item["id"] for item in matched.values()}
    for row in rows:
        author = _author_from_row(row)
        if author["id"] in matched_ids or not any(
            fnmatch.fnmatchcase(paper_id, pattern) for pattern in author.get("paper_patterns", [])
        ):
            continue
        candidates = [author["canonical_name_en"], *author.get("aliases", [])]
        published = next((names.get(_normalize(name)) for name in candidates if names.get(_normalize(name))), None)
        if published:
            matched[published] = display(author, published)
    return matched


def find_match_candidates(name: str, affiliation: str = "", paper_id: str = "") -> list[dict[str, Any]]:
    """召回候选并保留证据强度；仅供人工确认，不执行自动合并。"""
    return search_authors(query=name, affiliation=affiliation, paper_id=paper_id)


@router.get("", response_model=dict[str, Any])
def get_authors(q: str = Query("", max_length=120), affiliation: str = Query("", max_length=160),
                paper: str = Query("", max_length=120), limit: int = Query(100, ge=1, le=200),
                offset: int = Query(0, ge=0), user=guard, *, request: Request = None) -> dict[str, Any] | JSONResponse:
    if request is not None and accepts_local_gateway_snapshot(request, AUTHOR_SEARCH_MEDIA_TYPE):
        try:
            snapshot = _author_search_snapshot(q, affiliation, paper, limit, offset)
        except (AttributeError, TypeError, ValueError):
            # Legacy values can be irrelevant to this search but unsuitable as index keys.
            snapshot = None
        if snapshot is not None:
            return snapshot
    return {**search_author_page(q, affiliation, paper, limit, offset), "query": q}


@router.get("/{author_id}")
def get_author(author_id: str, user=guard) -> dict[str, Any]:
    item = author_detail(author_id)
    if item is None:
        raise HTTPException(404, "没有这位作者")
    return item
