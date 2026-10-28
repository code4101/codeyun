import csv
import io
import socket
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend.core.ai.chat as ai_chat
import backend.core.jobs.local_runtime as local_runtime
import backend.core.jobs.scheduler as scheduler
from backend.core.access import auth
from backend.db import get_session
from backend.plugins.modules import job_intel
from backend.plugins.modules.job_intel import parsing, paths, scheduled, storage
from backend.plugins.modules.job_intel.export import export_jobs_csv

OWNER = SimpleNamespace(id=1, is_active=True, is_superuser=True)


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "data_root", lambda: tmp_path)
    monkeypatch.setattr(parsing.socket, "getaddrinfo",
                        lambda host, port, *a, **k: [(socket.AF_INET, 1, 6, "", ("93.184.216.34", port))])
    calls = SimpleNamespace(policies=[], enabled=[], refreshed=[], submitted=[])
    monkeypatch.setattr(scheduler, "set_background_task_schedule_policy", lambda key, p: calls.policies.append((key, p)))
    monkeypatch.setattr(scheduler, "set_background_task_enabled", lambda key, e: calls.enabled.append((key, e)))
    monkeypatch.setattr(scheduler, "refresh_background_task_schedule_states", lambda key=None: calls.refreshed.append(key))
    monkeypatch.setattr(scheduler, "get_background_task_runner_snapshot", lambda: {
        "runner_running": True,
        "tasks": {scheduled.TASK_KEY: {"enabled": bool(calls.enabled and calls.enabled[-1][1]),
                                       "next_run_at": "2026-10-29T09:00:00"}},
    })
    monkeypatch.setattr(local_runtime, "find_active_local_job_run", lambda *a, **k: None)

    def submit_once(**kwargs):
        calls.submitted.append(kwargs)
        return SimpleNamespace(id="job-1", status="queued"), True

    monkeypatch.setattr(local_runtime, "submit_local_job_once", submit_once)
    application = FastAPI()
    job_intel.register(application)

    def no_session():
        yield None

    application.dependency_overrides[get_session] = no_session
    application.state.calls = calls
    return application


@pytest.fixture()
def owner(app):
    app.dependency_overrides[auth.get_current_active_superuser] = lambda: OWNER
    return TestClient(app)


def _seed(title="Excel 专员", url="https://www.liepin.com/job/1.shtml", **extra):
    with storage.connect() as conn:
        storage.upsert_job(conn, {"url": url, "title": title, "company": "甲公司", "salary_text": "20-30k",
                                  **extra}, kind="list", source_id="liepin", run_id=1)


def test_every_route_requires_owner(app):
    anonymous = TestClient(app)
    routes = [(method, route.path.replace("{job_id}", "1").replace("{run_id}", "1"))
              for route in app.routes if route.path.startswith("/api/job-intel") for method in route.methods]
    assert len(routes) == 18
    for method, path in routes:
        assert anonymous.request(method, path, json={}).status_code == 401, (method, path)
    app.dependency_overrides[auth.get_current_active_user] = lambda: SimpleNamespace(is_active=True, is_superuser=False)
    assert TestClient(app).get("/api/job-intel/summary").status_code == 400


def test_jobs_flags_and_detail(owner):
    _seed()
    listed = owner.get("/api/job-intel/jobs").json()
    job_id = listed["items"][0]["id"]
    assert listed["total"] == 1
    assert owner.patch(f"/api/job-intel/jobs/{job_id}", json={"ignored": True}).json()["ignored"] is True
    assert owner.get("/api/job-intel/jobs").json()["total"] == 0
    assert owner.get("/api/job-intel/jobs", params={"ignored": "only"}).json()["total"] == 1
    assert owner.get(f"/api/job-intel/jobs/{job_id}").json()["changes"] == []
    assert owner.get("/api/job-intel/jobs/999").status_code == 404
    assert owner.patch("/api/job-intel/jobs/999", json={"starred": True}).status_code == 404
    assert owner.get("/api/job-intel/companies").json()["items"][0]["job_count"] == 1
    assert owner.get("/api/job-intel/summary").json()["jobs"] == 1
    assert owner.get("/api/job-intel/runs/5").status_code == 404


def test_collect_is_queued_and_returns_immediately(owner, app):
    response = owner.post("/api/job-intel/collect")
    assert response.status_code == 202 and response.json() == {"job_id": "job-1", "created": True, "status": "queued"}
    submitted = app.state.calls.submitted[0]
    assert submitted["job_type"] == "job-intel.collection" and submitted["resource_key"] == "job-intel:collection"
    assert submitted["payload"] == {"trigger": "manual"} and submitted["user_id"] == 1


def test_schedule_enable_disable_and_profile_time_sync(owner, app):
    calls = app.state.calls
    status = owner.put("/api/job-intel/schedule", json={"enabled": True}).json()
    assert status["enabled"] is True and status["daily_time"] == "09:00"
    assert calls.policies[-1][1]["trigger"] == {"type": "daily", "time": "09:00"}
    profile = owner.get("/api/job-intel/profile").json()
    profile["daily_time"] = "07:30"
    saved = owner.put("/api/job-intel/profile", json=profile).json()
    assert saved["schedule_synced"] is True
    assert calls.policies[-1] == (scheduled.TASK_KEY, scheduled.schedule_policy("07:30"))
    assert owner.put("/api/job-intel/profile", json=saved["profile"]).json()["schedule_synced"] is False
    assert owner.put("/api/job-intel/schedule", json={"enabled": False}).json()["enabled"] is False
    assert calls.enabled[-1] == (scheduled.TASK_KEY, False)
    assert owner.get("/api/job-intel/schedule").json()["daily_time"] == "07:30"


def test_profile_update_rescores(owner):
    _seed(title="仓库搬运")
    profile = owner.get("/api/job-intel/profile").json()
    profile["skills"] = ["搬运"]
    assert owner.put("/api/job-intel/profile", json=profile).json()["rescored"] == 1
    assert owner.get("/api/job-intel/jobs").json()["items"][0]["score"] > 0


def test_ai_keywords_failure_falls_back_and_success_uses_ds(owner, monkeypatch):
    seen = {}

    def broken(**kwargs):
        seen.update(kwargs)
        raise RuntimeError("provider down")

    monkeypatch.setattr(ai_chat, "chat_with_provider", broken)
    result = owner.post("/api/job-intel/keywords/generate", json={"use_ai": True}).json()
    assert result["ok"] is False and "provider down" in result["error"]
    assert result["profile"]["keywords"]["source"] == "deterministic" and result["profile"]["keywords"]["items"]
    assert seen["provider_id"] == "ds" and "model" not in seen and "api_key" not in seen
    monkeypatch.setattr(ai_chat, "chat_with_provider",
                        lambda **kw: {"content": '{"keywords": ["数据分析师", "报表专员"]}', "model": "m"})
    ok = owner.post("/api/job-intel/keywords/generate", json={"use_ai": True}).json()
    assert ok["ok"] and ok["profile"]["keywords"]["items"] == ["数据分析师", "报表专员"]
    manual = owner.put("/api/job-intel/keywords", json={"items": ["Excel 兼职"]}).json()
    assert manual["keywords"] == {**manual["keywords"], "items": ["Excel 兼职"], "source": "manual"}


def test_sources_validation(owner):
    bad = {"sources": [{"id": "site", "type": "jsonld_pages", "name": "官网", "urls": ["http://127.0.0.1/x"]}]}
    assert owner.put("/api/job-intel/sources", json=bad).status_code == 422
    good = {"sources": [{"id": "site", "type": "jsonld_pages", "name": "官网", "urls": ["https://a.example/jobs"]}]}
    assert owner.put("/api/job-intel/sources", json=good).status_code == 200
    assert owner.get("/api/job-intel/sources").json()["sources"][0]["urls"] == ["https://a.example/jobs"]


def test_csv_export_bom_escaping_formula_and_truncation(owner):
    _seed(title='=HYPERLINK("x")', note=None)
    _seed(title='含,逗号"引号\n换行', url="https://www.liepin.com/job/2.shtml")
    response = owner.get("/api/job-intel/jobs/export.csv")
    assert response.content.startswith(b"\xef\xbb\xbf")
    assert response.headers["X-Export-Total"] == "2" and response.headers["X-Export-Truncated"] == "0"
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    titles = {row["title"] for row in rows}
    assert titles == {"'=HYPERLINK(\"x\")", '含,逗号"引号\n换行'}
    assert {row["salary_text"] for row in rows} == {"20-30k"}
    body, meta = export_jobs_csv(max_rows=1)
    assert meta == {"total": 2, "exported": 1, "truncated": True, "max_rows": 1}
    assert body.decode("utf-8-sig").strip().splitlines()[-1].startswith("# 已截断：共 2 条")


def test_local_job_handler_reports_real_failure(monkeypatch):
    from backend.plugins.modules.job_intel import collector

    context = SimpleNamespace(heartbeat=lambda **kw: None, raise_if_cancelled=lambda: None)
    monkeypatch.setattr(collector, "run_collection", lambda trigger, **kw: {"status": "blocked", "error": "登录墙", "counts": {}})
    with pytest.raises(RuntimeError, match="blocked"):
        scheduled.run_collection_job(context, {"trigger": "schedule"})
    monkeypatch.setattr(collector, "run_collection", lambda trigger, **kw: {"status": "partial", "counts": {"new": 3}})
    assert scheduled.run_collection_job(context, {"trigger": "schedule"})["status"] == "partial"
