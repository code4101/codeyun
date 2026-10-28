import pytest

from backend.plugins.modules.job_intel import paths, storage
from backend.plugins.modules.job_intel.profile import default_profile
from backend.plugins.modules.job_intel.scoring import parse_salary, score_job

URL = "https://www.liepin.com/job/1983260849.shtml"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "data_root", lambda: tmp_path)
    return tmp_path / "job_intel.sqlite3"


def _list_job(**extra):
    job = {"url": URL + "?pgRef=a&d_posi=0", "title": "Excel 数据专员", "company": "甲公司",
           "location": "北京-朝阳区", "salary_text": "20-30k·17薪", "evidence": "card text"}
    job.update(extra)
    return job


def _upsert(job, kind, run_id, now):
    with storage.connect() as conn:
        return storage.upsert_job(conn, job, kind=kind, source_id="liepin", run_id=run_id,
                                  profile=default_profile(), now=now)


def test_dedupe_ignores_tracking_and_records_changes(db):
    assert _upsert(_list_job(), "list", 1, 100) == "new"
    assert _upsert(_list_job(url=URL + "?pgRef=b", evidence="other trace"), "list", 2, 200) == "unchanged"
    assert _upsert(_list_job(salary_text="25-35k"), "list", 3, 300) == "changed"
    items = storage.list_jobs()["items"]
    assert len(items) == 1 and items[0]["url"] == URL
    job = storage.get_job(items[0]["id"])
    assert job["first_seen"] == 100 and job["last_seen"] == 300 and job["last_changed"] == 300
    assert job["salary_min"] == 25000 and job["salary_currency"] == "CNY" and job["salary_period"] == "month"
    assert [c["fields"] for c in job["changes"]] == [{"salary_text": ["20-30k·17薪", "25-35k"]}]


def test_list_summary_never_erases_detail_and_same_run_is_new(db):
    assert _upsert(_list_job(), "list", 1, 100) == "new"
    detail = {"url": URL, "title": "Excel 数据专员", "location": "北京 朝阳区",
              "description": "负责报表", "evidence": {"@type": "JobPosting"}}
    assert _upsert(detail, "detail", 1, 101) == "changed"
    later = _list_job(location="北京-朝阳区", description=None, salary_text="")
    assert _upsert(later, "list", 2, 200) == "unchanged"
    job = storage.get_job(storage.list_jobs()["items"][0]["id"])
    assert job["location"] == "北京 朝阳区" and job["description"] == "负责报表"
    assert job["salary_text"] == "20-30k·17薪"
    assert job["changes"] == []  # first-run enrichment is not a change
    assert job["detail_evidence"] == {"@type": "JobPosting"} and job["list_evidence"] == "card text"


def test_failed_detail_keeps_data_and_flags_survive_crawls(db):
    _upsert(_list_job(), "list", 1, 100)
    job_id = storage.list_jobs()["items"][0]["id"]
    storage.update_job_flags(job_id, starred=True, ignored=True, note="看看")
    with storage.connect() as conn:
        storage.mark_detail_status(conn, URL, "not_found", now=150)
        assert not storage.needs_detail(conn, URL, recheck_days=7, now=200)
        storage.mark_detail_status(conn, URL, "error", now=150)
        assert storage.needs_detail(conn, URL, recheck_days=7, now=200)
    _upsert(_list_job(title="新标题"), "list", 2, 300)
    job = storage.get_job(job_id)
    assert job["title"] == "新标题" and job["starred"] and job["ignored"] and job["note"] == "看看"
    assert storage.list_jobs()["total"] == 0  # ignored hidden by default
    assert storage.list_jobs(ignored=None, starred=True)["total"] == 1
    assert storage.list_companies()["items"][0]["name"] == "甲公司"
    with pytest.raises(KeyError):
        storage.update_job_flags(999, starred=True)


def test_runs_and_source_health(db):
    with storage.connect() as conn:
        run_id = storage.create_run(conn, "manual", ["Excel"])
        storage.record_source_health(conn, run_id, {"id": "liepin", "type": "liepin_search", "name": "猎聘",
                                                    "status": "blocked", "error": "登录墙"})
        storage.finish_run(conn, run_id, status="blocked", counts={}, sources=[], error="登录墙")
        with pytest.raises(ValueError):
            storage.finish_run(conn, run_id, status="ok", counts={}, sources=[])
    summary = storage.summary()
    assert summary["last_run"]["status"] == "blocked"
    assert summary["sources"][0]["consecutive_failures"] == 1


def test_salary_and_score_unknowns():
    assert parse_salary("1.5-2万")["min"] == 15000
    assert parse_salary("200-300元/天")["period"] == "day"
    assert parse_salary("20000-30000 CNY/MONTH") == {"min": 20000, "max": 30000, "currency": "CNY",
                                                    "period": "month", "months": None}
    assert parse_salary("面议")["min"] is None and parse_salary("3-5年")["min"] is None
    profile = default_profile()
    profile.locations = ["上海"]
    result = score_job({"title": "Excel 报表专员", "employment_type": "FULL_TIME"}, profile)
    assert "location" in result["unknown"] and result["score"] > 0
    assert {r["kind"] for r in result["reasons"]} == {"skill", "work_type"}


@pytest.mark.parametrize("text,low,high", [
    ("20k-30k", 20000, 30000), ("1万-2万", 10000, 20000), ("8千-1.2万", 8000, 12000),
    ("20-30k·14薪", 20000, 30000), ("1.5-2万/月", 15000, 20000),
])
def test_salary_two_sided_units(text, low, high):
    result = parse_salary(text)
    assert (result["min"], result["max"], result["period"]) == (low, high, "month")


def test_salary_ambiguous_is_unknown():
    assert parse_salary("20k-30")["min"] is None


def test_companies_sharing_ats_host_stay_separate(db):
    ats = "https://jobs.ats.example/"
    _upsert({"url": "https://jobs.ats.example/a/1", "title": "a", "company": "甲公司", "company_url": ats + "a"},
            "detail", 1, 100)
    _upsert({"url": "https://jobs.ats.example/b/1", "title": "b", "company": "乙公司", "company_url": ats + "b"},
            "detail", 1, 100)
    _upsert({"url": "https://jobs.ats.example/a/2", "title": "c", "company": "甲 公司"}, "detail", 1, 100)
    names = sorted((c["name"], c["job_count"]) for c in storage.list_companies()["items"])
    assert names == [("乙公司", 1), ("甲公司", 2)]


def test_unsafe_links_rejected_or_cleared(db):
    with pytest.raises(ValueError):
        _upsert({"url": "javascript:alert(1)", "title": "x"}, "detail", 1, 100)
    _upsert({"url": "https://a.example/j/1", "title": "x", "company": "c", "company_url": "javascript:x"},
            "detail", 1, 100)
    assert storage.list_jobs()["items"][0]["company_url"] is None


def test_detail_queue_prefers_unchecked_then_oldest(db):
    urls = [f"https://www.liepin.com/job/{n}.shtml" for n in (1, 2, 3)]
    for url in urls:
        _upsert({"url": url, "title": url}, "list", 1, 100)
    with storage.connect() as conn:
        assert storage.detail_queue(conn, urls, recheck_days=1, limit=1, now=100) == urls[:1]
        storage.mark_detail_status(conn, urls[0], "error", now=150)
        assert storage.detail_queue(conn, urls, recheck_days=1, limit=3, now=200) == [urls[1], urls[2], urls[0]]
        for url, checked in zip(urls, (500, 300, 400)):
            conn.execute("UPDATE jobs SET detail_status='ok', detail_checked_at=? WHERE url=?", (checked, url))
        later = 400 + 86400
        assert storage.detail_queue(conn, urls, recheck_days=1, limit=2, now=later) == [urls[1], urls[2]]
