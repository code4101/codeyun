"""公开岗位情报的独立 SQLite 存储（本模块是 ``data_dir/job_intel/job_intel.sqlite3`` 的唯一提供方）。

数据模型：
- ``jobs``：按规范 URL 去重。列表摘要与详情分别保存在 ``list_snapshot``/``detail_snapshot``，
  对外字段取“详情优先、列表补位”，因此列表的空字段或不同写法不会抹掉/反复改写详情。
  ``content_hash`` 只覆盖 ``BUSINESS_FIELDS``，不含抓取时间、证据和跟踪参数。
  抓取失败、缺失或 404 都不会关闭岗位；``detail_status`` 只记录最近一次详情抓取结果。
- ``job_flags``：收藏/忽略/备注，由用户维护，采集从不写入。
- ``job_changes``：业务字段变化历史，同一 run 内对同一岗位合并为一条。
- ``companies``：仅按规范名称归并（共用 ATS/招聘站主机的不同名称各自独立），只保存页面给出的名称和 URL。
- 所有入库链接（``url``/``company_url``）都经 ``parsing.safe_http_url``：仅 http(s)、无凭据。
- ``runs`` / ``source_health``：每次采集与每个来源的健康状态。
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from . import paths
from .parsing import normalize_liepin_job_url, safe_http_url
from .profile import JobProfile
from .scoring import detect_work_types, parse_salary, score_job

BUSINESS_FIELDS = (
    "title", "company", "company_url", "location", "salary_text", "description",
    "requirements", "employment_type", "published_at",
)
RUN_FINAL_STATUSES = ("success", "partial", "failed", "blocked", "cancelled", "interrupted")
SORTS = {
    "score": "j.score DESC, j.last_seen DESC",
    "last_seen": "j.last_seen DESC",
    "first_seen": "j.first_seen DESC",
    "last_changed": "j.last_changed DESC",
    "published_at": "j.published_at IS NULL, j.published_at DESC, j.last_seen DESC",
}
_TRACKING_PARAMS = re.compile(
    r"^(utm_\w+|d_\w+|spm|pgref|skid|fkid|ckid|sfrom|curpage|pagesize|index|traceid)$", re.I
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
    url TEXT, url_host TEXT, first_seen REAL NOT NULL, last_seen REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY, url TEXT NOT NULL UNIQUE, source_id TEXT NOT NULL,
    company_id INTEGER REFERENCES companies(id),
    title TEXT, company TEXT, company_url TEXT, location TEXT, salary_text TEXT,
    description TEXT, requirements TEXT, employment_type TEXT, published_at TEXT,
    salary_min INTEGER, salary_max INTEGER, salary_currency TEXT, salary_period TEXT, salary_months INTEGER,
    work_types TEXT NOT NULL DEFAULT '',
    list_snapshot TEXT NOT NULL DEFAULT '{}', detail_snapshot TEXT NOT NULL DEFAULT '{}',
    list_evidence TEXT, detail_evidence TEXT,
    content_hash TEXT NOT NULL, score INTEGER, score_detail TEXT,
    first_seen REAL NOT NULL, last_seen REAL NOT NULL, last_changed REAL NOT NULL,
    first_run_id INTEGER, last_run_id INTEGER, detail_status TEXT, detail_checked_at REAL
);
CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs(company_id);
CREATE TABLE IF NOT EXISTS job_flags (
    job_id INTEGER PRIMARY KEY REFERENCES jobs(id), starred INTEGER NOT NULL DEFAULT 0,
    ignored INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '', updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS job_changes (
    id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id), run_id INTEGER,
    changed_at REAL NOT NULL, fields TEXT NOT NULL, old_hash TEXT, new_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_changes_job ON job_changes(job_id, run_id);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, trigger TEXT NOT NULL, status TEXT NOT NULL,
    started_at REAL NOT NULL, finished_at REAL, keywords TEXT NOT NULL DEFAULT '[]',
    counts TEXT NOT NULL DEFAULT '{}', sources TEXT NOT NULL DEFAULT '[]', error TEXT
);
CREATE TABLE IF NOT EXISTS source_health (
    source_id TEXT PRIMARY KEY, type TEXT NOT NULL, name TEXT NOT NULL, last_status TEXT NOT NULL,
    last_run_id INTEGER, last_checked_at REAL NOT NULL, last_success_at REAL,
    consecutive_failures INTEGER NOT NULL DEFAULT 0, last_error TEXT, last_counts TEXT NOT NULL DEFAULT '{}'
);
"""


@contextmanager
def connect(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Open the module database (schema ensured), commit on success, always close."""
    path = Path(db_path) if db_path else paths.database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def canonical_job_url(url: str) -> str:
    """Canonical job URL used as the dedupe key.

    Liepin details collapse to ``https://www.liepin.com/job/<id>.shtml``; other URLs drop
    the fragment and tracking query parameters (``utm_*``、``spm``、``pgRef``…), keeping
    business parameters in their original order.
    """
    liepin = normalize_liepin_job_url(url, url)
    if liepin:
        return liepin
    parts = urlsplit(str(url).strip())
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING_PARAMS.match(k)]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", urlencode(query), ""))


def company_key(name: str) -> str:
    """Normalised company name: NFKC, casefold, whitespace removed."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", name or "")).casefold()


def _norm(value: Any) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text or None


def content_hash(fields: dict[str, Any]) -> str:
    """SHA-256 (16 hex) of whitespace-normalised ``BUSINESS_FIELDS``."""
    basis = {key: _norm(fields.get(key)) for key in BUSINESS_FIELDS}
    return hashlib.sha256(json.dumps(basis, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def _loads(text: str | None, default: Any) -> Any:
    try:
        return json.loads(text) if text else default
    except ValueError:
        return default


def _resolve_company(conn: sqlite3.Connection, name: str | None, url: str | None, now: float) -> int | None:
    """Find or create a company by normalised name only.

    Different names stay separate even when they share a host (ATS / job boards host many
    employers); merging aliases needs explicit evidence and is left to a later, reviewed step.
    """
    if not name:
        return None
    key = company_key(name)
    host = (urlsplit(url).hostname or "").lower() if url else ""
    row = conn.execute("SELECT id, url FROM companies WHERE name_key=?", (key,)).fetchone()
    if row is None:
        cur = conn.execute(
            "INSERT INTO companies(name, name_key, url, url_host, first_seen, last_seen) VALUES (?,?,?,?,?,?)",
            (name, key, url, host or None, now, now),
        )
        return int(cur.lastrowid)
    conn.execute(
        "UPDATE companies SET last_seen=?, url=COALESCE(url, ?), url_host=COALESCE(url_host, ?) WHERE id=?",
        (now, url, host or None, row["id"]),
    )
    return int(row["id"])


def _merge_snapshot(current: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    merged = dict(current)
    for key in BUSINESS_FIELDS:
        value = job.get(key)
        if value is not None and str(value).strip():
            merged[key] = value
    return merged


def upsert_job(
    conn: sqlite3.Connection, job: dict[str, Any], *, kind: str, source_id: str,
    run_id: int | None, profile: JobProfile | None = None, now: float | None = None,
) -> str:
    """Insert or merge one parsed job (``parsing`` dict) and return ``new``/``changed``/``unchanged``.

    ``kind`` is ``"list"`` (search summary) or ``"detail"`` (detail page / JSON-LD). Only
    non-empty incoming fields are merged into that kind's snapshot; effective fields are
    detail-first. A change row is written only for jobs first seen in an earlier run, and
    multiple changes within one run are merged into a single row. Flags are never touched.
    """
    if kind not in {"list", "detail"}:
        raise ValueError("kind must be 'list' or 'detail'")
    now = time.time() if now is None else now
    if safe_http_url(job.get("url")) is None:
        raise ValueError(f"岗位 URL 不是安全的 http(s) 链接: {job.get('url')!r}")
    url = canonical_job_url(str(job["url"]))
    job = {**job, "company_url": safe_http_url(job.get("company_url"))}
    row = conn.execute("SELECT * FROM jobs WHERE url=?", (url,)).fetchone()
    list_snap = _loads(row["list_snapshot"], {}) if row else {}
    detail_snap = _loads(row["detail_snapshot"], {}) if row else {}
    if kind == "list":
        list_snap = _merge_snapshot(list_snap, job)
    else:
        detail_snap = _merge_snapshot(detail_snap, job)
    effective = {key: detail_snap.get(key) or list_snap.get(key) for key in BUSINESS_FIELDS}
    new_hash = content_hash(effective)
    host = urlsplit(url).hostname or ""
    salary = parse_salary(effective["salary_text"], default_currency="CNY" if host.endswith("liepin.com") else None)
    columns: dict[str, Any] = {
        **effective,
        "company_id": _resolve_company(conn, effective["company"], effective["company_url"], now),
        "salary_min": salary["min"], "salary_max": salary["max"], "salary_currency": salary["currency"],
        "salary_period": salary["period"], "salary_months": salary["months"],
        "work_types": "".join(f",{name}" for name in detect_work_types(effective)) + ",",
        "list_snapshot": json.dumps(list_snap, ensure_ascii=False),
        "detail_snapshot": json.dumps(detail_snap, ensure_ascii=False),
        "content_hash": new_hash, "last_seen": now, "last_run_id": run_id,
    }
    if profile is not None:
        detail = score_job(effective, profile)
        columns.update(score=detail["score"], score_detail=json.dumps(detail, ensure_ascii=False))
    evidence = job.get("evidence")
    if evidence is not None:
        key = "list_evidence" if kind == "list" else "detail_evidence"
        columns[key] = evidence if isinstance(evidence, str) else json.dumps(evidence, ensure_ascii=False)
    if kind == "detail":
        columns.update(detail_status="ok", detail_checked_at=now)
    if row is None:
        columns.update(url=url, source_id=source_id, first_seen=now, last_changed=now, first_run_id=run_id)
        names = ", ".join(columns)
        conn.execute(f"INSERT INTO jobs({names}) VALUES ({', '.join('?' * len(columns))})", list(columns.values()))
        return "new"
    changed = {
        key: [row[key], effective[key]] for key in BUSINESS_FIELDS if _norm(row[key]) != _norm(effective[key])
    }
    record_change = bool(changed) and not (run_id is not None and row["first_run_id"] == run_id)
    if changed:
        columns["last_changed"] = now
    assignments = ", ".join(f"{key}=?" for key in columns)
    conn.execute(f"UPDATE jobs SET {assignments} WHERE id=?", [*columns.values(), row["id"]])
    if record_change:
        _record_change(conn, row["id"], run_id, changed, row["content_hash"], new_hash, now)
    return "changed" if changed else "unchanged"


def _record_change(
    conn: sqlite3.Connection, job_id: int, run_id: int | None, changed: dict[str, list[Any]],
    old_hash: str, new_hash: str, now: float,
) -> None:
    existing = None
    if run_id is not None:
        existing = conn.execute(
            "SELECT id, fields, old_hash FROM job_changes WHERE job_id=? AND run_id=?", (job_id, run_id)
        ).fetchone()
    if existing is None:
        conn.execute(
            "INSERT INTO job_changes(job_id, run_id, changed_at, fields, old_hash, new_hash) VALUES (?,?,?,?,?,?)",
            (job_id, run_id, now, json.dumps(changed, ensure_ascii=False), old_hash, new_hash),
        )
        return
    fields = _loads(existing["fields"], {})
    for key, (old, new) in changed.items():
        fields[key] = [fields[key][0] if key in fields else old, new]
    fields = {key: pair for key, pair in fields.items() if _norm(pair[0]) != _norm(pair[1])}
    if fields:
        conn.execute(
            "UPDATE job_changes SET fields=?, new_hash=?, changed_at=? WHERE id=?",
            (json.dumps(fields, ensure_ascii=False), new_hash, now, existing["id"]),
        )
    else:
        conn.execute("DELETE FROM job_changes WHERE id=?", (existing["id"],))


def mark_detail_status(conn: sqlite3.Connection, url: str, status: str, now: float | None = None) -> None:
    """Record a failed/odd detail fetch (``not_found``/``blocked``/``no_jsonld``/``error``…).

    Business fields, ``last_seen`` and flags stay untouched; a job is never closed here.
    """
    conn.execute(
        "UPDATE jobs SET detail_status=?, detail_checked_at=? WHERE url=?",
        (status, time.time() if now is None else now, canonical_job_url(url)),
    )


def detail_queue(
    conn: sqlite3.Connection, urls: list[str], *, recheck_days: int, limit: int, now: float | None = None,
) -> list[str]:
    """Pick up to ``limit`` due detail URLs (see ``needs_detail``) fairly.

    Never-checked jobs come first (in the given order), then due jobs by oldest
    ``detail_checked_at``, so a fixed search order cannot starve jobs further down the list.
    """
    if limit <= 0:
        return []
    now = time.time() if now is None else now
    fresh: list[str] = []
    due: list[tuple[float, int, str]] = []
    for index, url in enumerate(dict.fromkeys(canonical_job_url(item) for item in urls)):
        if not needs_detail(conn, url, recheck_days=recheck_days, now=now):
            continue
        row = conn.execute("SELECT detail_checked_at FROM jobs WHERE url=?", (url,)).fetchone()
        if row is None or row["detail_checked_at"] is None:
            fresh.append(url)
        else:
            due.append((float(row["detail_checked_at"]), index, url))
    return (fresh + [url for _, _, url in sorted(due)])[:limit]


def needs_detail(conn: sqlite3.Connection, url: str, *, recheck_days: int, now: float | None = None) -> bool:
    """Whether a detail fetch is due for this job.

    Unknown jobs and transient failures (``error``/``blocked``/``empty``/``no_jsonld``) are due
    now; ``ok`` and ``not_found`` are re-checked only after ``recheck_days``.
    """
    row = conn.execute(
        "SELECT detail_status, detail_checked_at FROM jobs WHERE url=?", (canonical_job_url(url),)
    ).fetchone()
    if row is None or row["detail_checked_at"] is None or row["detail_status"] not in {"ok", "not_found"}:
        return True
    return (time.time() if now is None else now) - float(row["detail_checked_at"]) >= recheck_days * 86400


# ---------------------------------------------------------------- runs & source health


def recover_interrupted_runs(conn: sqlite3.Connection, now: float | None = None) -> int:
    """Mark ``running`` runs as ``interrupted``; call only while holding the crawl lock."""
    cur = conn.execute(
        "UPDATE runs SET status='interrupted', finished_at=?, error=COALESCE(error, '进程中断') WHERE status='running'",
        (time.time() if now is None else now,),
    )
    return cur.rowcount


def create_run(conn: sqlite3.Connection, trigger: str, keywords: list[str], now: float | None = None) -> int:
    """Create a ``running`` run row before any network work and return its id."""
    cur = conn.execute(
        "INSERT INTO runs(trigger, status, started_at, keywords) VALUES (?, 'running', ?, ?)",
        (trigger, time.time() if now is None else now, json.dumps(keywords, ensure_ascii=False)),
    )
    conn.commit()
    return int(cur.lastrowid)


def finish_run(
    conn: sqlite3.Connection, run_id: int, *, status: str, counts: dict[str, Any],
    sources: list[dict[str, Any]], error: str | None = None, now: float | None = None,
) -> None:
    """Finalize a run with one of ``RUN_FINAL_STATUSES``."""
    if status not in RUN_FINAL_STATUSES:
        raise ValueError(f"invalid run status: {status}")
    conn.execute(
        "UPDATE runs SET status=?, finished_at=?, counts=?, sources=?, error=? WHERE id=?",
        (status, time.time() if now is None else now, json.dumps(counts, ensure_ascii=False),
         json.dumps(sources, ensure_ascii=False), error, run_id),
    )


def record_source_health(
    conn: sqlite3.Connection, run_id: int, source: dict[str, Any], now: float | None = None,
) -> None:
    """Upsert ``source_health`` from a per-source result (``id/type/name/status/counts/error``).

    ``ok`` resets the failure streak and sets ``last_success_at``; ``partial`` keeps the
    streak at zero; any other status (failed/blocked/empty/unsupported/skipped) increments it.
    """
    now = time.time() if now is None else now
    ok = source["status"] in {"ok", "partial"}
    row = conn.execute("SELECT consecutive_failures, last_success_at FROM source_health WHERE source_id=?",
                       (source["id"],)).fetchone()
    failures = 0 if ok else (int(row["consecutive_failures"]) if row else 0) + 1
    last_success = now if ok else (row["last_success_at"] if row else None)
    conn.execute(
        "INSERT OR REPLACE INTO source_health(source_id, type, name, last_status, last_run_id, last_checked_at,"
        " last_success_at, consecutive_failures, last_error, last_counts) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (source["id"], source["type"], source["name"], source["status"], run_id, now, last_success, failures,
         source.get("error"), json.dumps(source.get("counts") or {}, ensure_ascii=False)),
    )


def _run_dict(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    for key, default in (("keywords", []), ("counts", {}), ("sources", [])):
        item[key] = _loads(item[key], default)
    return item


def list_runs(*, limit: int = 20, offset: int = 0, db_path: Path | None = None) -> dict[str, Any]:
    """Runs newest first: ``{"items": [run...], "total"}``; each run has id, trigger, status,
    started_at, finished_at, keywords, counts, sources (per-source results) and error."""
    with connect(db_path) as conn:
        total = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ? OFFSET ?",
                            (max(1, min(limit, 200)), max(0, offset))).fetchall()
    return {"items": [_run_dict(row) for row in rows], "total": total}


def get_run(run_id: int, *, db_path: Path | None = None) -> dict[str, Any] | None:
    """One run by id (same shape as ``list_runs`` items) or ``None``."""
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    return _run_dict(row) if row else None


def list_source_health(*, db_path: Path | None = None) -> list[dict[str, Any]]:
    """Health per source id: last_status, last_run_id, last_checked_at, last_success_at,
    consecutive_failures, last_error, last_counts."""
    with connect(db_path) as conn:
        rows = conn.execute("SELECT * FROM source_health ORDER BY source_id").fetchall()
    return [{**dict(row), "last_counts": _loads(row["last_counts"], {})} for row in rows]


# ---------------------------------------------------------------- queries & user flags

_JOB_SELECT = (
    "SELECT j.*, COALESCE(f.starred, 0) AS starred, COALESCE(f.ignored, 0) AS ignored, "
    "COALESCE(f.note, '') AS note FROM jobs j LEFT JOIN job_flags f ON f.job_id = j.id"
)


def _job_dict(row: sqlite3.Row, *, full: bool = False) -> dict[str, Any]:
    item = dict(row)
    item["starred"], item["ignored"] = bool(item["starred"]), bool(item["ignored"])
    item["work_types"] = [part for part in item["work_types"].split(",") if part]
    item["score_detail"] = _loads(item["score_detail"], None)
    for key in ("list_snapshot", "detail_snapshot"):
        value = item.pop(key)
        if full:
            item[key] = _loads(value, {})
    if full:
        item["detail_evidence"] = _loads(item["detail_evidence"], item["detail_evidence"])
    else:
        item.pop("list_evidence", None)
        item.pop("detail_evidence", None)
        item["description"] = (item["description"] or "")[:300] or None
    return item


def list_jobs(
    *, q: str = "", company_id: int | None = None, starred: bool | None = None,
    ignored: bool | None = False, location: str = "", work_type: str = "",
    sort: str = "score", limit: int = 50, offset: int = 0, db_path: Path | None = None,
) -> dict[str, Any]:
    """Filtered, paginated job list: ``{"items", "total", "limit", "offset"}``.

    - ``q``: substring over title / company / description / requirements.
    - ``company_id``; ``location`` substring; ``work_type`` one of full_time/part_time/remote/intern
      (only jobs with textual evidence of that type).
    - ``starred``/``ignored``: ``None`` = no filter; ``ignored`` defaults to ``False`` (hide ignored).
    - ``sort``: one of ``SORTS`` (score, last_seen, first_seen, last_changed, published_at).
    Items omit evidence/snapshots and truncate ``description`` to 300 chars; use ``get_job``.
    """
    if sort not in SORTS:
        raise ValueError(f"sort must be one of {sorted(SORTS)}")
    where: list[str] = []
    args: list[Any] = []
    if q.strip():
        where.append("(j.title LIKE ? OR j.company LIKE ? OR j.description LIKE ? OR j.requirements LIKE ?)")
        args += [f"%{q.strip()}%"] * 4
    if company_id is not None:
        where.append("j.company_id = ?")
        args.append(company_id)
    if location.strip():
        where.append("j.location LIKE ?")
        args.append(f"%{location.strip()}%")
    if work_type:
        where.append("j.work_types LIKE ?")
        args.append(f"%,{work_type},%")
    for column, value in (("starred", starred), ("ignored", ignored)):
        if value is not None:
            where.append(f"COALESCE(f.{column}, 0) = ?")
            args.append(int(bool(value)))
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    limit, offset = max(1, min(int(limit), 200)), max(0, int(offset))
    with connect(db_path) as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM jobs j LEFT JOIN job_flags f ON f.job_id=j.id{clause}", args
        ).fetchone()[0]
        rows = conn.execute(
            f"{_JOB_SELECT}{clause} ORDER BY {SORTS[sort]}, j.id DESC LIMIT ? OFFSET ?", [*args, limit, offset]
        ).fetchall()
    return {"items": [_job_dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}


def get_job(job_id: int, *, db_path: Path | None = None) -> dict[str, Any] | None:
    """Full job: all fields, flags, score_detail, list/detail snapshots, evidence and
    ``changes`` (newest first: ``{run_id, changed_at, fields: {name: [old, new]}}``)."""
    with connect(db_path) as conn:
        row = conn.execute(f"{_JOB_SELECT} WHERE j.id=?", (job_id,)).fetchone()
        if row is None:
            return None
        changes = conn.execute(
            "SELECT run_id, changed_at, fields, old_hash, new_hash FROM job_changes WHERE job_id=? ORDER BY id DESC",
            (job_id,),
        ).fetchall()
    job = _job_dict(row, full=True)
    job["changes"] = [{**dict(change), "fields": _loads(change["fields"], {})} for change in changes]
    return job


def update_job_flags(
    job_id: int, *, starred: bool | None = None, ignored: bool | None = None,
    note: str | None = None, db_path: Path | None = None,
) -> dict[str, Any]:
    """Set user flags (only given ones change); returns ``{job_id, starred, ignored, note}``.

    Raises ``KeyError`` for an unknown job. Crawls never modify these flags.
    """
    with connect(db_path) as conn:
        if conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone() is None:
            raise KeyError(job_id)
        row = conn.execute("SELECT starred, ignored, note FROM job_flags WHERE job_id=?", (job_id,)).fetchone()
        current = dict(row) if row else {"starred": 0, "ignored": 0, "note": ""}
        merged = {
            "starred": int(current["starred"] if starred is None else bool(starred)),
            "ignored": int(current["ignored"] if ignored is None else bool(ignored)),
            "note": current["note"] if note is None else str(note)[:500],
        }
        conn.execute(
            "INSERT OR REPLACE INTO job_flags(job_id, starred, ignored, note, updated_at) VALUES (?,?,?,?,?)",
            (job_id, merged["starred"], merged["ignored"], merged["note"], time.time()),
        )
    return {"job_id": job_id, "starred": bool(merged["starred"]), "ignored": bool(merged["ignored"]),
            "note": merged["note"]}


def list_companies(*, q: str = "", limit: int = 100, offset: int = 0, db_path: Path | None = None) -> dict[str, Any]:
    """Companies with ``job_count`` and ``max_score``, most jobs first: ``{"items", "total"}``."""
    clause, args = (" WHERE c.name LIKE ?", [f"%{q.strip()}%"]) if q.strip() else ("", [])
    with connect(db_path) as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM companies c{clause}", args).fetchone()[0]
        rows = conn.execute(
            "SELECT c.id, c.name, c.url, c.first_seen, c.last_seen, COUNT(j.id) AS job_count,"
            f" MAX(j.score) AS max_score FROM companies c LEFT JOIN jobs j ON j.company_id=c.id{clause}"
            " GROUP BY c.id ORDER BY job_count DESC, c.last_seen DESC LIMIT ? OFFSET ?",
            [*args, max(1, min(limit, 500)), max(0, offset)],
        ).fetchall()
    return {"items": [dict(row) for row in rows], "total": total}


def summary(*, db_path: Path | None = None) -> dict[str, Any]:
    """Dashboard counts: jobs, companies, starred, ignored, new_24h, changed_24h,
    ``last_run`` (latest run or ``None``) and ``sources`` (health list)."""
    since = time.time() - 86400
    queries = {
        "jobs": ("SELECT COUNT(*) FROM jobs", ()),
        "companies": ("SELECT COUNT(*) FROM companies", ()),
        "starred": ("SELECT COUNT(*) FROM job_flags WHERE starred=1", ()),
        "ignored": ("SELECT COUNT(*) FROM job_flags WHERE ignored=1", ()),
        "new_24h": ("SELECT COUNT(*) FROM jobs WHERE first_seen>=?", (since,)),
        "changed_24h": ("SELECT COUNT(DISTINCT job_id) FROM job_changes WHERE changed_at>=?", (since,)),
    }
    with connect(db_path) as conn:
        result: dict[str, Any] = {key: conn.execute(sql, args).fetchone()[0] for key, (sql, args) in queries.items()}
        last = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    result["last_run"] = _run_dict(last) if last else None
    result["sources"] = list_source_health(db_path=db_path)
    return result


def rescore_jobs(profile: JobProfile, *, db_path: Path | None = None) -> int:
    """Recompute score/score_detail for every job after a profile change; returns count."""
    with connect(db_path) as conn:
        rows = conn.execute(f"SELECT id, {', '.join(BUSINESS_FIELDS)} FROM jobs").fetchall()
        for row in rows:
            detail = score_job(dict(row), profile)
            conn.execute(
                "UPDATE jobs SET score=?, score_detail=? WHERE id=?",
                (detail["score"], json.dumps(detail, ensure_ascii=False), row["id"]),
            )
    return len(rows)
