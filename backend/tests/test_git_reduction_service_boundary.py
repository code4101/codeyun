"""Git reduction orchestration uses one core owner and synthetic providers only."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.core.ai import git_reduction_service as service
from backend.models import GitReductionRun, User, UserDevice


class Context:
    def __init__(self):
        self.cancel_checks = 0
        self.progress = []

    def raise_if_cancelled(self):
        self.cancel_checks += 1

    def heartbeat(self, **kwargs):
        self.progress.append(kwargs)


@pytest.fixture
def dependencies(monkeypatch):
    user = User(id=7, username="synthetic-editor", hashed_password="unused")
    entry = UserDevice(entry_id="synthetic-entry", user_id=7, device_id="synthetic-device",
                       mode="local", name="Synthetic", token="synthetic-device-secret")
    rows = {(User, 7): user, (UserDevice, entry.entry_id): entry}
    commits, generations, runtime_calls, persisted = [], [], [], []
    prior_cache = dict(service._GIT_REDUCTION_RUN_STATE)

    class Session:
        def __init__(self, engine=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def get(self, model, key):
            return rows.get((model, key))

        def add(self, row):
            rows[(type(row), row.id)] = row

        def commit(self):
            persisted.extend(row.model_dump() for (model, _), row in rows.items()
                             if model is GitReductionRun)

        def refresh(self, row):
            pass

    # A strict signature catches the old Local Job's missing None overrides.
    def runtime(*, session, current_user, provider, base_url, api_key, model):
        assert current_user is user
        runtime_calls.append(dict(provider=provider, base_url=base_url, api_key=api_key, model=model))
        return "synthetic-provider", "https://synthetic.invalid", "synthetic-ai-secret", "synthetic-model", ()

    inspect = dict(cwd="synthetic-repo", repo_root="synthetic-repo", branch="main", clean=False)

    def generate(**kwargs):
        generations.append(kwargs)
        kwargs["progress_callback"]({"event": "prepared", "source_unit_count": 2,
                                     "estimated_level_count": 1})
        kwargs["progress_callback"]({"event": "chunk_completed", "level": 1,
                                     "chunk_count": 2, "completed_chunk_count": 1,
                                     "completed_level_chunk_count": 1})
        return dict(inspect=inspect, subject="Synthetic summary", full_message="Synthetic summary",
                    body=[], model="synthetic-model", reduction=dict(run_id="synthetic-tree",
                    profile_id="git", level_count=1, source_unit_count=2, node_count=1))

    def commit(cwd, **kwargs):
        commits.append((cwd, kwargs))
        return dict(cwd=cwd, repo_root=cwd, branch="main", commit_hash="synthetic-hash",
                    short_hash="synthetic", summary=kwargs["subject"],
                    full_message=kwargs["subject"], clean=True)

    def new_run(run_id, **kwargs):
        row = GitReductionRun(id=run_id, user_id=7, entry_id=entry.entry_id,
                              cwd="synthetic-repo", provider="synthetic-provider",
                              model="synthetic-model", status="running", **kwargs)
        rows[(GitReductionRun, run_id)] = row
        return row

    monkeypatch.setattr(service, "Session", Session)
    monkeypatch.setattr(service, "resolve_ai_git_commit_runtime_config", runtime)
    monkeypatch.setattr(service, "collect_git_reduction_source_units",
                        lambda cwd: {**inspect, "source_unit_count": 2})
    monkeypatch.setattr(service, "generate_ai_git_commit_draft_hierarchical", generate)
    monkeypatch.setattr(service, "create_git_commit", commit)
    yield SimpleNamespace(user=user, entry=entry, rows=rows, new_run=new_run, Session=Session,
                          commits=commits, generations=generations, runtime_calls=runtime_calls,
                          persisted=persisted, generate=generate, inspect=inspect)
    service._GIT_REDUCTION_RUN_STATE.clear()
    service._GIT_REDUCTION_RUN_STATE.update(prior_cache)


def test_real_dispatcher_resolves_credentials_and_publishes_progress(dependencies):
    from backend.core.jobs.local_handlers import run_git_reduction

    deps = dependencies
    row = deps.new_run("synthetic-success", auto_commit=True)
    context = Context()
    result = run_git_reduction(context, {"run_id": row.id, "user_id": 7})
    assert result == dict(run_id=row.id, status="completed", source_unit_count=2, completed_chunk_count=1)
    assert context.cancel_checks == 1
    assert context.progress[-1]["stage"] == "git-reduction"
    assert deps.runtime_calls == [dict(provider="synthetic-provider", model="synthetic-model",
                                       base_url=None, api_key=None)]
    assert deps.generations[0]["api_key"] == "synthetic-ai-secret"
    assert len(deps.commits) == 1
    assert row.result_json["subject"] == "Synthetic summary"
    assert row.commit_json["short_hash"] == "synthetic"
    assert any(p["completed_chunk_count"] == 1 and p["status"] == "running" for p in deps.persisted)
    assert service._load_git_reduction_run_state(7, deps.entry.entry_id, row.id).status == "completed"


def test_failure_keeps_progress_and_next_dispatch_is_usable(dependencies, monkeypatch):
    from backend.core.jobs.local_handlers import run_git_reduction

    deps = dependencies
    failed = deps.new_run("synthetic-failure", auto_commit=True)

    def fail(**kwargs):
        deps.generate(**kwargs)
        raise RuntimeError("synthetic reduction failure")

    monkeypatch.setattr(service, "generate_ai_git_commit_draft_hierarchical", fail)
    with pytest.raises(RuntimeError, match="synthetic reduction failure"):
        run_git_reduction(Context(), {"run_id": failed.id, "user_id": 7})
    assert failed.status == "failed"
    assert failed.completed_chunk_count == 1
    assert failed.finished_at is not None
    assert not deps.commits
    cached = service._load_git_reduction_run_state(7, deps.entry.entry_id, failed.id)
    assert cached.error_message == "synthetic reduction failure"
    assert cached.completed_chunk_count == 1

    monkeypatch.setattr(service, "generate_ai_git_commit_draft_hierarchical", deps.generate)
    later = deps.new_run("synthetic-later")
    assert run_git_reduction(Context(), {"run_id": later.id, "user_id": 7})["status"] == "completed"
    assert not deps.commits


def test_job_and_progress_are_scoped_to_user_and_entry(dependencies):
    deps = dependencies
    row = deps.new_run("synthetic-private")
    service._store_git_reduction_run_state(7, service._serialize_git_reduction_run(row).model_dump())
    assert service._load_git_reduction_run_state(8, deps.entry.entry_id, row.id) is None
    assert service._load_git_reduction_run_state(7, "another-entry", row.id) is None
    with pytest.raises(HTTPException) as caught:
        service._get_git_reduction_run_or_404(deps.Session(), SimpleNamespace(id=8), deps.entry.entry_id, row.id)
    assert caught.value.status_code == 404
    with pytest.raises(RuntimeError, match="business run not found"):
        service.run_git_reduction_local_job_payload(run_id=row.id, user_id=8)
    deps.entry.is_active = False
    with pytest.raises(RuntimeError, match="entry is unavailable"):
        service.run_git_reduction_local_job_payload(run_id=row.id, user_id=7)
    assert not deps.runtime_calls
    assert not deps.generations


def test_remote_worker_uses_shared_transport_and_only_commits_after_reduction(dependencies, monkeypatch):
    deps = dependencies
    deps.entry.mode = "remote"
    deps.entry.server_url = "https://synthetic.invalid"
    row = deps.new_run("synthetic-remote", auto_commit=True)
    calls = []

    def fetch(entry, method, path, *, json_body, timeout):
        assert entry.token == "synthetic-device-secret"
        calls.append((method, path, json_body, timeout))
        if path.endswith("reduction-input"):
            return {**deps.inspect, "source_unit_count": 2}, None
        assert deps.generations
        return dict(cwd=row.cwd, repo_root=row.cwd, branch="main", commit_hash="remote-synthetic",
                    short_hash="remote", summary="Synthetic summary", full_message="Synthetic summary", clean=True), None

    monkeypatch.setattr(service, "_fetch_remote_json", fetch)
    result = service.run_git_reduction_local_job_payload(run_id=row.id, user_id=7)
    assert result["status"] == "completed"
    assert [c[1] for c in calls] == ["/git-tools/reduction-input", "/git-tools/commit"]
    assert [c[3] for c in calls] == [60, 30]
    assert deps.generations[0]["cwd"] is None
    assert row.commit_json["short_hash"] == "remote"
    assert not deps.commits


def test_submission_does_not_persist_connection_credentials(dependencies, monkeypatch):
    deps = dependencies
    submitted = []
    monkeypatch.setattr("backend.core.settings.get_settings", lambda: SimpleNamespace(is_test=False))
    monkeypatch.setattr(service, "submit_local_job", lambda **kwargs: submitted.append(kwargs))
    request = service.GitToolStartReductionRunRequest(cwd="synthetic-repo", provider="synthetic-provider")
    result = service.start_git_reduction_run_for_entry(
        deps.entry, request, session=deps.Session(), current_user=deps.user)
    assert result.status == "running"
    assert submitted == [dict(job_type="git.reduction", user_id=7,
                              payload=dict(run_id=result.id, user_id=7))]
    assert not deps.generations
    assert not deps.commits


def test_submission_failure_is_readable_from_durable_run(dependencies, monkeypatch):
    deps = dependencies
    monkeypatch.setattr("backend.core.settings.get_settings", lambda: SimpleNamespace(is_test=False))

    def reject(**kwargs):
        raise RuntimeError("synthetic queue unavailable")

    monkeypatch.setattr(service, "submit_local_job", reject)
    request = service.GitToolStartReductionRunRequest(cwd="synthetic-repo")
    with pytest.raises(HTTPException) as caught:
        service.start_git_reduction_run_for_entry(
            deps.entry, request, session=deps.Session(), current_user=deps.user)
    assert caught.value.status_code == 503
    row = next(row for (model, _), row in deps.rows.items() if model is GitReductionRun)
    result = service.get_git_reduction_run_for_entry(
        deps.entry, row.id, session=deps.Session(), current_user=deps.user)
    assert result.status == "failed"
    assert "synthetic queue unavailable" in result.error_message
    assert result.finished_at is not None
    assert not deps.generations


def test_transient_credentials_stay_in_single_process_worker(dependencies, monkeypatch):
    deps = dependencies
    workers = []
    monkeypatch.setattr("backend.core.settings.get_settings", lambda: SimpleNamespace(is_test=False))
    monkeypatch.setattr(service, "submit_local_job", lambda **kwargs: pytest.fail("Transient credentials queued"))

    class Thread:
        def __init__(self, **kwargs):
            workers.append(kwargs)

        def start(self):
            workers[-1]["starts"] = workers[-1].get("starts", 0) + 1

    monkeypatch.setattr(service.threading, "Thread", Thread)
    request = service.GitToolStartReductionRunRequest(
        cwd="synthetic-repo", api_key="request-secret", base_url="https://request.invalid")
    result = service.start_git_reduction_run_for_entry(
        deps.entry, request, session=deps.Session(), current_user=deps.user)
    assert len(workers) == 1
    assert workers[0]["starts"] == 1
    assert workers[0]["target"] is service._run_git_reduction_worker
    assert workers[0]["kwargs"]["api_key"] == "synthetic-ai-secret"
    assert deps.runtime_calls[0]["api_key"] == "request-secret"
    assert result.status == "running"
    assert "request-secret" not in result.model_dump_json()
    assert "synthetic-ai-secret" not in result.model_dump_json()
    assert not deps.generations


def test_legacy_exports_refer_to_the_single_service_and_contracts():
    from backend.api.routes.devices import device_entries
    from backend.api.routes.ai import git_tools
    from backend.core.ai import git_contracts
    from backend.core.devices import http_proxy

    for name in ("GitToolStartReductionRunRequest", "GitReductionRunRead",
                 "_serialize_git_reduction_run", "_store_git_reduction_run_state",
                 "_load_git_reduction_run_state", "_get_git_reduction_run_or_404",
                 "_load_git_reduction_input", "_run_git_reduction_worker",
                 "_git_reduction_entry_snapshot", "run_git_reduction_local_job_payload",
                 "_GIT_REDUCTION_RUN_STATE", "_GIT_REDUCTION_RUN_STATE_LOCK"):
        assert getattr(device_entries, name) is getattr(service, name)
    for name in ("GitToolReduceResponse", "GitToolCommitResponse", "GitToolReductionInputResponse"):
        assert getattr(device_entries, name) is getattr(git_contracts, name)
        assert getattr(git_tools, name) is getattr(git_contracts, name)
    assert device_entries._fetch_remote_json is http_proxy.fetch_remote_json
    assert service._fetch_remote_json is http_proxy.fetch_remote_json


def test_fresh_core_and_dispatcher_import_neither_http_nor_background_services(tmp_path):
    code = '''
import importlib.abc, subprocess, sys, threading
from unittest.mock import patch
class NoHttp(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith('backend.api.'):
            raise AssertionError('Imported HTTP: ' + fullname)
sys.meta_path.insert(0, NoHttp())
before = {t.ident for t in threading.enumerate()}
with patch.object(threading.Thread, 'start', side_effect=AssertionError('Started thread')), patch.object(subprocess, 'Popen', side_effect=AssertionError('Started process')):
    from backend.core.ai import git_reduction_service as service
    from backend.core.jobs.local_handlers import run_git_reduction
    class Context:
        def raise_if_cancelled(self): pass
        def heartbeat(self, **kwargs): pass
    calls = []
    service.run_git_reduction_local_job_payload = lambda **kwargs: calls.append(kwargs) or {'ok': True}
    assert run_git_reduction(Context(), {'run_id': 'synthetic', 'user_id': 7}) == {'ok': True}
    assert calls == [{'run_id': 'synthetic', 'user_id': 7}]
assert {t.ident for t in threading.enumerate()} == before
'''
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "CODEYUN_ENV": "test", "CODEYUN_LOAD_DOTENV": "0",
             "CODEYUN_DATA_DIR": str(tmp_path / "data"),
             "CODEYUN_MACHINE_STATE_DIR": str(tmp_path / "machine"),
             "KQ_DATABASE_PATH": str(tmp_path / "attendance.sqlite3")},
        capture_output=True, text=True, timeout=40,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stdout + result.stderr
