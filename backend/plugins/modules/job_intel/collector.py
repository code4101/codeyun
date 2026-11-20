"""公开岗位采集：共享 DP 浏览器单后台 tab 串行抓取 → 解析 → ``storage`` 增量入库。

公共入口 ``run_collection(trigger)``；跨进程由 ``paths.crawl_lock_path()`` 文件锁互斥，
已有运行时立即返回 ``status="busy"``。只访问通过 ``validate_public_url`` 的公开页面，
遇到登录墙/验证页即记为 ``blocked`` 并停止该来源，不做任何绕过。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import quote, urljoin, urlsplit

from bs4 import BeautifulSoup
from filelock import FileLock, Timeout

from . import paths, storage
from .parsing import parse_jsonld_jobs, parse_liepin_search, validate_public_url
from .profile import JobProfile, SourcesConfig, deterministic_keywords, load_profile, load_sources

_BLOCK_URL = re.compile(r"passport|/login|signin|sign-in|captcha|verify|/sso/|security|antispider|checkcode", re.I)
_BLOCK_TEXT = re.compile(r"安全验证|人机验证|滑块验证|访问验证|请完成验证|异常访问|访问频繁|geetest|nc_iconfont", re.I)
_LOGIN_TEXT = re.compile(r"登录|登陆|sign in|log in", re.I)
_NOT_FOUND_TITLE = re.compile(r"404|页面不存在|页面找不到|not found|职位不存在|已下线", re.I)
MIN_VISIBLE_TEXT = 200
POLL_INTERVAL_SECONDS = 0.5
ContentReady = Callable[[str, str, str], bool]
"""``ready(html, final_url, title)``: whether a rendered page already holds meaningful content."""


class BudgetExhausted(Exception):
    """Run duration budget (``profile.budget.max_run_minutes``) is used up."""


class RunCancelled(Exception):
    """Raised by the ``check_cancel`` callback to stop a run between navigations."""


@dataclass
class PageResult:
    """Outcome of one navigation.

    ``status``: ``ok`` (page loaded; may still contain no jobs), ``blocked`` (login wall /
    verification), ``not_found``, ``unsafe`` (URL or redirect target failed validation) or
    ``error`` (load failure/timeout). ``final_url`` is the URL after redirects.
    """

    status: str
    url: str
    final_url: str = ""
    html: str = ""
    title: str = ""
    error: str | None = None


def visible_text(html: str) -> str:
    soup = BeautifulSoup(html or "", "lxml")
    for node in soup(["script", "style", "noscript", "template"]):
        node.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" ")).strip()


def classify_page(final_url: str, title: str, html: str, parsed_count: int) -> str:
    """Classify a loaded page given how many jobs the caller parsed from it.

    Returns ``blocked`` / ``not_found`` / ``ok`` / ``empty`` / ``no_data``. Login and
    verification words appear inside normal pages (modals, scripts), so text markers only
    count when nothing was parsed; a login/verify URL is always ``blocked``.
    """
    if _BLOCK_URL.search(urlsplit(final_url).path + " " + (urlsplit(final_url).hostname or "")):
        return "blocked"
    if _NOT_FOUND_TITLE.search(title or ""):
        return "not_found"
    if parsed_count > 0:
        return "ok"
    text = visible_text(html)
    if _BLOCK_TEXT.search(html or ""):
        return "blocked"
    if len(text) < MIN_VISIBLE_TEXT:
        return "blocked" if _LOGIN_TEXT.search(text) else "empty"
    return "no_data"


class BrowserFetcher:
    """Serial fetcher owning exactly one background tab of the shared CodeYun DP browser.

    Enforces URL validation before navigation and after redirects, ``min_interval_seconds``
    between navigations, ``page_timeout_seconds`` per page and the run deadline. ``close``
    closes only this tab (never the browser or the last remaining tab).
    """

    def __init__(
        self, *, budget: Any, deadline: float, browser_factory: Callable[[], Any] | None = None,
        sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
        check_cancel: Callable[[], None] | None = None,
    ) -> None:
        self.budget, self.deadline = budget, deadline
        self._check_cancel = check_cancel
        self._factory, self._sleep, self._clock = browser_factory, sleep, clock
        self._browser: Any = None
        self._tab: Any = None
        self._last_nav: float | None = None
        self.navigations = 0

    def _ensure_tab(self) -> Any:
        if self._tab is None:
            if self._factory is None:
                from backend.core.devices.dp_browser import connect_codeyun_dp_browser

                self._factory = connect_codeyun_dp_browser
            self._browser = self._factory()
            self._tab = self._browser.new_tab(background=True)
        return self._tab

    def _wait_turn(self) -> None:
        if self._check_cancel is not None:
            self._check_cancel()
        now = self._clock()
        if now >= self.deadline:
            raise BudgetExhausted("超出运行时长预算")
        if self._last_nav is not None:
            wait = self.budget.min_interval_seconds - (now - self._last_nav)
            if wait > 0:
                if now + wait >= self.deadline:
                    raise BudgetExhausted("超出运行时长预算")
                self._sleep(wait)
        self._last_nav = self._clock()

    @staticmethod
    def _snapshot(tab: Any, url: str) -> tuple[str, str, str]:
        return (str(getattr(tab, "url", "") or url), str(getattr(tab, "html", "") or ""),
                str(getattr(tab, "title", "") or ""))

    @staticmethod
    def _settled(final_url: str, html: str, title: str, ready: ContentReady | None) -> bool:
        """Content is meaningful, or the page is a definite redirect/login/404/visible verification."""
        try:
            validate_public_url(final_url)
        except ValueError:
            return True
        if _BLOCK_URL.search(urlsplit(final_url).path + " " + (urlsplit(final_url).hostname or "")):
            return True
        if ready is None or _NOT_FOUND_TITLE.search(title) or ready(html, final_url, title):
            return True
        return bool(_BLOCK_TEXT.search(visible_text(html)))

    def fetch(self, url: str, ready: ContentReady | None = None) -> PageResult:
        """Navigate the own tab to ``url`` and return a ``PageResult`` (never raises for page errors).

        Pages render client-side after ``tab.get`` returns, so with ``ready(html, final_url, title)``
        the same page is re-read every ``POLL_INTERVAL_SECONDS`` until it is true or the page is
        settled (see ``_settled``). Navigation plus waiting stays within ``page_timeout_seconds``
        and the run deadline; there is no reload or second navigation. A tab still showing the
        previous page when time runs out is an ``error``, never a success.
        """
        try:
            url = validate_public_url(url)
        except ValueError as exc:
            return PageResult("unsafe", url, error=str(exc))
        self._wait_turn()
        self.navigations += 1
        started = self._last_nav if self._last_nav is not None else self._clock()
        limit = min(started + self.budget.page_timeout_seconds, self.deadline)
        timed_out = stale = False
        try:
            tab = self._ensure_tab()
            previous = (str(getattr(tab, "url", "") or ""), str(getattr(tab, "html", "") or ""))
            loaded = tab.get(url, retry=0, timeout=max(1.0, limit - started))
            final_url, html, title = self._snapshot(tab, url)
            while True:
                # The same URL *and* DOM as before navigating cannot be told apart from the old page.
                stale = previous[0] not in {"", url} and (final_url, html) == previous
                if not stale and self._settled(final_url, html, title, ready):
                    break
                if self._clock() + POLL_INTERVAL_SECONDS > limit:
                    timed_out = True
                    break
                if self._check_cancel is not None:
                    self._check_cancel()
                self._sleep(POLL_INTERVAL_SECONDS)
                final_url, html, title = self._snapshot(tab, url)
        except (BudgetExhausted, RunCancelled):
            raise
        except Exception as exc:  # browser/CDP failure for this page only
            return PageResult("error", url, error=f"{type(exc).__name__}: {exc}"[:300])
        if stale:
            return PageResult("error", url, final_url, error="导航未生效，标签页仍是上一页")
        try:
            validate_public_url(final_url)
        except ValueError as exc:
            return PageResult("unsafe", url, final_url, error=f"重定向目标不安全: {exc}")
        if _BLOCK_URL.search(urlsplit(final_url).path + " " + (urlsplit(final_url).hostname or "")):
            return PageResult("blocked", url, final_url, html, title, "跳转到登录/验证页")
        if loaded is False and (timed_out or not html):
            return PageResult("error", url, final_url, html, title, "页面加载失败或超时")
        return PageResult("ok", url, final_url, html, title, "等待页面内容超时" if timed_out else None)

    def close(self) -> None:
        tab, browser, self._tab = self._tab, self._browser, None
        if tab is None:
            return
        try:
            if int(getattr(browser, "tabs_count", 0) or 0) > 1:
                browser.close_tabs(tab)
        except Exception:
            # Tab cleanup must not mask the run result or the original exception.
            pass


def liepin_search_url(keyword: str, page: int) -> str:
    """Public Liepin search URL; ``page`` is 0-based (``currentPage`` omitted on page 0)."""
    url = f"https://www.liepin.com/zhaopin/?key={quote(keyword)}"
    return f"{url}&currentPage={page}" if page else url


def same_site_keyword_links(html: str, page_url: str, keywords: list[str], limit: int) -> list[str]:
    """Same-host links whose anchor text contains any keyword (case-insensitive), in page order."""
    host = (urlsplit(page_url).hostname or "").lower()
    folded = [kw.casefold() for kw in keywords if kw]
    result: list[str] = []
    for anchor in BeautifulSoup(html or "", "lxml").find_all("a", href=True):
        href = urljoin(page_url, anchor["href"]).split("#", 1)[0]
        text = anchor.get_text(" ", strip=True).casefold()
        if (urlsplit(href).hostname or "").lower() != host or href in result or href == page_url:
            continue
        if any(kw in text for kw in folded):
            result.append(href)
            if len(result) >= limit:
                break
    return result


def _has_search_jobs(html: str, final_url: str, title: str) -> bool:
    return bool(parse_liepin_search(html, final_url))


def _has_jsonld_jobs(html: str, final_url: str, title: str) -> bool:
    return bool(parse_jsonld_jobs(html, final_url))


def _stable_text() -> ContentReady:
    """True once the DOM is unchanged since the previous read and has enough visible text."""
    last: list[str] = []

    def ready(html: str, final_url: str, title: str) -> bool:
        stable = last == [html] and len(visible_text(html)) >= MIN_VISIBLE_TEXT
        last[:] = [html]
        return stable

    return ready


def _detail_ready(url: str) -> ContentReady:
    """JSON-LD jobs; a page redirected away from the job (cannot match it) only needs to finish rendering."""
    wanted, stable = storage.canonical_job_url(url), _stable_text()

    def ready(html: str, final_url: str, title: str) -> bool:
        if _has_jsonld_jobs(html, final_url, title):
            return True
        return storage.canonical_job_url(final_url) != wanted and stable(html, final_url, title)

    return ready


def _generic_page_ready(keywords: list[str]) -> ContentReady:
    """Career page: JSON-LD jobs or keyword links, else stable rendered text."""
    stable = _stable_text()

    def ready(html: str, final_url: str, title: str) -> bool:
        if _has_jsonld_jobs(html, final_url, title) or same_site_keyword_links(html, final_url, keywords, 1):
            return True
        return stable(html, final_url, title)

    return ready


_OUTCOME_RANK = {"unchanged": 0, "changed": 1, "new": 2}
_DETAIL_FAILURES = {"error", "unsafe", "empty", "no_jsonld", "blocked", "mismatch"}


def match_detail_job(url: str, final_url: str, jobs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return the JobPosting that belongs to the requested ``url``, or ``None``.

    A posting matches when its canonical URL equals the requested canonical URL. A single
    posting without its own ``url`` is accepted only when the page did not redirect to a
    different canonical URL. Other pages never stand in for the requested job.
    """
    wanted = storage.canonical_job_url(url)
    for job in jobs:
        if storage.canonical_job_url(job["url"]) == wanted:
            return dict(job, url=wanted)
    landed = storage.canonical_job_url(final_url or url)
    if len(jobs) == 1 and landed == wanted and not (jobs[0].get("evidence") or {}).get("url"):
        return dict(jobs[0], url=wanted)
    return None


class _Run:
    """Per-run state: DB connection, fetcher, detail budget and per-URL outcome (counted once)."""

    def __init__(self, conn: Any, run_id: int, profile: Any, fetcher: BrowserFetcher) -> None:
        self.conn, self.run_id, self.profile, self.fetcher = conn, run_id, profile, fetcher
        self.detail_left = profile.budget.max_detail_pages
        self.outcomes: dict[str, str] = {}

    def store(self, job: dict[str, Any], *, kind: str, source_id: str) -> None:
        outcome = storage.upsert_job(
            self.conn, job, kind=kind, source_id=source_id, run_id=self.run_id, profile=self.profile,
        )
        self.conn.commit()
        url = storage.canonical_job_url(job["url"])
        previous = self.outcomes.get(url)
        # Highest outcome wins: a job inserted this run stays "new" after its detail fills fields.
        if previous is None or _OUTCOME_RANK[outcome] > _OUTCOME_RANK[previous]:
            self.outcomes[url] = outcome

    def fetch_detail(self, url: str, source_id: str, counts: dict[str, int]) -> str:
        """Fetch one detail page and store the JobPosting matching ``url``; returns the detail status.

    Status is ``ok``, a fetch/page status, ``no_jsonld`` or ``mismatch`` (redirected to another
    job/generic page, or JSON-LD that cannot be tied to the requested URL).
    """
        self.detail_left -= 1
        counts["details_attempted"] += 1
        page = self.fetcher.fetch(url, ready=_detail_ready(url))
        jobs = parse_jsonld_jobs(page.html, page.final_url or url) if page.status == "ok" else []
        status = page.status
        if status == "ok":
            status = classify_page(page.final_url, page.title, page.html, len(jobs))
            status = {"no_data": "no_jsonld", "empty": "empty"}.get(status, status)
        job = match_detail_job(url, page.final_url, jobs) if status == "ok" else None
        if status == "ok" and job is None:
            status = "mismatch"
        if job is not None:
            self.store(job, kind="detail", source_id=source_id)
            counts["details_ok"] += 1
        else:
            storage.mark_detail_status(self.conn, url, status)
            self.conn.commit()
            counts[f"details_{status}"] = counts.get(f"details_{status}", 0) + 1
        return status


def _new_counts() -> dict[str, int]:
    return {"pages": 0, "pages_ok": 0, "jobs_found": 0, "details_attempted": 0, "details_ok": 0}


def _source_status(counts: dict[str, int], blocked: bool, errors: list[str]) -> str:
    if counts["pages_ok"] and counts["jobs_found"]:
        return "partial" if (blocked or errors) else "ok"
    if blocked:
        return "blocked"
    return "empty" if counts["pages_ok"] else "failed"


def _collect_liepin(run: _Run, source: Any, keywords: list[str], counts: dict[str, int], errors: list[str]) -> bool:
    """Keyword search pages then detail pages; returns whether the source hit a block."""
    budget = run.profile.budget
    seen: list[str] = []
    for keyword in keywords:
        for page_no in range(budget.max_pages_per_keyword):
            counts["pages"] += 1
            page = run.fetcher.fetch(liepin_search_url(keyword, page_no), ready=_has_search_jobs)
            jobs = parse_liepin_search(page.html, page.final_url) if page.status == "ok" else []
            status = classify_page(page.final_url, page.title, page.html, len(jobs)) if page.status == "ok" else page.status
            if status == "blocked":
                errors.append(f"{keyword} 第{page_no + 1}页: 登录墙/验证页 {page.final_url}")
                return True
            if status != "ok":
                errors.append(f"{keyword} 第{page_no + 1}页: {status} {page.error or ''}".strip())
                break
            counts["pages_ok"] += 1
            fresh = [job for job in jobs if job["url"] not in seen]
            if not fresh:
                break  # pagination returned nothing new
            for job in fresh:
                seen.append(job["url"])
                run.store(job, kind="list", source_id=source.id)
            counts["jobs_found"] += len(fresh)
    for url in storage.detail_queue(run.conn, seen, recheck_days=budget.detail_recheck_days, limit=run.detail_left):
        if run.fetch_detail(url, source.id, counts) == "blocked":
            errors.append(f"详情被拦截: {url}")
            return True
    return False


def _collect_jsonld(run: _Run, source: Any, keywords: list[str], counts: dict[str, int], errors: list[str]) -> bool:
    """Configured pages: direct JSON-LD jobs, else same-site keyword links as detail pages."""
    for url in source.urls:
        counts["pages"] += 1
        page = run.fetcher.fetch(url, ready=_generic_page_ready(keywords))
        jobs = parse_jsonld_jobs(page.html, page.final_url or url) if page.status == "ok" else []
        status = classify_page(page.final_url, page.title, page.html, len(jobs)) if page.status == "ok" else page.status
        if status == "blocked":
            errors.append(f"登录墙/验证页: {url}")
            return True
        if status not in {"ok", "no_data"}:
            errors.append(f"{url}: {status} {page.error or ''}".strip())
            continue
        counts["pages_ok"] += 1
        for job in jobs:
            run.store(job, kind="detail", source_id=source.id)
        counts["jobs_found"] += len(jobs)
        if jobs or run.detail_left <= 0:
            continue
        for link in same_site_keyword_links(page.html, page.final_url, keywords, run.detail_left):
            if run.detail_left <= 0:
                break
            status = run.fetch_detail(link, source.id, counts)
            if status == "ok":
                counts["jobs_found"] += 1
            elif status == "blocked":
                errors.append(f"详情被拦截: {link}")
                return True
    return False


_HANDLERS = {"liepin_search": _collect_liepin, "jsonld_pages": _collect_jsonld}


def _run_status(results: list[dict[str, Any]]) -> str:
    statuses = [item["status"] for item in results]
    if statuses and all(status == "ok" for status in statuses):
        return "success"
    if any(status in {"ok", "partial"} for status in statuses):
        return "partial"
    return "blocked" if "blocked" in statuses else "failed"


def run_collection(
    trigger: str = "manual", *, profile: JobProfile | None = None, sources: SourcesConfig | None = None,
    browser_factory: Callable[[], Any] | None = None, db_path: Any = None,
    sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
    check_cancel: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Run one collection and return ``{run_id, trigger, status, counts, sources, error}``.

    - ``status``: ``busy`` (another run holds the lock; ``run_id`` is ``None``, nothing written),
      ``success`` (every enabled source ``ok``), ``partial``, ``blocked``, ``failed`` or
      ``cancelled`` (``check_cancel`` raised ``RunCancelled`` before a navigation).
    - ``sources``: per enabled source ``{id, type, name, status, counts, error}`` with status
      ``ok``/``partial``/``empty``/``blocked``/``failed``/``unsupported``/``skipped``.
    - ``counts``: ``new``/``changed``/``unchanged`` (each job counted once per run), ``jobs``,
      ``navigations``. Missing or failed jobs are never closed or erased.
    ``profile``/``sources`` override the saved configuration for this run only (not persisted).
    """
    lock = FileLock(str(paths.crawl_lock_path()), timeout=0)
    try:
        lock.acquire()
    except Timeout:
        return {"run_id": None, "trigger": trigger, "status": "busy", "counts": {}, "sources": [],
                "error": "已有采集正在运行"}
    try:
        profile = profile or load_profile()
        sources = sources or load_sources()
        keywords = (profile.keywords.items or deterministic_keywords(profile))[: profile.budget.max_keywords]
        with storage.connect(db_path) as conn:
            storage.recover_interrupted_runs(conn)
            run_id = storage.create_run(conn, trigger, keywords)
            fetcher = BrowserFetcher(
                budget=profile.budget, deadline=clock() + profile.budget.max_run_minutes * 60,
                browser_factory=browser_factory, sleep=sleep, clock=clock, check_cancel=check_cancel,
            )
            run = _Run(conn, run_id, profile, fetcher)
            results: list[dict[str, Any]] = []
            error: str | None = None
            cancelled = False
            try:
                exhausted = False
                for source in [item for item in sources.sources if item.enabled]:
                    result = _collect_source(run, source, keywords, exhausted)
                    exhausted = exhausted or result.pop("_exhausted", False)
                    results.append(result)
                    storage.record_source_health(conn, run_id, result)
                    conn.commit()
                if not results:
                    error = "没有启用的来源"
            except RunCancelled:
                cancelled, error = True, "用户取消"
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"[:500]
                raise
            finally:
                fetcher.close()
                counts = {name: sum(1 for value in run.outcomes.values() if value == name)
                          for name in ("new", "changed", "unchanged")}
                counts.update(jobs=len(run.outcomes), navigations=fetcher.navigations)
                status = "cancelled" if cancelled else (
                    "failed" if error and not results else _run_status(results)
                )
                if status != "success" and not error:
                    error = "; ".join(f"{item['id']}: {item['status']}" for item in results if item["status"] != "ok")
                storage.finish_run(conn, run_id, status=status, counts=counts, sources=results, error=error)
                conn.commit()  # persist the final status even when re-raising
        return {"run_id": run_id, "trigger": trigger, "status": status, "counts": counts,
                "sources": results, "error": error}
    finally:
        lock.release()


def _collect_source(run: _Run, source: Any, keywords: list[str], exhausted: bool) -> dict[str, Any]:
    """Run one source handler, converting every failure into an explicit source status."""
    result: dict[str, Any] = {"id": source.id, "type": source.type, "name": source.name,
                              "status": "skipped", "counts": _new_counts(), "error": None}
    handler = _HANDLERS.get(source.type)
    if handler is None:
        result.update(status="unsupported", error=f"来源类型 {source.type} 暂不支持")
        return result
    if exhausted:
        result["error"] = "超出运行时长预算"
        return result
    errors: list[str] = []
    blocked = False
    try:
        blocked = handler(run, source, keywords, result["counts"], errors)
    except BudgetExhausted as exc:
        errors.append(str(exc))
        result["_exhausted"] = True
    except RunCancelled:
        raise
    except Exception as exc:  # one broken source must not stop the others
        errors.append(f"{type(exc).__name__}: {exc}"[:300])
    counts = result["counts"]
    failed_details = {key[8:]: value for key, value in counts.items()
                      if key.startswith("details_") and key[8:] in _DETAIL_FAILURES and value}
    if failed_details:  # 404s are page facts, not source failures
        errors.append("详情失败 " + ", ".join(f"{name}={value}" for name, value in failed_details.items()))
    result["status"] = _source_status(result["counts"], blocked, errors)
    result["error"] = "; ".join(errors)[:1000] or None
    return result
