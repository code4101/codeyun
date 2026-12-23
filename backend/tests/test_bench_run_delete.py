"""Deleting a Bench run removes every generated copy of its packaged result."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient


def _write_run_tree(root: Path, run_id: str, status: str, **extra: object) -> Path:
    run_dir = root / run_id
    (run_dir / "output").mkdir(parents=True)
    (run_dir / "output" / "index.html").write_text("<html>result</html>", encoding="utf-8")
    (run_dir / "materials").mkdir()
    (run_dir / "materials" / "book.json").write_text("{}", encoding="utf-8")
    (run_dir / "source").mkdir()
    (run_dir / "source" / "book.pdf").write_bytes(b"pdf")
    (run_dir / "logs").mkdir()
    (run_dir / "logs" / "agent.log").write_text("log", encoding="utf-8")
    (run_dir / "checks").mkdir()
    (run_dir / "checks" / "check_output.py").write_text("pass", encoding="utf-8")
    (run_dir / ".claude").mkdir()
    (run_dir / ".claude" / "cache.json").write_text("{}", encoding="utf-8")
    meta = {
        "id": run_id,
        "taskId": "interface-patterns-reader",
        "status": status,
        "startedAt": "2026-12-19T10:00:00+08:00",
        "durationMs": 1000 if status != "running" else 0,
        **extra,
    }
    (run_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return run_dir


def _write_index(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


@pytest.fixture
def bench_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from backend.standard.bench import router, store

    runtime = tmp_path / "runtime"
    public = tmp_path / "public"
    dist = tmp_path / "dist"
    runtime.mkdir()
    public.mkdir()
    dist.mkdir()
    monkeypatch.setattr(router, "runs_root", lambda: runtime)
    monkeypatch.setattr(store, "runs_root", lambda: runtime)
    monkeypatch.setattr(store, "bench_root", lambda: tmp_path / "bench-data")
    monkeypatch.setattr(router, "PUBLIC_RUNS", public)
    monkeypatch.setattr(router, "DIST_RUNS", dist)
    return runtime, public, dist


def test_failed_runtime_run_deletes_directly_with_all_packaged_files(bench_paths) -> None:
    from backend.standard.bench import router

    runtime, _public, _dist = bench_paths
    run_id = "20261219-100000-failed"
    run_dir = _write_run_tree(runtime, run_id, "failed", notes="Harness 未正常结束。")

    result = router.delete_run(run_id)

    assert result["deleted"] == run_id
    assert "runtime" in result["removed"]
    assert not run_dir.exists()


def test_success_run_requires_confirmation_and_cleans_all_copies(bench_paths) -> None:
    from backend.standard.bench import router

    runtime, public, dist = bench_paths
    run_id = "20261219-110000-success"
    survivor = "20261219-090000-keep"
    _write_run_tree(runtime, run_id, "success", check={"passed": True, "output": "PASS"})
    _write_run_tree(public, run_id, "success")
    _write_run_tree(dist, run_id, "success")
    _write_run_tree(public, survivor, "success")
    public_index = public / "index.json"
    dist_index = dist / "index.json"
    rows = [
        {"id": run_id, "status": "success", "startedAt": "2026-12-19T11:00:00+08:00"},
        {"id": survivor, "status": "success", "notes": "x" * 2000},
    ]
    _write_index(public_index, rows)
    _write_index(dist_index, rows)
    (dist / "index.json.gz").write_bytes(gzip.compress(b"stale-index"))
    (dist / "index.json.br").write_bytes(b"stale-brotli")

    with pytest.raises(HTTPException) as error:
        router.delete_run(run_id)
    assert error.value.status_code == 409
    assert (runtime / run_id).exists()
    assert (public / run_id).exists()
    assert (dist / run_id).exists()

    result = router.delete_run(run_id, confirm=True)

    assert result["deleted"] == run_id
    assert not (runtime / run_id).exists()
    assert not (public / run_id).exists()
    assert not (dist / run_id).exists()
    assert (public / survivor).exists()
    assert [row["id"] for row in json.loads(public_index.read_text(encoding="utf-8"))] == [survivor]
    assert [row["id"] for row in json.loads(dist_index.read_text(encoding="utf-8"))] == [survivor]
    if (dist / "index.json.gz").exists():
        assert run_id not in gzip.decompress((dist / "index.json.gz").read_bytes()).decode("utf-8")
    if (dist / "index.json.br").exists():
        assert (dist / "index.json.br").read_bytes() != b"stale-brotli"


def test_failed_published_run_deletes_without_runtime_copy(bench_paths) -> None:
    from backend.standard.bench import router

    _runtime, public, _dist = bench_paths
    run_id = "20261219-120000-published-failed"
    public_dir = _write_run_tree(public, run_id, "failed")
    index = public / "index.json"
    _write_index(index, [
        {"id": run_id, "status": "failed"},
        {"id": "keep", "status": "failed"},
    ])

    result = router.delete_run(run_id)

    assert "public" in result["removed"]
    assert "public-index" in result["removed"]
    assert not public_dir.exists()
    assert [row["id"] for row in json.loads(index.read_text(encoding="utf-8"))] == ["keep"]


def test_delete_rejects_missing_and_unsafe_run_ids(bench_paths) -> None:
    from backend.standard.bench import router

    runtime, _public, _dist = bench_paths
    outside = runtime.parent / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(HTTPException) as missing:
        router.delete_run("missing")
    assert missing.value.status_code == 404

    for run_id in ("../outside", r"..\outside", "nested/run", ".hidden", ""):
        with pytest.raises(HTTPException) as unsafe:
            router.delete_run(run_id)
        assert unsafe.value.status_code in (400, 404)
    assert (outside / "keep.txt").is_file()


def test_running_run_stops_processes_only_after_confirmation(bench_paths, monkeypatch) -> None:
    from backend.standard.bench import router

    runtime, _public, _dist = bench_paths
    run_id = "20261219-130000-running"
    run_dir = _write_run_tree(runtime, run_id, "running", workerPid=12345)
    calls: list[str] = []
    monkeypatch.setattr(router, "run_process_alive", lambda _meta: True)
    monkeypatch.setattr(router, "stop_run_processes",
                        lambda target, _meta: calls.append(target.name) or (True, []))

    with pytest.raises(HTTPException) as error:
        router.delete_run(run_id)
    assert error.value.status_code == 409
    assert calls == []
    assert run_dir.exists()

    router.delete_run(run_id, confirm=True)
    assert calls == [run_id]
    assert not run_dir.exists()


def test_live_process_stop_failure_keeps_run_files(bench_paths, monkeypatch) -> None:
    from backend.standard.bench import router

    runtime, _public, _dist = bench_paths
    run_id = "20261219-140000-running"
    run_dir = _write_run_tree(runtime, run_id, "running", workerPid=54321)
    monkeypatch.setattr(router, "run_process_alive", lambda _meta: True)
    monkeypatch.setattr(router, "stop_run_processes", lambda _target, _meta: (False, [54321]))

    with pytest.raises(HTTPException) as error:
        router.delete_run(run_id, confirm=True)
    assert error.value.status_code == 409
    assert "54321" in str(error.value.detail)
    assert run_dir.exists()


def test_delete_run_route_exposes_confirmation_query(bench_paths) -> None:
    from backend.standard.bench import router

    runtime, _public, _dist = bench_paths
    success_id = "20261219-150000-route-success"
    failed_id = "20261219-150001-route-failed"
    _write_run_tree(runtime, success_id, "success")
    _write_run_tree(runtime, failed_id, "failed", notes="Harness 未正常结束。")
    app = FastAPI()
    app.include_router(router.router, prefix="/api/bench")
    client = TestClient(app)

    refused = client.delete(f"/api/bench/runs/{success_id}")
    assert refused.status_code == 409

    confirmed = client.delete(f"/api/bench/runs/{success_id}", params={"confirm": "true"})
    assert confirmed.status_code == 200
    assert confirmed.json()["deleted"] == success_id

    direct = client.delete(f"/api/bench/runs/{failed_id}")
    assert direct.status_code == 200
    assert direct.json()["deleted"] == failed_id
