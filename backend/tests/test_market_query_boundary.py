"""Market queries share their provider across HTTP and scheduled execution."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes.stock import eastmoney
from backend.core.stock import market_queries


@pytest.mark.parametrize("path,name,defaults", [
    ("/market-history/akshare", "get_akshare_market_history", {
        "market": "SZ", "symbol": "159278", "name": "机器人PH",
        "period": "daily", "start_date": "2025-08-12", "end_date": None,
        "adjust": "", "refresh": False,
    }),
    ("/market-intraday/akshare", "get_akshare_market_intraday", {
        "market": "SZ", "symbol": "159278", "name": "机器人PH",
        "trade_date": None, "period": "1", "day_count": 1, "refresh": False,
    }),
])
def test_http_keeps_query_binding_and_delegates_to_core(monkeypatch, path, name, defaults):
    calls = []
    monkeypatch.setattr(market_queries, name, lambda **kw: calls.append(kw) or {"provider": "test"})
    app = FastAPI()
    app.include_router(eastmoney.router)
    dependency = eastmoney.router.dependencies[0]
    route = next(route for route in eastmoney.router.routes if route.path == path)
    assert dependency in route.dependencies
    app.dependency_overrides[dependency.dependency] = lambda: None
    with TestClient(app) as client:
        response = client.get(path)
        assert response.status_code == 200
        assert response.json() == {"provider": "test"}
        assert calls == [defaults]
        assert client.get(path, params={"symbol": ""}).status_code == 422
        assert len(calls) == 1
        if "day_count" in defaults:
            assert client.get(path, params={"day_count": 6}).status_code == 422
            assert len(calls) == 1


def test_legacy_helpers_are_the_core_provider():
    for name in (
        "cache_akshare_history", "read_cached_akshare_history",
        "persist_akshare_intraday", "read_persisted_akshare_intraday",
        "run_market_intraday_persist_snapshot_job", "_float_or_none",
    ):
        assert getattr(eastmoney, name) is getattr(market_queries, name)


def test_scheduler_uses_core_without_loading_http_or_starting_services(tmp_path):
    code = '''
import importlib.abc, sys, threading, subprocess
from unittest.mock import patch
class NoHttp(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith('backend.api.'):
            raise AssertionError('Core imported HTTP: ' + fullname)
sys.meta_path.insert(0, NoHttp())
before = {t.ident for t in threading.enumerate()}
with patch.object(threading.Thread, 'start', side_effect=AssertionError('Started thread')), patch.object(subprocess, 'Popen', side_effect=AssertionError('Started process')):
    from backend.core.stock import market_queries
    from backend.core.jobs import scheduler
    calls = []
    market_queries.run_market_intraday_persist_snapshot_job = lambda: calls.append(1) or {'persisted': 0, 'failed': 0}
    assert scheduler._run_market_intraday_persist_job() == {'persisted': 0, 'failed': 0}
    assert calls == [1]
assert {t.ident for t in threading.enumerate()} == before
'''
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "CODEYUN_ENV": "test", "CODEYUN_LOAD_DOTENV": "0",
             "CODEYUN_DATA_DIR": str(tmp_path / "data"),
             "CODEYUN_MACHINE_STATE_DIR": str(tmp_path / "machine"),
             "KQ_DATABASE_PATH": str(tmp_path / "attendance.sqlite3")},
        capture_output=True, text=True, timeout=40,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stdout + result.stderr
