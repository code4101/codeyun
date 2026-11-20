"""Strategy HTTP contracts and application queries use isolated computation/storage."""
import inspect
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.api.routes.stock import eastmoney as api
from backend.core.stock import strategy_service as service


CASES = [
    ("/qlib/hk-connect-momentum-review", "get_hk_connect_momentum_review",
     "compute_hk_connect_momentum_review", "serialize_hk_connect_momentum_review_result",
     "stock.hk-connect-momentum-review-on-demand", {"top_n": 0}, "读取港股通策略复盘失败："),
    ("/qlib/backtest/hk-pool-one-lot-score", "get_hk_pool_one_lot_score_backtest",
     "backtest_hk_pool_one_lot_score", "serialize_qlib_pool_backtest_result",
     "stock.hk-pool-one-lot-backtest", {"score_threshold": 101}, "读取港股池 Qlib 回测失败："),
    ("/qlib/backtest/hk-pool-strategy-search", "get_hk_pool_strategy_search",
     "search_hk_pool_one_lot_score_strategies", "serialize_qlib_strategy_search_result",
     "stock.hk-pool-strategy-search", {"cost_rate": -1}, "搜索港股池策略失败："),
    ("/qlib/backtest/hk-pool-rotation-strategy-search", "get_hk_pool_rotation_strategy_search",
     "search_hk_pool_ranked_rotation_strategies", "serialize_qlib_rotation_strategy_search_result",
     "stock.hk-pool-rotation-strategy-search", {"limit": 0}, "搜索港股池轮动策略失败："),
    ("/qlib/backtest/cross-asset-etf-canary-rotation", "get_cross_asset_etf_canary_rotation_backtest",
     "compute_cross_asset_etf_canary_rotation", "serialize_etf_rotation_backtest_result",
     None, {"hold_days": 0}, "计算跨资产ETF轮动失败："),
]


@pytest.fixture
def isolated_strategy(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(service, "_hk_pool_backtest_cache_path", lambda key: tmp_path / "backtest.json")
    for name in ("_read_hk_pool_backtest_cache", "_read_strategy_search_cache"):
        monkeypatch.setattr(service, name, lambda *args: None)
    for name in ("submit_local_job", "submit_local_job_once", "find_active_local_job_run"):
        monkeypatch.setattr(service, name, lambda *a, **kw: pytest.fail("Unexpected real queue access"))
    for _, _, compute, _, _, _, _ in CASES:
        monkeypatch.setattr(service, compute, lambda **kw: pytest.fail("Unexpected real computation"))
    return tmp_path


@pytest.mark.parametrize("path,name,compute,serialize,job,invalid,error_prefix", CASES)
def test_http_retains_binding_validation_authorization_and_errors(
    monkeypatch, path, name, compute, serialize, job, invalid, error_prefix,
):
    defaults = {key: param.default for key, param in inspect.signature(getattr(service, name)).parameters.items()}
    calls = []
    monkeypatch.setattr(service, name, lambda **kw: calls.append(kw) or {"synthetic": name})
    app = FastAPI()
    app.include_router(api.router)
    dependency = api.router.dependencies[0]
    route = next(item for item in api.router.routes if item.path == path)
    assert dependency in route.dependencies
    assert route.include_in_schema is False
    app.dependency_overrides[dependency.dependency] = lambda: None
    with TestClient(app) as client:
        response = client.get(path)
        assert response.status_code == 200
        assert response.json() == {"synthetic": name}
        assert calls == [defaults]
        assert client.get(path, params=invalid).status_code == 422
        assert len(calls) == 1

        def denied():
            raise HTTPException(403, "synthetic denial")

        app.dependency_overrides[dependency.dependency] = denied
        assert client.get(path).status_code == 403
        assert len(calls) == 1
        app.dependency_overrides[dependency.dependency] = lambda: None

        def failed(**kw):
            raise ValueError("synthetic failure")

        monkeypatch.setattr(service, name, failed)
        response = client.get(path)
        assert response.status_code == 502
        assert response.json() == {"detail": error_prefix + "synthetic failure"}


@pytest.mark.parametrize("path,name,compute,serialize,job,invalid,error_prefix", CASES)
def test_query_executes_provider_with_plain_defaults_and_propagates_errors(
    isolated_strategy, monkeypatch, path, name, compute, serialize, job, invalid, error_prefix,
):
    computed, result = [], object()
    monkeypatch.setattr(service, compute, lambda **kw: computed.append(kw) or result)

    def render(value, **kw):
        assert value is result
        return {"status": "completed", "synthetic": name}

    monkeypatch.setattr(service, serialize, render)
    query = getattr(service, name)
    assert query() == {"status": "completed", "synthetic": name}
    assert len(computed) == 1
    if job == "stock.hk-pool-one-lot-backtest":
        assert computed[0]["score_threshold"] == 84
        assert "detail_limit" not in computed[0]
    if job in {"stock.hk-pool-strategy-search", "stock.hk-pool-rotation-strategy-search"}:
        assert computed[0]["years"] == (2023, 2024, 2025)
        assert computed[0]["candidates"]
    if name in {"get_hk_connect_momentum_review", "get_cross_asset_etf_canary_rotation_backtest"}:
        assert query() == {"status": "completed", "synthetic": name}
        assert len(computed) == 1  # The normal query reuses the existing result snapshot.

    def fail(**kw):
        raise ValueError("synthetic provider failure")

    monkeypatch.setattr(service, compute, fail)
    params = {"refresh": True} if "refresh" in inspect.signature(query).parameters else {}
    with pytest.raises(ValueError, match="synthetic provider failure"):
        query(**params)
    if name in {"get_hk_connect_momentum_review", "get_cross_asset_etf_canary_rotation_backtest"}:
        assert query() == {"status": "completed", "synthetic": name}  # Failed refresh leaves prior result readable.


@pytest.mark.parametrize("path,name,compute,serialize,job,invalid,error_prefix", CASES[:4])
def test_background_query_submits_payload_and_progress_query_does_not_submit(
    isolated_strategy, monkeypatch, path, name, compute, serialize, job, invalid, error_prefix,
):
    submissions = []
    monkeypatch.setattr(service, "find_active_local_job_run", lambda *args: None)
    monkeypatch.setattr(service, "submit_local_job", lambda **kw: submissions.append(kw))
    monkeypatch.setattr(service, "submit_local_job_once", lambda **kw: submissions.append(kw))
    query = getattr(service, name)
    params = {"background": True}
    if "refresh" in inspect.signature(query).parameters:
        params["refresh"] = True
    payload = query(**params)
    assert payload["source"] == "running:0/0"
    assert len(submissions) == 1
    assert submissions[0]["job_type"] == job
    assert submissions[0]["payload"]["cache_key"]
    assert not {"api_key", "token", "base_url"} & submissions[0]["payload"].keys()
    assert query(progress=True)["source"] == "running:0/0"
    assert len(submissions) == 1


def test_backtest_active_job_is_reused(isolated_strategy, monkeypatch):
    monkeypatch.setattr(service, "find_active_local_job_run", lambda job: SimpleNamespace(id="active"))
    payload = service.get_hk_pool_one_lot_score_backtest(background=True, refresh=True)
    assert payload["source"] == "running:0/0"  # Unexpected submit would fail in the fixture.
