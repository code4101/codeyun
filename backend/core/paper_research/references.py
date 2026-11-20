"""参考文献元数据补全：按缺口取公开元数据，严格校验后原子写回 refs.json。

页面请求只读本地缓存数据；本模块由后台调度器按周期运行。数据来源按已有标识和
可核验程度排序：arXiv、DOI/Crossref、原文页/PDF、Semantic Scholar、OpenAlex。
任何题名、年份或第一作者不吻合的候选都不会写入。外部结果与失败冷却保存在
``paper-research/cache/paper-references/state.json``，避免每次全量重查。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlparse
from xml.etree import ElementTree

from curl_cffi import requests
from bs4 import BeautifulSoup
from filelock import FileLock
from sqlmodel import Session

from .settings import get_settings
from .venue_ranks import venue_rank


REFERENCE_ENRICH_TASK_KEY = "paper-reference-enrichment"
CACHE_VERSION = 1
CACHE_TTL_NOT_FOUND = 30 * 24 * 60 * 60
CACHE_TTL_RETRY = 60 * 60
CACHE_MAX_ENTRIES = 2000
REFERENCE_BATCH_SIZE = 48
REQUEST_TIMEOUT = (10, 30)
USER_AGENT = "CodeYun paper reference enrichment (mailto:noreply@code4101.com)"
S2_API_KEY_ENV = "SEMANTIC_SCHOLAR_API_KEY"
_HTTP = requests.Session(impersonate="chrome")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None = None) -> str:
    return (value or _now()).isoformat(timespec="seconds")


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _normal_text(value: Any) -> str:
    text = BeautifulSoup(str(value or ""), "html.parser").get_text(" ")
    text = re.sub(r"\\$[^$]+\\$", " ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[‐‑‒–—−]", "-", text)
    text = text.casefold().replace("&", " and ")
    return " ".join(re.findall(r"[^\\W_]+", text, flags=re.UNICODE))


def _title_score(expected: Any, candidate: Any) -> float:
    a, b = _normal_text(expected), _normal_text(candidate)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def _first_author_surname(author: Any) -> str:
    first = re.split(r",|;|\\band\\b", str(author or ""), maxsplit=1, flags=re.I)[0].strip()
    parts = _normal_text(first).split()
    return parts[-1] if parts else ""


def publication_matches(reference: dict[str, Any], candidate: dict[str, Any]) -> bool:
    """题名、年份、第一作者三重校验，拒绝 API 的相近论文和 fuzzy 误命中。"""
    if _title_score(reference.get("title"), candidate.get("title")) < 0.92:
        return False
    expected_year = int(reference.get("year") or 0)
    candidate_year = int(candidate.get("year") or 0)
    if expected_year and candidate_year and abs(expected_year - candidate_year) > 1:
        return False
    expected_author = _first_author_surname(reference.get("authors"))
    candidate_authors = candidate.get("authors") or []
    joined_authors = " ".join(str(author) for author in candidate_authors)
    if expected_author and joined_authors and expected_author not in _normal_text(joined_authors):
        return False
    return True


def identified_publication_matches(reference: dict[str, Any], candidate: dict[str, Any]) -> bool:
    """已有 DOI/arXiv/S2 标识时允许题名略作扩写，但仍校验年份和第一作者。"""
    if _title_score(reference.get("title"), candidate.get("title")) < 0.78:
        return False
    expected_year = int(reference.get("year") or 0)
    candidate_year = int(candidate.get("year") or 0)
    if expected_year and candidate_year and abs(expected_year - candidate_year) > 1:
        return False
    expected_author = _first_author_surname(reference.get("authors"))
    candidate_authors = candidate.get("authors") or []
    joined_authors = " ".join(str(author) for author in candidate_authors)
    return not expected_author or not joined_authors or expected_author in _normal_text(joined_authors)


def _apply_publication(reference: dict[str, Any], candidate: dict[str, Any]) -> bool:
    """只填空字段；人工摘要、人工出处和已有译名永远不会被自动值覆盖。"""
    changed = False
    for key in ("abstract", "url", "doi", "arxiv", "pdf"):
        value = candidate.get(key)
        if not reference.get(key) and value:
            reference[key] = value
            changed = True
    return changed


def _cache_key(reference: dict[str, Any]) -> str:
    raw = "|".join(
        (
            _normal_text(reference.get("title")),
            str(reference.get("year") or ""),
            _first_author_surname(reference.get("authors")),
        )
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def _load_cache(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        value = {}
    if not isinstance(value, dict) or value.get("version") != CACHE_VERSION:
        value = {"version": CACHE_VERSION}
    value.setdefault("entries", {})
    value.setdefault("provider_cooldowns", {})
    return value


def _save_cache(path: Path, cache: dict[str, Any]) -> None:
    entries = cache.get("entries") or {}
    if len(entries) > CACHE_MAX_ENTRIES:
        ordered = sorted(entries.items(), key=lambda item: item[1].get("checked_at", ""), reverse=True)
        cache["entries"] = dict(ordered[:CACHE_MAX_ENTRIES])
    _atomic_json(path, cache)


def _request_json(
    provider: str,
    url: str,
    cache: dict[str, Any],
    *,
    params: dict[str, Any] | None = None,
) -> tuple[Any | None, str | None]:
    cooldowns = cache.setdefault("provider_cooldowns", {})
    blocked_until = _parse_time(cooldowns.get(provider))
    if blocked_until and blocked_until > _now():
        return None, f"{provider}:cooldown"
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if provider == "semantic_scholar" and os.environ.get(S2_API_KEY_ENV):
        headers["x-api-key"] = os.environ[S2_API_KEY_ENV]
    try:
        response = _HTTP.get(url, params=params, headers=headers, timeout=REQUEST_TIMEOUT)
    except requests.RequestsError as exc:
        return None, f"{provider}:{type(exc).__name__}"
    if response.status_code in {429, 503}:
        cooldowns[provider] = _iso(_now() + timedelta(hours=6))
        return None, f"{provider}:http-{response.status_code}"
    if response.status_code == 404:
        return None, None
    if not response.ok:
        return None, f"{provider}:http-{response.status_code}"
    try:
        return response.json(), None
    except ValueError:
        return None, f"{provider}:invalid-json"


def _arxiv_id(reference: dict[str, Any]) -> str:
    existing = str(reference.get("arxiv") or "").strip()
    if existing:
        return existing
    value = " ".join(str(reference.get(key) or "") for key in ("url", "doi", "venue"))
    match = re.search(r"(?:arxiv:|arxiv\.org/(?:abs|pdf)/|10\.48550/arxiv\.)(\d{4}\.\d{4,5})(?:v\d+)?", value, re.I)
    return match.group(1) if match else ""


def _publication_from_arxiv(reference: dict[str, Any], cache: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    arxiv = _arxiv_id(reference)
    if not arxiv:
        return None, None
    try:
        response = _HTTP.get(
            "https://export.arxiv.org/api/query",
            params={"id_list": arxiv},
            headers={"User-Agent": USER_AGENT},
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        root = ElementTree.fromstring(response.content)
    except (requests.RequestsError, ElementTree.ParseError) as exc:
        return None, f"arxiv:{type(exc).__name__}"
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entry = root.find("a:entry", ns)
    if entry is None:
        return None, None
    candidate = {
        "title": " ".join((entry.findtext("a:title", "", ns) or "").split()),
        "abstract": " ".join((entry.findtext("a:summary", "", ns) or "").split()),
        "authors": [node.findtext("a:name", "", ns) for node in entry.findall("a:author", ns)],
        "year": (entry.findtext("a:published", "", ns) or "")[:4],
        "url": f"https://arxiv.org/abs/{arxiv}",
        "arxiv": arxiv,
        "pdf": f"https://arxiv.org/pdf/{arxiv}",
        "provider": "arxiv",
    }
    return (candidate if identified_publication_matches(reference, candidate) else None), None


def _crossref_publication(item: dict[str, Any]) -> dict[str, Any]:
    date = item.get("published") or item.get("issued") or {}
    parts = (date.get("date-parts") or [[None]])[0]
    authors = []
    for author in item.get("author") or []:
        name = " ".join(part for part in (author.get("given"), author.get("family")) if part)
        if name:
            authors.append(name)
    abstract = BeautifulSoup(str(item.get("abstract") or ""), "html.parser").get_text(" ").strip()
    return {
        "title": " ".join(item.get("title") or []),
        "abstract": abstract,
        "authors": authors,
        "year": parts[0] if parts else None,
        "url": item.get("URL") or (f"https://doi.org/{item['DOI']}" if item.get("DOI") else ""),
        "doi": item.get("DOI"),
        "provider": "crossref",
    }


def _publication_from_doi(reference: dict[str, Any], cache: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    doi = str(reference.get("doi") or "").strip()
    if not doi:
        return None, None
    data, error = _request_json("crossref", f"https://api.crossref.org/works/{quote(doi, safe='')}", cache)
    if error or not isinstance(data, dict):
        return None, error
    candidate = _crossref_publication(data.get("message") or {})
    return (candidate if identified_publication_matches(reference, candidate) else None), None


def _reconstruct_abstract(index: Any) -> str:
    if not isinstance(index, dict):
        return ""
    positioned: list[tuple[int, str]] = []
    for word, places in index.items():
        for place in places or []:
            if isinstance(place, int):
                positioned.append((place, str(word)))
    return " ".join(word for _, word in sorted(positioned)).strip()


def _publication_from_openalex(reference: dict[str, Any], cache: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    data, error = _request_json(
        "openalex",
        "https://api.openalex.org/works",
        cache,
        params={"search": reference.get("title", ""), "per-page": 5, "mailto": "noreply@code4101.com"},
    )
    if error or not isinstance(data, dict):
        return None, error
    for item in data.get("results") or []:
        authors = [
            ((authorship.get("author") or {}).get("display_name") or "")
            for authorship in item.get("authorships") or []
        ]
        open_access = item.get("open_access") or {}
        best_location = item.get("best_oa_location") or {}
        candidate = {
            "title": item.get("display_name") or item.get("title"),
            "abstract": _reconstruct_abstract(item.get("abstract_inverted_index")),
            "authors": authors,
            "year": item.get("publication_year"),
            "url": item.get("doi") or open_access.get("oa_url") or best_location.get("landing_page_url"),
            "doi": str(item.get("doi") or "").removeprefix("https://doi.org/") or None,
            "pdf": best_location.get("pdf_url"),
            "provider": "openalex",
        }
        if publication_matches(reference, candidate):
            return candidate, None
    return None, None


def _semantic_scholar_id(reference: dict[str, Any]) -> str:
    existing = str(reference.get("semantic_scholar") or "").strip()
    if existing:
        return existing
    url = str(reference.get("url") or "")
    match = re.search(r"semanticscholar\\.org/paper/(?:[^/?#]+/)?([0-9a-f]{40})", url, re.I)
    return match.group(1) if match else ""


def _semantic_candidate(item: dict[str, Any]) -> dict[str, Any]:
    external = item.get("externalIds") or {}
    open_pdf = item.get("openAccessPdf") or {}
    return {
        "title": item.get("title"),
        "abstract": item.get("abstract") or "",
        "authors": [author.get("name") or "" for author in item.get("authors") or []],
        "year": item.get("year"),
        "venue": item.get("venue"),
        "url": item.get("url"),
        "doi": external.get("DOI"),
        "arxiv": external.get("ArXiv"),
        "pdf": open_pdf.get("url"),
        "semantic_scholar": item.get("paperId"),
        "provider": "semantic_scholar",
    }


def _publication_from_semantic_scholar(
    reference: dict[str, Any], cache: dict[str, Any]
) -> tuple[dict[str, Any] | None, str | None]:
    fields = "title,abstract,authors,year,venue,url,externalIds,openAccessPdf"
    paper_id = _semantic_scholar_id(reference)
    if paper_id:
        url = f"https://api.semanticscholar.org/graph/v1/paper/{quote(paper_id, safe='')}"
        data, error = _request_json("semantic_scholar", url, cache, params={"fields": fields})
        if error or not isinstance(data, dict):
            return None, error
        candidate = _semantic_candidate(data)
        return (candidate if identified_publication_matches(reference, candidate) else None), None
    data, error = _request_json(
        "semantic_scholar",
        "https://api.semanticscholar.org/graph/v1/paper/search",
        cache,
        params={"query": reference.get("title", ""), "limit": 5, "fields": fields},
    )
    if error or not isinstance(data, dict):
        return None, error
    for item in data.get("data") or []:
        candidate = _semantic_candidate(item)
        if publication_matches(reference, candidate):
            return candidate, None
    return None, None


def _publication_from_crossref_search(
    reference: dict[str, Any], cache: dict[str, Any]
) -> tuple[dict[str, Any] | None, str | None]:
    data, error = _request_json(
        "crossref",
        "https://api.crossref.org/works",
        cache,
        params={
            "query.bibliographic": reference.get("title", ""),
            "rows": 5,
            "select": "DOI,title,author,published,abstract,URL,container-title",
        },
    )
    if error or not isinstance(data, dict):
        return None, error
    for item in (data.get("message") or {}).get("items") or []:
        candidate = _crossref_publication(item)
        if publication_matches(reference, candidate):
            return candidate, None
    return None, None


def _abstract_from_pdf_bytes(content: bytes) -> str:
    try:
        import fitz
    except ImportError:
        return ""
    try:
        doc = fitz.open(stream=content, filetype="pdf")
        text = "\n".join(doc[index].get_text() for index in range(min(4, len(doc))))
    except Exception:
        return ""
    match = re.search(r"\\bAbstract\\b[\\s:—-]*(.+?)(?=\\n\\s*(?:1[.\\s]+)?Introduction\\b)", text, re.S | re.I)
    if not match:
        match = re.search(r"\\bAbstract\\b[\\s:—-]*(.{200,5000})", text, re.S | re.I)
    return " ".join(match.group(1).split()) if match else ""


def _publication_from_source(reference: dict[str, Any], cache: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """优先核验原出处；指标提供的正式录用页可补充失效的 S2 链接。"""
    venue = str(reference.get("venue") or "")
    urls = [reference.get("url") or (venue if venue.startswith(("https://", "http://")) else None),
            *reference.get("source_urls", [])]
    errors = []
    for url in dict.fromkeys(url for url in urls if url):
        candidate, error = _publication_from_source_url({**reference, "url": url}, cache)
        if candidate:
            return candidate, None
        if error:
            errors.append(error)
    return None, errors[-1] if errors else None


def _publication_from_source_url(reference: dict[str, Any], cache: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    url = str(reference.get("url") or "")
    if not url and str(reference.get("venue") or "").startswith(("http://", "https://")):
        url = str(reference["venue"]).strip()
    host = urlparse(url).hostname or ""
    if not url or "semanticscholar.org" in host or "doi.org" in host:
        return None, None
    try:
        response = _HTTP.get(url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT, allow_redirects=True)
    except requests.RequestsError as exc:
        return None, f"source:{type(exc).__name__}"
    if not response.ok:
        return None, f"source:http-{response.status_code}"
    content_type = response.headers.get("content-type", "").lower()
    if "pdf" in content_type or url.lower().endswith(".pdf"):
        abstract = _abstract_from_pdf_bytes(response.content[:25 * 1024 * 1024])
        candidate = {"title": reference.get("title"), "abstract": abstract, "authors": [], "year": reference.get("year"), "provider": "source_pdf"}
        return (candidate if abstract and publication_matches(reference, candidate) else None), None
    soup = BeautifulSoup(response.text, "html.parser")

    def meta(*names: str) -> str:
        for tag in soup.find_all("meta"):
            if tag.get("name") in names or tag.get("property") in names:
                content = str(tag.get("content") or "").strip()
                if content:
                    return content
        return ""

    citation_title = meta("citation_title", "dc.title")
    page_title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    candidate_title = citation_title or page_title or reference.get("title")
    if candidate_title and not publication_matches(reference, {"title": candidate_title, "authors": [], "year": reference.get("year")}):
        return None, None
    abstract = meta("citation_abstract", "dcterms.abstract")
    if not abstract:
        node = soup.select_one("#abstract, .abstract, section.abstract")
        abstract = node.get_text(" ", strip=True) if node else ""
    if not abstract:
        abstract = meta("description", "og:description", "twitter:description")
    if not abstract:
        return None, None
    abstract = re.sub(r"^Abstract\s*[:.]?\s*", "", abstract, flags=re.I).strip()
    return {
        "title": candidate_title,
        "abstract": abstract,
        "authors": [],
        "year": reference.get("year"),
        "provider": "source_html",
    }, None


def fetch_publication(reference: dict[str, Any], cache: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
    providers: tuple[Callable[[dict[str, Any], dict[str, Any]], tuple[dict[str, Any] | None, str | None]], ...] = (
        _publication_from_arxiv,
        _publication_from_doi,
        _publication_from_source,
        _publication_from_semantic_scholar,
        _publication_from_openalex,
        _publication_from_crossref_search,
    )
    errors: list[str] = []
    for provider in providers:
        candidate, error = provider(reference, cache)
        if error:
            errors.append(error)
        if candidate and candidate.get("abstract"):
            return candidate, errors
    return None, errors


def _translate_batch(items: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    if not items:
        return {}
    from backend.core.ai.system_resources import resolve_system_ai_resource
    from backend.db import engine

    with Session(engine) as session:
        config = resolve_system_ai_resource(session=session, provider_id="custom-openai")
    if not config.get("base_url") or not config.get("api_key"):
        raise RuntimeError("系统 AI 资源未配置")
    prompt = (
        "将下列论文的题名和摘要忠实翻译为简体中文。不得概述、删节或补充原文没有的信息；"
        "保留模型名、机构名、数学符号和文献标识。没有摘要时 abstract_zh 返回空字符串。"
        "只返回 JSON 数组，每项仅含 id、title_zh、abstract_zh。\n"
        + json.dumps(items, ensure_ascii=False)
    )
    response = _HTTP.post(
        str(config["base_url"]).rstrip("/") + "/chat/completions",
        headers={"Authorization": "Bearer " + str(config["api_key"]), "User-Agent": USER_AGENT},
        json={"model": "gpt-6-luna", "messages": [{"role": "user", "content": prompt}]},
        timeout=(20, 240),
    )
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    content = re.sub(r"^```(?:json)?\\s*|\\s*```$", "", str(content).strip(), flags=re.I)
    result = json.loads(content)
    if not isinstance(result, list):
        raise ValueError("翻译结果不是数组")
    by_id = {str(item.get("id")): item for item in result if isinstance(item, dict)}
    if set(by_id) != {str(item["id"]) for item in items}:
        raise ValueError("翻译结果标识不一致")
    return {
        key: {
            "title_zh": str(item.get("title_zh") or "").strip(),
            "abstract_zh": str(item.get("abstract_zh") or "").strip(),
        }
        for key, item in by_id.items()
    }


def _ref_files(root: Path) -> list[Path]:
    return sorted(root.glob("projects/**/sources/paper_html/refs.json"), key=lambda path: str(path))


def _missing_translation(refs: dict[str, Any]) -> list[tuple[str, dict[str, Any], str]]:
    result = []
    for ref_id, reference in refs.items():
        if not isinstance(reference, dict):
            continue
        if reference.get("abstract") and (not reference.get("abstract_zh") or not reference.get("title_zh")):
            key = hashlib.sha256(f"{ref_id}|{_normal_text(reference.get('title'))}".encode("utf-8")).hexdigest()[:16]
            result.append((key, reference, ref_id))
    return result


def _merge_file_updates(path: Path, fetched: dict[str, dict[str, Any]], translations: dict[str, str]) -> int:
    try:
        refs = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    changed = 0
    for ref_id, candidate in fetched.items():
        reference = refs.get(ref_id)
        if isinstance(reference, dict) and _apply_publication(reference, candidate):
            changed += 1
    for ref_id, abstract_zh in translations.items():
        reference = refs.get(ref_id)
        if isinstance(reference, dict) and abstract_zh and not reference.get("abstract_zh"):
            reference["abstract_zh"] = abstract_zh
            changed += 1
    if changed:
        _atomic_json(path, refs)
    return changed


def _enrichment_priority(group: dict[str, Any]) -> tuple[int, int]:
    """红色（CCF A）优先，同级内按可核验来源排序；已有摘要先翻译。"""
    reference = group["reference"]
    red = 0 if group.get("red") else 1
    if reference.get("abstract"):
        return red, 0
    if _arxiv_id(reference):
        return red, 1
    if reference.get("doi"):
        return red, 2
    url = str(reference.get("url") or reference.get("venue") or "")
    return red, 3 if url.startswith(("http://", "https://")) else 4


def enrich_references_once(limit: int = REFERENCE_BATCH_SIZE, *, translate: bool = True,
                           paper_key: str | None = None, retry_missing: bool = False) -> dict[str, Any]:
    """红色优先补全去重引用；可限定论文并显式重试缺失缓存，仍遵守来源 API 冷却。"""
    settings = get_settings()
    cache_root = settings.data_dir / "cache" / "paper-references"
    cache_path = cache_root / "state.json"
    cache_root.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    documents: dict[Path, dict[str, Any]] = {}
    groups: dict[str, dict[str, Any]] = {}
    scanned = 0
    paths = _ref_files(settings.data_dir)
    if paper_key is not None:
        from .papers import sources
        paths = [sources(paper_key) / "paper_html" / "refs.json"]
    for path in paths:
        try:
            refs = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(refs, dict):
            continue
        documents[path] = refs
        try:
            metrics = json.loads((path.parent.parent / "paper_metrics.json").read_text(encoding="utf-8")).get("refs") or {}
        except (OSError, ValueError):
            metrics = {}
        scanned += len(refs)
        for ref_id, reference in refs.items():
            if not isinstance(reference, dict) or reference.get("abstract_zh"):
                continue
            key = _cache_key(reference)
            group = groups.setdefault(key, {"reference": reference.copy(), "locations": []})
            group["locations"].append((path, ref_id))
            venue = (metrics.get(ref_id) or {}).get("venue") or reference.get("venue")
            group["red"] = group.get("red", False) or venue_rank(venue) == "a"
            if reference.get("abstract") and not group["reference"].get("abstract"):
                group["reference"] = reference.copy()
            if isinstance(venue, dict) and venue.get("url"):
                urls = group["reference"].setdefault("source_urls", [])
                urls.append(venue["url"])
                if venue["url"].startswith("https://openreview.net/forum?id="):
                    urls.append(venue["url"].replace("/forum?", "/pdf?"))

    changed_files: set[Path] = set()
    translated_groups: dict[str, str] = {}
    errors: list[str] = []
    matched_groups = 0
    network_checked = 0
    with FileLock(str(cache_root / "state.lock")):
        cache = _load_cache(cache_path)
        for key, group in sorted(groups.items(), key=lambda item: (_enrichment_priority(item[1]), item[0])):
            reference = group["reference"]
            cached = cache["entries"].get(key) or {}
            result = cached.get("result") if isinstance(cached.get("result"), dict) else None
            if not result and reference.get("abstract"):
                result = {"abstract": reference["abstract"], "provider": "existing"}
            retry_at = _parse_time(cached.get("retry_at"))
            if not retry_missing and not result and retry_at and retry_at > _now():
                continue
            if not retry_missing and not result and cached.get("status") == "not_found":
                last = _parse_time(cached.get("checked_at"))
                if last and (_now() - last).total_seconds() < CACHE_TTL_NOT_FOUND:
                    continue
            if not result:
                if network_checked >= limit:
                    continue
                network_checked += 1
                result, provider_errors = fetch_publication(reference, cache)
                errors.extend(provider_errors)
                cache["entries"][key] = {
                    "status": "found" if result else "not_found",
                    "checked_at": _iso(),
                    "provider": result.get("provider") if result else None,
                    "result": result,
                    "retry_at": _iso(_now() + timedelta(seconds=CACHE_TTL_RETRY)) if provider_errors and not result else None,
                }
            if not result:
                continue
            matched_groups += 1
            for path, ref_id in group["locations"]:
                current = documents[path].get(ref_id)
                if isinstance(current, dict) and _apply_publication(current, result):
                    changed_files.add(path)
            translated_zh = str(cached.get("abstract_zh") or "")
            if translated_zh:
                translated_groups[key] = translated_zh

        for key, abstract_zh in translated_groups.items():
            for path, ref_id in groups[key]["locations"]:
                current = documents[path].get(ref_id)
                if isinstance(current, dict) and current.get("abstract") and not current.get("abstract_zh"):
                    current["abstract_zh"] = abstract_zh
                    changed_files.add(path)

        if translate:
            pending = []
            for key, group in sorted(groups.items(), key=lambda item: (_enrichment_priority(item[1]), item[0])):
                if key in translated_groups:
                    continue
                reference = documents[group["locations"][0][0]].get(group["locations"][0][1])
                if isinstance(reference, dict) and reference.get("abstract") and not reference.get("abstract_zh"):
                    pending.append((key, reference["title"], reference["abstract"][:9000]))
            for offset in range(0, len(pending), 8):
                batch = pending[offset:offset + 8]
                items = [{"id": key, "title": title, "abstract": abstract} for key, title, abstract in batch]
                try:
                    translated = _translate_batch(items)
                except Exception as exc:  # AI 临时不可用时保留英文原文，下一轮继续翻译
                    errors.append(f"translation:{type(exc).__name__}:{exc}")
                    continue
                for key, result in translated.items():
                    abstract_zh = str(result.get("abstract_zh") or "").strip()
                    if not abstract_zh:
                        continue
                    translated_groups[key] = abstract_zh
                    cache.setdefault("entries", {}).setdefault(key, {})["abstract_zh"] = abstract_zh
                    cache["entries"][key]["translated_at"] = _iso()
                    for path, ref_id in groups[key]["locations"]:
                        current = documents[path].get(ref_id)
                        if isinstance(current, dict) and current.get("abstract") and not current.get("abstract_zh"):
                            current["abstract_zh"] = abstract_zh
                            changed_files.add(path)

        for path in changed_files:
            _atomic_json(path, documents[path])
        remaining = sum(
            1
            for group in groups.values()
            for path, ref_id in group["locations"]
            if isinstance(documents[path].get(ref_id), dict) and not documents[path][ref_id].get("abstract_zh")
        )
        cache["last_run"] = {
            "at": _iso(),
            "scanned": scanned,
            "unique_missing": len(groups),
            "network_checked": network_checked,
            "matched": matched_groups,
            "translated": len(translated_groups),
            "remaining": remaining,
            "errors": errors[-20:],
        }
        _save_cache(cache_path, cache)
    return {
        "scanned": scanned,
        "unique_missing": len(groups),
        "network_checked": network_checked,
        "matched": matched_groups,
        "translated": len(translated_groups),
        "remaining": remaining,
        "errors": errors,
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }


def _apply_only_missing(reference: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in candidate.items()
        if value and not reference.get(key) and key in {"abstract", "url", "doi", "arxiv", "pdf"}
    }


def cache_status() -> dict[str, Any] | None:
    path = get_settings().data_dir / "cache" / "paper-references" / "state.json"
    try:
        return _load_cache(path).get("last_run")
    except OSError:
        return None
