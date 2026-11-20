"""Calculator state and quotes use temporary storage and synthetic providers only."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
from threading import Event
from types import SimpleNamespace

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from backend.core.stock import calculator_service as service
from backend.core.stock import market_data
from backend.models import AppSetting, EastmoneyTradeRecord


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    AppSetting.__table__.create(engine)
    EastmoneyTradeRecord.__table__.create(engine)
    try:
        with Session(engine) as value:
            yield value
    finally:
        engine.dispose()


@pytest.fixture
def quotes(monkeypatch, tmp_path):
    monkeypatch.setattr(market_data, "get_market_data_db_path", lambda: tmp_path / "quotes.sqlite")
    def forbidden(target):
        pytest.fail("Inject a quote provider before invoking synchronization")
    monkeypatch.setattr(service, "_fetch_eastmoney_calculator_quote", forbidden)
    return [dict(service.EASTMONEY_CALCULATOR_TARGETS[-1])]


def _workspace(item_id="synthetic", market="HK", symbol="01810"):
    return service.EastmoneyCalculatorWorkspaceRequest(items=[service.EastmoneyCalculatorPayload(
        id=item_id, market=market, symbol=symbol, name="synthetic", base_price="20.00",
    )])


def _quote(target, *, fetched_at=1000.0, price=20.0, error=""):
    return market_data.MarketQuoteItem(
        provider="eastmoney", market=target["market"], symbol=target["symbol"],
        provider_code=target["symbol"], name=target["name"], price=price,
        fetched_at=fetched_at, error=error,
    )


def test_workspace_and_trade_history_are_scoped_to_the_requested_user(session):
    first, second = SimpleNamespace(id=7), SimpleNamespace(id=8)
    session.add_all([
        EastmoneyTradeRecord(user_id=7, source_key="synthetic-a", market="HK",
                             security_code="01810", direction="卖出", quantity="10", price="22",
                             trade_date="2026-01-01", trade_time="12:00:00"),
        EastmoneyTradeRecord(user_id=8, source_key="synthetic-b", market="HK",
                             security_code="01810", direction="买入", quantity="99", price="33",
                             trade_date="2026-01-02", trade_time="13:00:00"),
    ])
    session.commit()
    service.save_eastmoney_calculator_workspace(_workspace("first"), session=session, current_user=first)
    service.save_eastmoney_calculator_workspace(_workspace("second"), session=session, current_user=second)
    a = service.get_eastmoney_calculator_workspace(session=session, current_user=first)
    b = service.get_eastmoney_calculator_workspace(session=session, current_user=second)
    assert [item["id"] for item in a["items"]] == ["first"]
    assert [item["id"] for item in b["items"]] == ["second"]
    assert [item["quantity"] for item in a["history_by_target"]["HK.01810"]] == ["-10"]
    assert [item["quantity"] for item in b["history_by_target"]["HK.01810"]] == ["99"]
    assert session.get(AppSetting, "user:7:eastmoney.calculator_workspace").value["items"][0]["id"] == "first"
    assert session.get(AppSetting, "user:8:eastmoney.calculator_workspace").value["items"][0]["id"] == "second"


def test_empty_workspace_does_not_open_quote_database(session, monkeypatch):
    monkeypatch.setattr(service, "connect_market_data_db", lambda: pytest.fail("Empty workspace opened quote DB"))
    result = service.sync_eastmoney_calculator_market_quotes(session=session, current_user=SimpleNamespace(id=7))
    assert result["target_count"] == 0 and result["items"] == []


def test_quote_cache_expires_at_original_ttl(quotes, monkeypatch):
    clock, fetched = [1000.0], []
    monkeypatch.setattr(service, "time", SimpleNamespace(time=lambda: clock[0]))
    monkeypatch.setattr(service, "_fetch_eastmoney_calculator_quote",
                        lambda target: fetched.append(dict(target)) or _quote(target, fetched_at=clock[0]))
    assert service._sync_eastmoney_calculator_quotes(quotes)["downloaded_count"] == 1
    clock[0] += 59
    assert service._sync_eastmoney_calculator_quotes(quotes)["cache_hit_count"] == 1
    assert len(fetched) == 1
    clock[0] += 1
    assert service._sync_eastmoney_calculator_quotes(quotes)["downloaded_count"] == 1
    assert len(fetched) == 2


@pytest.mark.parametrize("has_previous_quote", [False, True])
def test_failed_quote_keeps_previous_success_and_later_request_can_recover(quotes, monkeypatch, has_previous_quote):
    clock = [1000.0]
    monkeypatch.setattr(service, "time", SimpleNamespace(time=lambda: clock[0]))
    if has_previous_quote:
        monkeypatch.setattr(service, "_fetch_eastmoney_calculator_quote",
                            lambda target: _quote(target, fetched_at=clock[0], price=20.0))
        assert service._sync_eastmoney_calculator_quotes(quotes)["downloaded_count"] == 1
        clock[0] += 60
    monkeypatch.setattr(service, "_fetch_eastmoney_calculator_quote",
                        lambda target: _quote(target, fetched_at=clock[0], price=None, error="synthetic failure"))
    failed = service._sync_eastmoney_calculator_quotes(quotes)
    assert failed["error_count"] == 1 and failed["downloaded_count"] == 0
    if has_previous_quote:
        assert failed["items"][0]["price"] == 20.0
        assert failed["items"][0]["fetched_at"] == 1000.0
    else:
        assert failed["items"] == []
    monkeypatch.setattr(service, "_fetch_eastmoney_calculator_quote",
                        lambda target: _quote(target, fetched_at=clock[0], price=21.0))
    # market_data intentionally excludes failures from the persistent cache.
    recovered = service._sync_eastmoney_calculator_quotes(quotes)
    assert recovered["downloaded_count"] == 1 and recovered["error_count"] == 0
    assert recovered["items"][0]["price"] == 21.0


def test_unexpected_fetch_exception_releases_lock_for_later_request(quotes, monkeypatch):
    monkeypatch.setattr(service, "time", SimpleNamespace(time=lambda: 1000.0))
    def failed(target):
        raise RuntimeError("synthetic unexpected failure")
    monkeypatch.setattr(service, "_fetch_eastmoney_calculator_quote", failed)
    with pytest.raises(RuntimeError, match="synthetic unexpected failure"):
        service._sync_eastmoney_calculator_quotes(quotes)
    monkeypatch.setattr(service, "_fetch_eastmoney_calculator_quote", _quote)
    assert service._sync_eastmoney_calculator_quotes(quotes)["downloaded_count"] == 1


def test_shared_lock_allows_inflight_completion_and_prevents_duplicate_fetch(quotes, monkeypatch):
    entered, release, second_started = Event(), Event(), Event()
    fetched = []
    monkeypatch.setattr(service, "time", SimpleNamespace(time=lambda: 1000.0))
    def fetch(target):
        fetched.append(dict(target))
        entered.set()
        assert release.wait(5), "Timed out waiting for the test to release the synthetic provider"
        return _quote(target)
    monkeypatch.setattr(service, "_fetch_eastmoney_calculator_quote", fetch)
    def second_request():
        second_started.set()
        return service._sync_eastmoney_calculator_quotes(quotes)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(service._sync_eastmoney_calculator_quotes, quotes)
        try:
            assert entered.wait(5)
            second = executor.submit(second_request)
            assert second_started.wait(5)
            assert not first.done() and not second.done()
        finally:
            release.set()
        assert first.result(timeout=5)["downloaded_count"] == 1
        assert second.result(timeout=5)["cache_hit_count"] == 1
    assert len(fetched) == 1


def test_legacy_exports_share_types_helpers_constants_and_lock():
    from backend.api.routes.stock import eastmoney as api
    for name in (
        "EastmoneyCalculatorTradePayload", "EastmoneyCalculatorPayload", "EastmoneyCalculatorWorkspaceRequest",
        "EASTMONEY_CALCULATOR_TARGETS", "EASTMONEY_QUOTE_FIELDS", "EASTMONEY_CALCULATOR_QUOTE_PROVIDER",
        "EASTMONEY_CALCULATOR_QUOTE_TTL_SECONDS", "_calculator_quote_sync_lock", "_eastmoney_quote_secid",
        "_fetch_eastmoney_calculator_quote", "_calculator_quote_targets", "_read_calculator_quote_rows",
        "_sync_eastmoney_calculator_quotes", "_calculator_workspace_setting_key", "_signed_trade_quantity",
        "_calculator_history_by_target", "_calculator_workspace_response", "_dedupe_calculator_item_trades",
    ):
        assert getattr(api, name) is getattr(service, name), name


def test_core_import_does_not_load_http_or_start_background_services(tmp_path):
    script = '''
import importlib.abc, subprocess, sys, threading
from unittest.mock import patch
class NoHttp(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith('backend.api.'):
            raise AssertionError('Core imported HTTP: ' + fullname)
sys.meta_path.insert(0, NoHttp())
with patch.object(threading.Thread, 'start', side_effect=AssertionError('Started thread')), patch.object(subprocess, 'Popen', side_effect=AssertionError('Started process')):
    from backend.core.stock import calculator_service as service
    assert callable(service.get_eastmoney_calculator_workspace)
    assert callable(service.save_eastmoney_calculator_workspace)
    assert callable(service.sync_eastmoney_calculator_market_quotes)
'''
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "CODEYUN_ENV": "test", "CODEYUN_LOAD_DOTENV": "0",
             "CODEYUN_DATA_DIR": str(tmp_path / "data"), "CODEYUN_MACHINE_STATE_DIR": str(tmp_path / "machine"),
             "KQ_DATABASE_PATH": str(tmp_path / "attendance.sqlite3")},
        capture_output=True, text=True, timeout=40,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stdout + result.stderr
