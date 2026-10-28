import json
import socket

import pytest
from filelock import FileLock

from backend.plugins.modules.job_intel import collector, parsing, paths, storage
from backend.plugins.modules.job_intel.profile import (
    SourceConfig,
    SourcesConfig,
    default_profile,
    load_sources,
    save_sources,
)

SEARCH = collector.liepin_search_url("Excel", 0)
JOB1, JOB2 = "https://www.liepin.com/job/1001.shtml", "https://www.liepin.com/job/1002.shtml"
FILLER = "<p>" + "公开岗位列表说明文字。" * 40 + "</p>"


def _card(url, title, company):
    return (f'<div class="jobCardPcContainer"><a href="{url}?pgRef=x"><div class="jobTitleBox">'
            f'<div class="ellipsis-1">{title}</div><span class="ellipsis-1">北京-朝阳区</span></div>'
            f'<span>20-30k</span></a><span class="companyName">{company}</span></div>')


LIST_HTML = f"<html><body>{_card(JOB1, 'Excel 专员', '甲公司')}{_card(JOB2, '报表分析', '乙公司')}{FILLER}</body></html>"


def _detail(title, description):
    ld = {"@type": "JobPosting", "title": title, "description": description,
          "hiringOrganization": {"name": "甲公司"}, "employmentType": "FULL_TIME"}
    return f'<html><script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>{FILLER}</html>'


class FakeTab:
    def __init__(self, browser):
        self.browser, self.url, self.html, self.title = browser, "", "", ""

    def get(self, url, retry=0, timeout=None):
        self.browser.visits.append(url)
        page = self.browser.pages.get(url)
        if page is None:
            raise RuntimeError("load failed")
        self.url, self.title, self.html = page.get("final", url), page.get("title", "t"), page["html"]
        return True


class FakeBrowser:
    def __init__(self, pages):
        self.pages, self.visits, self.closed, self.tabs_count = pages, [], [], 2

    def new_tab(self, background=False):
        assert background
        self.tab = FakeTab(self)
        return self.tab

    def close_tabs(self, tab):
        self.closed.append(tab)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "data_root", lambda: tmp_path)
    monkeypatch.setattr(parsing.socket, "getaddrinfo",
                        lambda host, port, *a, **k: [(socket.AF_INET, 1, 6, "", ("93.184.216.34", port))])
    profile = default_profile()
    profile.keywords.items = ["Excel"]
    profile.budget.min_interval_seconds = 2.0
    return profile


def _run(profile, pages, sources=None, **kwargs):
    browser = FakeBrowser(pages)
    sources = sources or SourcesConfig(sources=[SourceConfig(id="liepin", type="liepin_search", name="猎聘")])
    result = collector.run_collection(profile=profile, sources=sources, browser_factory=lambda: browser,
                                      sleep=lambda s: None, **kwargs)
    return result, browser


def test_full_run_then_incremental_counts_each_job_once(env):
    pages = {SEARCH: {"html": LIST_HTML}, JOB1: {"html": _detail("Excel 专员", "做报表")},
             JOB2: {"html": _detail("报表分析", "分析数据")}}
    first, browser = _run(env, pages)
    assert first["status"] == "success"
    assert first["counts"]["new"] == 2 and first["counts"]["jobs"] == 2
    assert first["sources"][0]["counts"]["details_ok"] == 2
    assert browser.closed == [browser.tab]
    pages[JOB1]["html"] = _detail("Excel 专员", "做报表和看板")
    env.budget.detail_recheck_days = 1
    second, browser = _run(env, pages)
    assert second["counts"] == {"new": 0, "changed": 0, "unchanged": 2, "jobs": 2, "navigations": 1}
    assert storage.list_runs()["total"] == 2


def test_blocked_and_404_keep_existing_jobs(env):
    pages = {SEARCH: {"html": LIST_HTML}, JOB1: {"html": "<html>gone</html>", "title": "404 页面不存在"},
             JOB2: {"html": "<html>x</html>", "final": "https://passport.liepin.com/login"}}
    result, _ = _run(env, pages)
    assert result["status"] == "partial"
    jobs = {job["url"]: job for job in storage.list_jobs()["items"]}
    assert jobs[JOB1]["detail_status"] == "not_found" and jobs[JOB1]["title"] == "Excel 专员"
    assert jobs[JOB2]["detail_status"] == "blocked"
    login = {SEARCH: {"html": "<html>请登录</html>", "final": "https://passport.liepin.com/login?x=1"}}
    blocked, _ = _run(env, login)
    assert blocked["status"] == "blocked" and blocked["sources"][0]["status"] == "blocked"
    assert storage.list_jobs()["total"] == 2
    assert storage.summary()["sources"][0]["consecutive_failures"] == 1


def test_source_failures_are_explicit_and_isolated(env):
    sources = SourcesConfig(sources=[
        SourceConfig(id="feed", type="rss", name="RSS", urls=["https://example.com/feed"]),
        SourceConfig(id="pages", type="jsonld_pages", name="官网", urls=["http://127.0.0.1/jobs"]),
        SourceConfig(id="liepin", type="liepin_search", name="猎聘"),
    ])
    result, _ = _run(env, {SEARCH: {"html": LIST_HTML}}, sources=sources)
    statuses = {item["id"]: item["status"] for item in result["sources"]}
    assert statuses["feed"] == "unsupported" and statuses["pages"] == "failed"
    assert statuses["liepin"] == "partial"  # details failed to load, list succeeded
    assert result["status"] == "partial"
    only_bad = SourcesConfig(sources=sources.sources[:2])
    failed, _ = _run(env, {}, sources=only_bad)
    assert failed["status"] == "failed" and storage.get_run(failed["run_id"])["status"] == "failed"


def test_jsonld_pages_follow_same_site_keyword_links(env):
    career = "https://careers.example.com/"
    html = (f'<html><a href="/jobs/1">Excel 数据岗</a><a href="/about">关于</a>'
            f'<a href="https://other.example.com/x">Excel 外站</a>{FILLER}</html>')
    pages = {career: {"html": html}, career + "jobs/1": {"html": _detail("Excel 数据岗", "官网职位")}}
    sources = SourcesConfig(sources=[SourceConfig(id="site", type="jsonld_pages", name="官网", urls=[career])])
    result, browser = _run(env, pages, sources=sources)
    assert result["status"] == "success" and result["counts"]["new"] == 1
    assert browser.visits == [career, career + "jobs/1"]


def test_budget_limits_details_and_duration(env):
    env.budget.max_detail_pages = 1
    pages = {SEARCH: {"html": LIST_HTML}, JOB1: {"html": _detail("a", "b")}, JOB2: {"html": _detail("c", "d")}}
    result, browser = _run(env, pages)
    assert result["sources"][0]["counts"]["details_attempted"] == 1 and len(browser.visits) == 2
    ticks = iter([0.0, 0.0, 10_000.0, 10_000.0, 10_000.0])
    timed, _ = _run(env, pages, clock=lambda: next(ticks, 10_000.0))
    assert timed["sources"][0]["status"] == "partial" and "预算" in timed["sources"][0]["error"]


def test_concurrent_run_returns_busy(env):
    with FileLock(str(paths.crawl_lock_path())):
        result, browser = _run(env, {})
    assert result["status"] == "busy" and result["run_id"] is None
    assert browser.visits == [] and storage.list_runs()["total"] == 0


def test_sources_keep_long_urls_whole(env):
    long_url = "https://careers.example.com/search?q=Excel,数据&location=北京,上海&" + "x" * 300
    save_sources(SourcesConfig(sources=[SourceConfig(id="site", type="jsonld_pages", name="官网", urls=[long_url])]))
    assert load_sources().sources[0].urls == [long_url]


def test_detail_budget_rotates_over_runs(env):
    env.budget.max_detail_pages = 1
    pages = {SEARCH: {"html": LIST_HTML}, JOB1: {"html": _detail("a", "b")}, JOB2: {"html": _detail("c", "d")}}
    _, first = _run(env, pages)
    _, second = _run(env, pages)
    assert first.visits[1] == JOB1 and second.visits[1] == JOB2


def test_detail_mismatch_never_overwrites_requested_job(env):
    other = json.dumps({"@type": "JobPosting", "title": "别的岗位", "url": "https://www.liepin.com/job/9.shtml"})
    pages = {SEARCH: {"html": LIST_HTML},
             JOB1: {"html": f'<script type="application/ld+json">{other}</script>{FILLER}'},
             JOB2: {"html": _detail("报表分析", "x"), "final": "https://www.liepin.com/job/9.shtml"}}
    result, _ = _run(env, pages)
    assert result["sources"][0]["counts"]["details_mismatch"] == 2
    jobs = {job["url"]: job for job in storage.list_jobs()["items"]}
    assert jobs[JOB1]["title"] == "Excel 专员" and jobs[JOB1]["detail_status"] == "mismatch"
    assert jobs[JOB2]["title"] == "报表分析" and jobs[JOB2]["description"] is None
    assert "https://www.liepin.com/job/9.shtml" not in jobs


class RenderingTab:
    """Tab whose DOM is a skeleton for the first ``skeleton_reads`` reads after ``get``."""

    def __init__(self, final_html, skeleton_reads, url=""):
        self.final_html, self.skeleton_reads, self.reads, self.url = final_html, skeleton_reads, 0, url
        self.title, self.gets = "猎聘", 0

    def get(self, url, retry=0, timeout=None):
        self.gets, self.url, self.reads = self.gets + 1, url, 0
        return True

    @property
    def html(self):
        self.reads += 1
        return "<html><div id='app'></div></html>" if self.reads <= self.skeleton_reads else self.final_html


def _fetcher(env, tab):
    now = [0.0]
    browser = FakeBrowser({})
    browser.new_tab = lambda background=False: tab

    def sleep(seconds):
        now[0] += seconds

    fetcher = collector.BrowserFetcher(budget=env.budget, deadline=10_000.0, browser_factory=lambda: browser,
                                       sleep=sleep, clock=lambda: now[0])
    return fetcher, now


def test_fetch_waits_for_client_rendered_content(env):
    tab = RenderingTab(LIST_HTML, skeleton_reads=4)
    fetcher, now = _fetcher(env, tab)
    page = fetcher.fetch(SEARCH, ready=collector._has_search_jobs)
    assert page.status == "ok" and page.error is None and tab.gets == 1
    assert len(parsing.parse_liepin_search(page.html, page.final_url)) == 2
    assert 0 < now[0] < env.budget.page_timeout_seconds


def test_fetch_wait_is_bounded_and_never_renavigates(env):
    tab = RenderingTab(LIST_HTML, skeleton_reads=10**6)
    fetcher, now = _fetcher(env, tab)
    page = fetcher.fetch(SEARCH, ready=collector._has_search_jobs)
    assert tab.gets == 1 and now[0] <= env.budget.page_timeout_seconds
    assert page.status == "ok" and page.error == "等待页面内容超时"
    assert collector.classify_page(page.final_url, page.title, page.html, 0) == "empty"
    cancelled = RenderingTab(LIST_HTML, skeleton_reads=10**6)
    fetcher, _ = _fetcher(env, cancelled)

    def cancel():
        if cancelled.gets:
            raise collector.RunCancelled("用户取消")

    fetcher._check_cancel = cancel
    with pytest.raises(collector.RunCancelled):
        fetcher.fetch(SEARCH, ready=collector._has_search_jobs)


def test_fetch_never_reports_previous_page_as_new(env):
    class StuckTab(RenderingTab):
        def get(self, url, retry=0, timeout=None):
            self.gets += 1
            return True

        @property
        def html(self):
            return LIST_HTML

    tab = StuckTab(LIST_HTML, 0, url=SEARCH)
    fetcher, _ = _fetcher(env, tab)
    page = fetcher.fetch(collector.liepin_search_url("Excel", 1), ready=collector._has_search_jobs)
    assert page.status == "error" and "上一页" in page.error
