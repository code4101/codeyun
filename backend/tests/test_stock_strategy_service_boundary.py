"""Strategy orchestration uses temporary snapshots and synthetic compute/queue providers."""
from __future__ import annotations

from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from backend.core.stock import strategy_service as service
from backend.core.stock.qlib_screening import (
    QlibRotationStrategyCandidate,
    QlibStrategyCandidate,
    QlibStrategySearchResult,
)


class Context:
    def __init__(self, job_type, *, cancelled=False):
        self.job_type = job_type
        self.cancelled = cancelled
        self.progress = []
        self.cancel_checks = 0

    def raise_if_cancelled(self):
        self.cancel_checks += 1
        if self.cancelled:
            raise RuntimeError("synthetic cancellation")

    def heartbeat(self, **kwargs):
        self.progress.append(kwargs)


@pytest.fixture(autouse=True)
def isolated_providers(monkeypatch, tmp_path, request):
    if request.node.name == "test_legacy_helpers_share_the_single_core_owner":
        return
    def forbidden(*args, **kwargs):
        pytest.fail("Inject a synthetic compute/queue provider before invoking it")

    for name in (
        "backtest_hk_pool_one_lot_score", "search_hk_pool_one_lot_score_strategies",
        "search_hk_pool_ranked_rotation_strategies", "compute_hk_connect_momentum_review",
        "compute_cross_asset_etf_canary_rotation", "submit_local_job", "submit_local_job_once",
        "find_active_local_job_run",
    ):
        monkeypatch.setattr(service, name, forbidden)
    monkeypatch.setattr(service, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    paths = {}
    for key, name in (
        ("backtest", "_hk_pool_backtest_cache_paths"),
        ("search", "_strategy_search_cache_paths"),
        ("rotation", "_rotation_strategy_search_cache_paths"),
        ("momentum", "_hk_connect_momentum_review_cache_paths"),
        ("etf", "_etf_canary_rotation_cache_paths"),
    ):
        paths[key] = (tmp_path / f"{key}.json", tmp_path / f"{key}-progress.json")
        monkeypatch.setattr(service, name, lambda *args, pair=paths[key]: pair)
    return paths


def _candidate(kind):
    if kind == "rotation":
        return QlibRotationStrategyCandidate(
            key="synthetic", name="synthetic", score_profile="balanced", rank_metric="score",
            market_filter="none", score_threshold=0, min_amount=0, top_n=1,
            rebalance="monthly", cost_rate=0,
        )
    return QlibStrategyCandidate(
        key="synthetic", name="synthetic", score_threshold=0, score_profile="balanced",
        take_profit_percent=0, stop_loss_percent=0, max_holding_days=0, cost_rate=0,
    )


@pytest.mark.parametrize("kind,job_type,compute", [
    ("search", "stock.hk-pool-strategy-search", "search_hk_pool_one_lot_score_strategies"),
    ("rotation", "stock.hk-pool-rotation-strategy-search", "search_hk_pool_ranked_rotation_strategies"),
    ("momentum", "stock.hk-connect-momentum-review-on-demand", "compute_hk_connect_momentum_review"),
])
def test_dispatcher_success_failure_progress_and_recovery(
    kind, job_type, compute, isolated_providers, monkeypatch,
):
    from backend.core.jobs.local_handlers import run_stock_strategy_job

    cache, progress = isolated_providers[kind]
    cache_key = {"synthetic": kind}
    payload = {"cache_key": cache_key, "years": [2025], "limit": 1,
               "candidates": [asdict(_candidate(kind))], "require_beat_benchmark": False}
    result = (QlibStrategySearchResult(
        pool="hk_pool", source="synthetic", years=(2025,), limit=1, benchmark_name="synthetic",
        items=(), done_count=1, candidate_count=1, status="done",
    ) if kind == "search" else {"status": "done", "done_count": 1,
                               "candidate_count": 1, "signal_date": "2026-01-02"})
    if kind == "rotation":
        monkeypatch.setattr(service, "serialize_qlib_rotation_strategy_search_result", dict)
    elif kind == "momentum":
        monkeypatch.setattr(service, "serialize_hk_connect_momentum_review_result", dict)
    calls = []

    def compute_success(**kwargs):
        calls.append(kwargs)
        if kind != "momentum":
            assert kwargs["years"] == (2025,)
            assert kwargs["candidates"] == (_candidate(kind),)
        kwargs["progress_callback"](result)
        return result

    # The qlib provider owns the search's final cache; the service owns progress.
    cache.write_text(json.dumps({"cache_key": cache_key, "source": "prior-success"}), encoding="utf-8")
    monkeypatch.setattr(service, compute, compute_success)
    context = Context(job_type)
    assert run_stock_strategy_job(context, payload)["status"] == "done"
    assert context.cancel_checks == 1 and context.progress
    assert json.loads(progress.read_text(encoding="utf-8"))["status"] == "done"
    successful_cache = cache.read_bytes()

    def compute_failure(**kwargs):
        kwargs["progress_callback"](result)
        raise ValueError("synthetic compute failure")

    monkeypatch.setattr(service, compute, compute_failure)
    with pytest.raises(ValueError, match="synthetic compute failure"):
        run_stock_strategy_job(Context(job_type), payload)
    failure = json.loads(progress.read_text(encoding="utf-8"))
    assert failure["status"] == "error" and failure["error"] == "synthetic compute failure"
    assert cache.read_bytes() == successful_cache

    monkeypatch.setattr(service, compute, compute_success)
    assert run_stock_strategy_job(Context(job_type), payload)["status"] == "done"
    assert json.loads(progress.read_text(encoding="utf-8"))["status"] == "done"
    assert len(calls) == 2


@pytest.mark.parametrize("job_type", [
    "stock.hk-pool-strategy-search", "stock.hk-pool-rotation-strategy-search",
    "stock.hk-connect-momentum-review-on-demand",
])
def test_dispatcher_honors_cancellation_before_calculation(job_type, isolated_providers):
    from backend.core.jobs.local_handlers import run_stock_strategy_job

    with pytest.raises(RuntimeError, match="synthetic cancellation"):
        run_stock_strategy_job(Context(job_type, cancelled=True), {})
    assert not any(path.exists() for pair in isolated_providers.values() for path in pair)


def test_backtest_dispatcher_preserves_zero_values_progress_and_recovery(isolated_providers, monkeypatch):
    from backend.core.jobs.local_handlers import run_hk_pool_backtest

    cache, progress = isolated_providers["backtest"]
    cache.write_text("prior-success", encoding="utf-8")
    result = SimpleNamespace(target_count=3, tested_count=2, skipped_count=1, source="synthetic")
    payload = {"cache_key": {"synthetic": True}, "score_threshold": 0,
               "take_profit_percent": 0, "cost_rate": 0, "force_liquidate_end": False}
    written = []
    monkeypatch.setattr(service, "_write_hk_pool_backtest_cache",
                        lambda path, key, value: written.append((path, key, value)))

    def success(**kwargs):
        assert kwargs["score_threshold"] == 0 and kwargs["cost_rate"] == 0
        assert kwargs["force_liquidate_end"] is False
        kwargs["progress_callback"](result)
        return result

    monkeypatch.setattr(service, "backtest_hk_pool_one_lot_score", success)
    context = Context("stock.hk-pool-one-lot-backtest")
    assert run_hk_pool_backtest(context, payload) == {
        "target_count": 3, "tested_count": 2, "skipped_count": 1, "source": "synthetic",
    }
    assert context.progress[-1]["message"] == "港股池回测 2/3"
    assert written == [(progress, payload["cache_key"], result)]

    def failure(**kwargs):
        kwargs["progress_callback"](result)
        raise ValueError("synthetic backtest failure")

    monkeypatch.setattr(service, "backtest_hk_pool_one_lot_score", failure)
    with pytest.raises(ValueError, match="synthetic backtest failure"):
        run_hk_pool_backtest(Context(context.job_type), payload)
    assert cache.read_text(encoding="utf-8") == "prior-success"
    monkeypatch.setattr(service, "backtest_hk_pool_one_lot_score", success)
    assert run_hk_pool_backtest(Context(context.job_type), payload)["tested_count"] == 2


def test_scheduler_runs_core_snapshot_and_retains_snapshot_after_failure(isolated_providers, monkeypatch):
    from backend.core.jobs.scheduler import _run_hk_connect_momentum_review_job

    result = {"status": "done", "signal_date": "2026-01-02", "action": "wait", "selected": []}
    calls = []
    monkeypatch.setattr(service, "serialize_hk_connect_momentum_review_result", dict)
    monkeypatch.setattr(service, "compute_hk_connect_momentum_review",
                        lambda **kwargs: calls.append(kwargs) or result)
    assert _run_hk_connect_momentum_review_job() == result
    assert calls[0]["refresh"] is True and calls[0]["capital"] == 100000
    paths = isolated_providers["momentum"]
    before = [path.read_bytes() for path in paths]

    def failure(**kwargs):
        raise ValueError("synthetic scheduled failure")

    monkeypatch.setattr(service, "compute_hk_connect_momentum_review", failure)
    with pytest.raises(ValueError, match="synthetic scheduled failure"):
        _run_hk_connect_momentum_review_job()
    assert [path.read_bytes() for path in paths] == before
    monkeypatch.setattr(service, "compute_hk_connect_momentum_review", lambda **kwargs: result)
    assert _run_hk_connect_momentum_review_job() == result


def test_etf_snapshot_and_query_share_cache_owner(isolated_providers, monkeypatch):
    payload = {"status": "done", "source": "synthetic-etf"}
    monkeypatch.setattr(service, "compute_cross_asset_etf_canary_rotation", lambda **kwargs: payload)
    monkeypatch.setattr(service, "serialize_etf_rotation_backtest_result", dict)
    assert service.run_cross_asset_etf_canary_rotation_snapshot_job() == payload

    def forbidden(**kwargs):
        pytest.fail("Cached query must not recompute")

    monkeypatch.setattr(service, "compute_cross_asset_etf_canary_rotation", forbidden)
    assert service.get_cross_asset_etf_canary_rotation_backtest() == payload
    assert service.get_cross_asset_etf_canary_rotation_backtest(progress=True) == payload


@pytest.mark.parametrize("query,kwargs,job_type,dedup_prefix", [
    ("get_hk_pool_strategy_search", {"years": "2025", "score_thresholds": "0",
      "take_profit_percents": "0", "stop_loss_percents": "0", "max_holding_days": "0",
      "score_profiles": "balanced"}, "stock.hk-pool-strategy-search", "hk-pool-strategy:"),
    ("get_hk_pool_rotation_strategy_search", {"years": "2025", "score_thresholds": "0",
      "score_profiles": "balanced", "rank_metrics": "score", "market_filters": "none",
      "min_amounts": "0", "top_n_values": "1", "rebalances": "monthly"},
     "stock.hk-pool-rotation-strategy-search", "hk-pool-rotation:"),
    ("get_hk_connect_momentum_review", {"refresh": True},
     "stock.hk-connect-momentum-review-on-demand", "hk-connect-momentum:"),
])
def test_background_queries_delegate_stable_dedup_to_runtime(query, kwargs, job_type, dedup_prefix, monkeypatch):
    submitted = []
    monkeypatch.setattr(service, "submit_local_job_once",
                        lambda **values: (submitted.append(values) or SimpleNamespace(id="synthetic"), False))
    function = getattr(service, query)
    assert function(background=True, **kwargs)["status"] == "running"
    assert function(background=True, **kwargs)["status"] == "running"
    assert len(submitted) == 2 and submitted[0] == submitted[1]
    assert submitted[0]["job_type"] == job_type
    assert submitted[0]["dedup_key"].startswith(dedup_prefix)
    assert json.loads(json.dumps(submitted[0]["payload"])) == submitted[0]["payload"]


def test_backtest_reuses_active_job_before_submission(monkeypatch):
    submitted = []
    monkeypatch.setattr(service, "find_active_local_job_run", lambda kind: SimpleNamespace(id="active"))
    monkeypatch.setattr(service, "submit_local_job", lambda **values: submitted.append(values))
    assert service.get_hk_pool_one_lot_score_backtest(refresh=True, background=True)["source"] == "running:0/0"
    assert not submitted
    monkeypatch.setattr(service, "find_active_local_job_run", lambda kind: None)
    service.get_hk_pool_one_lot_score_backtest(refresh=True, background=True)
    assert len(submitted) == 1 and submitted[0]["job_type"] == "stock.hk-pool-one-lot-backtest"


def test_legacy_helpers_share_the_single_core_owner():
    from backend.api.routes.stock import eastmoney as api

    names = (
        "_hk_pool_backtest_cache_key", "_hk_pool_backtest_cache_paths", "_start_hk_pool_backtest_job",
        "run_hk_pool_backtest_local_job_payload", "_parse_int_list", "_parse_float_list",
        "_strategy_search_cache_paths", "_rotation_strategy_search_cache_key", "_rotation_strategy_search_cache_paths",
        "_hk_connect_momentum_review_cache_key", "_hk_connect_momentum_review_cache_paths",
        "_etf_canary_rotation_cache_key", "_etf_canary_rotation_cache_paths",
        "_read_rotation_strategy_search_snapshot", "_write_rotation_strategy_search_snapshot",
        "_read_dict_snapshot", "_write_dict_snapshot", "_start_strategy_search_job",
        "_start_rotation_strategy_search_job", "_start_hk_connect_momentum_review_job",
        "run_hk_pool_strategy_search_local_job", "run_hk_pool_rotation_strategy_search_local_job",
        "run_hk_connect_momentum_review_local_job", "run_hk_connect_momentum_review_snapshot_job",
        "run_cross_asset_etf_canary_rotation_snapshot_job",
    )
    for name in names:
        assert getattr(api, name) is getattr(service, name), name


def test_core_import_and_dispatch_do_not_load_http_or_start_background_services(tmp_path):
    code = '''
import importlib.abc, subprocess, sys, threading
from unittest.mock import patch
class NoHttp(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith('backend.api.'):
            raise AssertionError('Imported HTTP: ' + fullname)
sys.meta_path.insert(0, NoHttp())
with patch.object(threading.Thread, 'start', side_effect=AssertionError('Started thread')), patch.object(subprocess, 'Popen', side_effect=AssertionError('Started process')):
    from backend.core.stock import strategy_service as service
    from backend.core.jobs.local_handlers import run_stock_strategy_job, run_hk_pool_backtest
    from backend.core.jobs.scheduler import _run_hk_connect_momentum_review_job
    class Context:
        def raise_if_cancelled(self): pass
        def heartbeat(self, **kwargs): pass
    context = Context()
    for job_type, name in (
        ('stock.hk-pool-strategy-search', 'run_hk_pool_strategy_search_local_job'),
        ('stock.hk-pool-rotation-strategy-search', 'run_hk_pool_rotation_strategy_search_local_job'),
        ('stock.hk-connect-momentum-review-on-demand', 'run_hk_connect_momentum_review_local_job'),
    ):
        context.job_type = job_type
        setattr(service, name, lambda context, payload: payload)
        assert run_stock_strategy_job(context, {'synthetic': True}) == {'synthetic': True}
    service.run_hk_pool_backtest_local_job_payload = lambda payload, **kwargs: payload
    assert run_hk_pool_backtest(context, {'synthetic': True}) == {'synthetic': True}
    service.run_hk_connect_momentum_review_snapshot_job = lambda: {'synthetic': True}
    assert _run_hk_connect_momentum_review_job() == {'synthetic': True}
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
