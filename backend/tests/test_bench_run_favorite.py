"""Bench run favorites persist beside run state and apply to published records."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient


def _write_run(root: Path, run_id: str, status: str, **extra: object) -> Path:
    run_dir = root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "id": run_id,
        "taskId": "interface-patterns-reader",
        "status": status,
        "startedAt": "2026-12-19T10:00:00+08:00",
        "durationMs": 1000,
        **extra,
    }
    (run_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return run_dir


@pytest.fixture
def bench_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from backend.standard.bench import router, store

    data = tmp_path / "data"
    runtime = tmp_path / "runtime"
    public = tmp_path / "public"
    dist = tmp_path / "dist"
    for path in (data, runtime, public, dist):
        path.mkdir()
    monkeypatch.setattr(store, "bench_root", lambda: data)
    monkeypatch.setattr(store, "runs_root", lambda: runtime)
    monkeypatch.setattr(router, "runs_root", lambda: runtime)
    monkeypatch.setattr(router, "PUBLIC_RUNS", public)
    monkeypatch.setattr(router, "DIST_RUNS", dist)
    monkeypatch.setattr(router, "build_catalog", lambda: {"harnesses": []})
    app = FastAPI()
    app.include_router(router.router, prefix="/api/bench")
    return router, store, runtime, public, data, TestClient(app)


def test_favorite_state_persists_for_runtime_and_published_runs(bench_env) -> None:
    _router, _store, runtime, public, data, client = bench_env
    runtime_id = "20261219-100000-runtime"
    published_id = "20261219-110000-published"
    _write_run(runtime, runtime_id, "success")
    (public / "index.json").write_text(json.dumps([{
        "id": published_id,
        "taskId": "interface-patterns-reader",
        "status": "success",
        "startedAt": "2026-12-19T11:00:00+08:00",
    }]), encoding="utf-8")

    listed = client.get("/api/bench/runs").json()
    assert {row["id"]: row["favorite"] for row in listed} == {runtime_id: False, published_id: False}

    for run_id in (runtime_id, published_id):
        updated = client.put(f"/api/bench/runs/{run_id}/favorite", json={"favorite": True})
        assert updated.status_code == 200
        assert updated.json() == {"id": run_id, "favorite": True}

    listed = client.get("/api/bench/runs").json()
    assert {row["id"]: row["favorite"] for row in listed} == {runtime_id: True, published_id: True}
    saved = json.loads((data / "favorites.json").read_text(encoding="utf-8"))
    assert saved == sorted([runtime_id, published_id])

    cleared = client.put(f"/api/bench/runs/{runtime_id}/favorite", json={"favorite": False})
    assert cleared.json() == {"id": runtime_id, "favorite": False}
    listed = {row["id"]: row["favorite"] for row in client.get("/api/bench/runs").json()}
    assert listed == {runtime_id: False, published_id: True}


def test_favorite_rejects_missing_invalid_and_malformed_requests(bench_env) -> None:
    router, _store, runtime, _public, _data, client = bench_env
    run_id = "20261219-120000-valid"
    _write_run(runtime, run_id, "success")

    missing = client.put("/api/bench/runs/missing/favorite", json={"favorite": True})
    assert missing.status_code == 404

    malformed = client.put(f"/api/bench/runs/{run_id}/favorite", json={"favorite": "yes"})
    assert malformed.status_code == 400

    with pytest.raises(HTTPException) as unsafe:
        router.update_run_favorite("../outside", {"favorite": True})
    assert unsafe.value.status_code == 404


def test_delete_run_removes_its_favorite_marker(bench_env) -> None:
    _router, _store, runtime, _public, data, client = bench_env
    run_id = "20261219-130000-failed"
    _write_run(runtime, run_id, "failed", notes="Harness 未正常结束。")

    assert client.put(f"/api/bench/runs/{run_id}/favorite", json={"favorite": True}).status_code == 200
    deleted = client.delete(f"/api/bench/runs/{run_id}")
    assert deleted.status_code == 200
    assert "favorite" in deleted.json()["removed"]
    favorites = json.loads((data / "favorites.json").read_text(encoding="utf-8"))
    assert run_id not in favorites

