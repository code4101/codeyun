"""股票研究应用服务：查询、后台提交、执行与结果/进度快照。

HTTP 只负责参数校验、权限和异常响应；Local Job 与 Scheduler 直接调用本模块。
计算和模型缓存仍由 qlib_screening / etf_rotation 提供，任务去重、资源互斥及
执行生命周期仍由 Local Job 持有。本模块不创建线程、调度器或第二份常驻缓存。
快照沿用 stock/qlib 的原路径与键；保留既有进度/失败写入顺序和同步回退语义。
公共查询使用普通 Python 参数并向调用方传播计算异常；旧 API helper 仅重导出。
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict
from pathlib import Path
from backend.core.settings import get_settings
from backend.core.jobs.local_runtime import find_active_local_job_run, submit_local_job, submit_local_job_once
from backend.core.stock import (
    backtest_hk_pool_one_lot_score,
    build_qlib_rotation_strategy_candidates,
    build_qlib_strategy_candidates,
    compute_cross_asset_etf_canary_rotation,
    compute_hk_connect_momentum_review,
    serialize_etf_rotation_backtest_result,
    serialize_qlib_pool_backtest_result,
    serialize_qlib_rotation_strategy_search_result,
    serialize_hk_connect_momentum_review_result,
    serialize_qlib_strategy_search_result,
    search_hk_pool_ranked_rotation_strategies,
    search_hk_pool_one_lot_score_strategies,
)
from backend.core.stock.qlib_screening import QlibRotationStrategyCandidate, QlibStrategyCandidate
from backend.core.stock.qlib_screening import (
    _read_hk_pool_backtest_cache,
    _hk_pool_backtest_cache_path,
    _read_strategy_search_cache,
    _strategy_search_cache_key,
    _write_hk_pool_backtest_cache,
    _write_strategy_search_cache,
)


def _hk_pool_backtest_cache_key(
    *,
    limit: int | None,
    start_date: str,
    end_date: str | None,
    score_threshold: int,
    score_profile: str,
    take_profit_percent: float,
    stop_loss_percent: float,
    max_holding_days: int,
    cost_rate: float,
    force_liquidate_end: bool,
) -> dict:
    return {
        "start_date": start_date,
        "end_date": end_date or dt.date.today().isoformat(),
        "score_threshold": int(score_threshold),
        "score_profile": score_profile,
        "take_profit_percent": float(take_profit_percent),
        "stop_loss_percent": float(stop_loss_percent),
        "max_holding_days": max(0, int(max_holding_days)),
        "cost_rate": float(cost_rate),
        "force_liquidate_end": bool(force_liquidate_end),
        "limit": limit,
    }


def _hk_pool_backtest_cache_paths(cache_key: dict):
    base_path = get_settings().data_dir / "stock" / "qlib"
    return (
        _hk_pool_backtest_cache_path(cache_key),
        base_path / "hk_pool_backtest_one_lot_score_progress.json",
    )


def _start_hk_pool_backtest_job(
    *,
    job_key: str,
    cache_key: dict,
    progress_path: Path,
    refresh: bool,
    limit: int | None,
    start_date: str,
    end_date: str | None,
    score_threshold: int,
    score_profile: str,
    take_profit_percent: float,
    stop_loss_percent: float,
    max_holding_days: int,
    cost_rate: float,
    force_liquidate_end: bool,
) -> None:
    del job_key, progress_path
    if find_active_local_job_run("stock.hk-pool-one-lot-backtest") is not None:
        return
    submit_local_job(
        job_type="stock.hk-pool-one-lot-backtest",
        payload={
            "cache_key": cache_key,
            "refresh": refresh,
            "limit": limit,
            "start_date": start_date,
            "end_date": end_date,
            "score_threshold": score_threshold,
            "score_profile": score_profile,
            "take_profit_percent": take_profit_percent,
            "stop_loss_percent": stop_loss_percent,
            "max_holding_days": max_holding_days,
            "cost_rate": cost_rate,
            "force_liquidate_end": force_liquidate_end,
        },
    )


def run_hk_pool_backtest_local_job_payload(
    payload: dict,
    *,
    progress_callback=None,
) -> dict:
    cache_key = dict(payload.get("cache_key") or {})
    if not cache_key:
        raise ValueError("港股池回测缺少 cache_key。")
    _cache_path, progress_path = _hk_pool_backtest_cache_paths(cache_key)

    def write_progress(result):
        _write_hk_pool_backtest_cache(progress_path, cache_key, result)
        if progress_callback is not None:
            progress_callback(result)

    result = backtest_hk_pool_one_lot_score(
        refresh=bool(payload.get("refresh")),
        limit=payload.get("limit"),
        start_date=str(payload.get("start_date") or "2025-01-01"),
        end_date=payload.get("end_date"),
        score_threshold=int(payload["score_threshold"] if payload.get("score_threshold") is not None else 84),
        score_profile=str(payload.get("score_profile") or "balanced"),
        take_profit_percent=float(payload.get("take_profit_percent") or 0),
        stop_loss_percent=float(payload.get("stop_loss_percent") or 0),
        max_holding_days=int(payload.get("max_holding_days") or 0),
        cost_rate=float(payload.get("cost_rate") or 0),
        force_liquidate_end=bool(payload.get("force_liquidate_end", True)),
        progress_callback=write_progress,
    )
    return {
        "target_count": int(result.target_count or 0),
        "tested_count": int(result.tested_count or 0),
        "skipped_count": int(result.skipped_count or 0),
        "source": result.source,
    }


def _parse_int_list(value: str, *, default: tuple[int, ...]) -> tuple[int, ...]:
    items: list[int] = []
    for part in value.replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        items.append(int(part))
    return tuple(items) or default


def _parse_float_list(value: str, *, default: tuple[float, ...]) -> tuple[float, ...]:
    items: list[float] = []
    for part in value.replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        items.append(float(part))
    return tuple(items) or default


def _strategy_search_cache_paths():
    base_path = get_settings().data_dir / "stock" / "qlib"
    return (
        base_path / "hk_pool_strategy_search.json",
        base_path / "hk_pool_strategy_search_progress.json",
    )


def _rotation_strategy_search_cache_key(
    *,
    years: tuple[int, ...],
    limit: int | None,
    candidates,
    min_annual_return_percent: float,
    require_beat_benchmark: bool,
) -> dict:
    return {
        "years": list(years),
        "limit": limit,
        "min_annual_return_percent": float(min_annual_return_percent),
        "require_beat_benchmark": bool(require_beat_benchmark),
        "candidates": [
            {
                "key": candidate.key,
                "score_profile": candidate.score_profile,
                "rank_metric": candidate.rank_metric,
                "market_filter": candidate.market_filter,
                "score_threshold": int(candidate.score_threshold),
                "min_amount": float(candidate.min_amount),
                "top_n": int(candidate.top_n),
                "rebalance": candidate.rebalance,
                "cost_rate": float(candidate.cost_rate),
            }
            for candidate in candidates
        ],
    }


def _rotation_strategy_search_cache_paths():
    base_path = get_settings().data_dir / "stock" / "qlib"
    return (
        base_path / "hk_pool_rotation_strategy_search.json",
        base_path / "hk_pool_rotation_strategy_search_progress.json",
    )


def _hk_connect_momentum_review_cache_key(
    *,
    end_date: str | None,
    capital: float,
    max_position_percent: float,
    universe_limit: int,
    min_market_cap: float,
    min_amount: float,
    top_n: int,
    lookback_days: int,
    volume_window_days: int,
    hold_days: int,
    cost_rate: float,
) -> dict:
    return {
        "end_date": end_date or dt.date.today().isoformat(),
        "capital": float(capital),
        "max_position_percent": float(max_position_percent),
        "universe_limit": int(universe_limit),
        "min_market_cap": float(min_market_cap),
        "min_amount": float(min_amount),
        "top_n": int(top_n),
        "lookback_days": int(lookback_days),
        "volume_window_days": int(volume_window_days),
        "hold_days": int(hold_days),
        "cost_rate": float(cost_rate),
    }


def _hk_connect_momentum_review_cache_paths():
    base_path = get_settings().data_dir / "stock" / "qlib"
    return (
        base_path / "hk_connect_momentum_review.json",
        base_path / "hk_connect_momentum_review_progress.json",
    )


def _etf_canary_rotation_cache_key(
    *,
    start_date: str,
    hold_days: int,
    top_n: int,
    cost: float,
    canary_threshold: float,
) -> dict:
    return {
        "start_date": start_date,
        "hold_days": int(hold_days),
        "top_n": int(top_n),
        "cost": float(cost),
        "canary_threshold": float(canary_threshold),
    }


def _etf_canary_rotation_cache_paths():
    base_path = get_settings().data_dir / "stock" / "qlib"
    return (
        base_path / "cross_asset_etf_canary_rotation.json",
        base_path / "cross_asset_etf_canary_rotation_progress.json",
    )


def _read_rotation_strategy_search_snapshot(path: Path, cache_key: dict) -> dict | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict) or payload.get("cache_key") != cache_key:
        return None
    payload.pop("cache_key", None)
    return payload


def _write_rotation_strategy_search_snapshot(path: Path, cache_key: dict, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = dict(payload)
    data["cache_key"] = cache_key
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _read_dict_snapshot(path: Path, cache_key: dict) -> dict | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict) or payload.get("cache_key") != cache_key:
        return None
    payload.pop("cache_key", None)
    return payload


def _write_dict_snapshot(path: Path, cache_key: dict, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = dict(payload)
    data["cache_key"] = cache_key
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _start_strategy_search_job(
    *,
    job_key: str,
    cache_key: dict,
    progress_path: Path,
    years: tuple[int, ...],
    limit: int | None,
    candidates,
    min_annual_return_percent: float,
    require_beat_benchmark: bool,
) -> None:
    del progress_path
    submit_local_job_once(
        job_type="stock.hk-pool-strategy-search",
        payload={
            "cache_key": cache_key,
            "years": list(years),
            "limit": limit,
            "candidates": [asdict(item) for item in candidates],
            "min_annual_return_percent": min_annual_return_percent,
            "require_beat_benchmark": require_beat_benchmark,
        },
        dedup_key=f"hk-pool-strategy:{job_key}",
    )


def _start_rotation_strategy_search_job(
    *,
    job_key: str,
    cache_key: dict,
    cache_path: Path,
    progress_path: Path,
    years: tuple[int, ...],
    limit: int | None,
    candidates,
    min_annual_return_percent: float,
    require_beat_benchmark: bool,
) -> None:
    del cache_path, progress_path
    submit_local_job_once(
        job_type="stock.hk-pool-rotation-strategy-search",
        payload={
            "cache_key": cache_key,
            "years": list(years),
            "limit": limit,
            "candidates": [asdict(item) for item in candidates],
            "min_annual_return_percent": min_annual_return_percent,
            "require_beat_benchmark": require_beat_benchmark,
        },
        dedup_key=f"hk-pool-rotation:{job_key}",
    )


def _start_hk_connect_momentum_review_job(
    *,
    job_key: str,
    cache_key: dict,
    cache_path: Path,
    progress_path: Path,
    end_date: str | None,
    capital: float,
    max_position_percent: float,
    universe_limit: int,
    min_market_cap: float,
    min_amount: float,
    top_n: int,
    lookback_days: int,
    volume_window_days: int,
    hold_days: int,
    cost_rate: float,
) -> None:
    del cache_path, progress_path
    submit_local_job_once(
        job_type="stock.hk-connect-momentum-review-on-demand",
        payload={
            "cache_key": cache_key,
            "end_date": end_date,
            "capital": capital,
            "max_position_percent": max_position_percent,
            "universe_limit": universe_limit,
            "min_market_cap": min_market_cap,
            "min_amount": min_amount,
            "top_n": top_n,
            "lookback_days": lookback_days,
            "volume_window_days": volume_window_days,
            "hold_days": hold_days,
            "cost_rate": cost_rate,
        },
        dedup_key=f"hk-connect-momentum:{job_key}",
    )


def run_hk_pool_strategy_search_local_job(context, payload: dict) -> dict:
    from backend.core.stock.qlib_screening import QlibStrategySearchResult

    cache_key = dict(payload.get("cache_key") or {})
    years = tuple(int(item) for item in payload.get("years") or [])
    candidates = tuple(QlibStrategyCandidate(**dict(item)) for item in payload.get("candidates") or [])
    _cache_path, progress_path = _strategy_search_cache_paths()

    def write_progress(result) -> None:
        context.heartbeat(
            stage="hk-pool-strategy-search",
            message=f"港股池策略搜索 {int(result.done_count or 0)}/{int(result.candidate_count or 0)}",
            progress_current=int(result.done_count or 0),
            progress_total=int(result.candidate_count or 0),
        )
        _write_strategy_search_cache(progress_path, cache_key, result)

    try:
        result = search_hk_pool_one_lot_score_strategies(
            years=years,
            limit=payload.get("limit"),
            candidates=candidates,
            refresh=True,
            min_annual_return_percent=float(payload.get("min_annual_return_percent") or 0),
            require_beat_benchmark=bool(payload.get("require_beat_benchmark")),
            progress_callback=write_progress,
        )
    except Exception as exc:
        error_result = QlibStrategySearchResult(
            pool="hk_pool",
            source="error:hk_pool_strategy_search",
            years=years,
            limit=payload.get("limit"),
            benchmark_name="恒生指数",
            items=(),
            done_count=0,
            candidate_count=len(candidates),
            min_annual_return_percent=float(payload.get("min_annual_return_percent") or 0),
            require_beat_benchmark=bool(payload.get("require_beat_benchmark")),
            status="error",
            error=str(exc),
        )
        write_progress(error_result)
        raise
    return {"status": result.status, "done_count": result.done_count, "candidate_count": result.candidate_count}


def run_hk_pool_rotation_strategy_search_local_job(context, payload: dict) -> dict:
    cache_key = dict(payload.get("cache_key") or {})
    years = tuple(int(item) for item in payload.get("years") or [])
    candidates = tuple(QlibRotationStrategyCandidate(**dict(item)) for item in payload.get("candidates") or [])
    cache_path, progress_path = _rotation_strategy_search_cache_paths()

    def write_progress(result) -> None:
        serialized = serialize_qlib_rotation_strategy_search_result(result)
        context.heartbeat(
            stage="hk-pool-rotation-search",
            message=f"港股池轮动搜索 {int(serialized.get('done_count') or 0)}/{int(serialized.get('candidate_count') or 0)}",
            progress_current=int(serialized.get("done_count") or 0),
            progress_total=int(serialized.get("candidate_count") or 0),
        )
        _write_rotation_strategy_search_snapshot(progress_path, cache_key, serialized)

    try:
        result = search_hk_pool_ranked_rotation_strategies(
            years=years,
            limit=payload.get("limit"),
            candidates=candidates,
            min_annual_return_percent=float(payload.get("min_annual_return_percent") or 0),
            require_beat_benchmark=bool(payload.get("require_beat_benchmark")),
            progress_callback=write_progress,
        )
        serialized = serialize_qlib_rotation_strategy_search_result(result)
        _write_rotation_strategy_search_snapshot(cache_path, cache_key, serialized)
        _write_rotation_strategy_search_snapshot(progress_path, cache_key, serialized)
        return {
            "status": serialized.get("status"),
            "done_count": serialized.get("done_count"),
            "candidate_count": serialized.get("candidate_count"),
        }
    except Exception as exc:
        error_payload = {
            "pool": "hk_pool",
            "source": "error:hk_pool_rotation_strategy_search",
            "years": list(years),
            "limit": payload.get("limit"),
            "benchmark_name": "恒生指数",
            "min_annual_return_percent": float(payload.get("min_annual_return_percent") or 0),
            "require_beat_benchmark": bool(payload.get("require_beat_benchmark")),
            "qualified_count": 0,
            "done_count": 0,
            "candidate_count": len(candidates),
            "status": "error",
            "error": str(exc),
            "items": [],
        }
        _write_rotation_strategy_search_snapshot(progress_path, cache_key, error_payload)
        raise


def run_hk_connect_momentum_review_local_job(context, payload: dict) -> dict:
    cache_key = dict(payload.get("cache_key") or {})
    cache_path, progress_path = _hk_connect_momentum_review_cache_paths()

    def write_progress(result) -> None:
        serialized = serialize_hk_connect_momentum_review_result(result)
        context.heartbeat(stage="hk-connect-momentum-review", message="正在执行港股通动量复盘")
        _write_dict_snapshot(progress_path, cache_key, serialized)

    try:
        result = compute_hk_connect_momentum_review(
            refresh=True,
            end_date=payload.get("end_date"),
            capital=float(payload.get("capital") or 0),
            max_position_percent=float(payload.get("max_position_percent") or 0),
            universe_limit=int(payload.get("universe_limit") or 0),
            min_market_cap=float(payload.get("min_market_cap") or 0),
            min_amount=float(payload.get("min_amount") or 0),
            top_n=int(payload.get("top_n") or 1),
            lookback_days=int(payload.get("lookback_days") or 1),
            volume_window_days=int(payload.get("volume_window_days") or 1),
            hold_days=int(payload.get("hold_days") or 1),
            cost_rate=float(payload.get("cost_rate") or 0),
            progress_callback=write_progress,
        )
        serialized = serialize_hk_connect_momentum_review_result(result)
        _write_dict_snapshot(cache_path, cache_key, serialized)
        _write_dict_snapshot(progress_path, cache_key, serialized)
        return {"status": serialized.get("status"), "signal_date": serialized.get("signal_date")}
    except Exception as exc:
        error_payload = {
            "strategy_key": "hk_connect_hsi60_largecap_volmom_top2",
            "strategy_name": "港股通恒生60日线大市值成交额动量",
            "source": "error:hk_connect_momentum_review",
            "status": "error",
            "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
            "summary": f"复盘计算失败：{exc}",
            "error": str(exc),
            "candidates": [],
            "selected": [],
        }
        _write_dict_snapshot(progress_path, cache_key, error_payload)
        raise


def run_hk_connect_momentum_review_snapshot_job() -> dict:
    cache_key = _hk_connect_momentum_review_cache_key(
        end_date=None,
        capital=100000.0,
        max_position_percent=0.7,
        universe_limit=300,
        min_market_cap=50_000_000_000.0,
        min_amount=500_000_000.0,
        top_n=2,
        lookback_days=10,
        volume_window_days=20,
        hold_days=20,
        cost_rate=0.0025,
    )
    cache_path, progress_path = _hk_connect_momentum_review_cache_paths()
    result = compute_hk_connect_momentum_review(
        refresh=True,
        end_date=None,
        capital=100000.0,
        max_position_percent=0.7,
        universe_limit=300,
        min_market_cap=50_000_000_000.0,
        min_amount=500_000_000.0,
        top_n=2,
        lookback_days=10,
        volume_window_days=20,
        hold_days=20,
        cost_rate=0.0025,
    )
    payload = serialize_hk_connect_momentum_review_result(result)
    _write_dict_snapshot(cache_path, cache_key, payload)
    _write_dict_snapshot(progress_path, cache_key, payload)
    return payload


def run_cross_asset_etf_canary_rotation_snapshot_job() -> dict:
    cache_key = _etf_canary_rotation_cache_key(
        start_date="2021-01-01",
        hold_days=10,
        top_n=1,
        cost=0.001,
        canary_threshold=0.5,
    )
    cache_path, progress_path = _etf_canary_rotation_cache_paths()
    payload = serialize_etf_rotation_backtest_result(
        compute_cross_asset_etf_canary_rotation(
            start_date="2021-01-01",
            hold_days=10,
            top_n=1,
            cost=0.001,
            canary_threshold=0.5,
        )
    )
    _write_dict_snapshot(cache_path, cache_key, payload)
    _write_dict_snapshot(progress_path, cache_key, payload)
    return payload


def get_hk_connect_momentum_review(
    refresh: bool = False,
    background: bool = False,
    progress: bool = False,
    end_date: str | None = None,
    capital: float = 100000.0,
    max_position_percent: float = 0.7,
    universe_limit: int = 300,
    min_market_cap: float = 50000000000.0,
    min_amount: float = 500000000.0,
    top_n: int = 2,
    lookback_days: int = 10,
    volume_window_days: int = 20,
    hold_days: int = 20,
    cost_rate: float = 0.0025,
):
    """读取动量复盘、进度或提交后台计算；同步结果与 Worker 共用快照。"""
    cache_key = _hk_connect_momentum_review_cache_key(
        end_date=end_date,
        capital=capital,
        max_position_percent=max_position_percent,
        universe_limit=universe_limit,
        min_market_cap=min_market_cap,
        min_amount=min_amount,
        top_n=top_n,
        lookback_days=lookback_days,
        volume_window_days=volume_window_days,
        hold_days=hold_days,
        cost_rate=cost_rate,
    )
    cache_path, progress_path = _hk_connect_momentum_review_cache_paths()
    job_key = f"hk-connect-momentum:{cache_key}"
    if progress:
        payload = _read_dict_snapshot(progress_path, cache_key) or _read_dict_snapshot(cache_path, cache_key)
        if payload is not None:
            return payload
        return {
            "strategy_key": "hk_connect_hsi60_largecap_volmom_top2",
            "strategy_name": "港股通恒生60日线大市值成交额动量",
            "source": "running:0/0",
            "status": "running",
            "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
            "signal_date": "",
            "hsi_date": "",
            "hsi_close": None,
            "hsi_ma60": None,
            "hsi_filter_passed": False,
            "action": "wait",
            "summary": "等待后台复盘结果",
            "pool_count": 0,
            "usable_count": 0,
            "capital": capital,
            "max_position_percent": max_position_percent,
            "single_position_budget": capital * max_position_percent / max(1, top_n),
            "cost_rate": cost_rate,
            "universe_limit": universe_limit,
            "min_market_cap": min_market_cap,
            "min_amount": min_amount,
            "top_n": top_n,
            "lookback_days": lookback_days,
            "volume_window_days": volume_window_days,
            "hold_days": hold_days,
            "error": "",
            "candidates": [],
            "selected": [],
        }
    if background and refresh:
        _start_hk_connect_momentum_review_job(
            job_key=job_key,
            cache_key=cache_key,
            cache_path=cache_path,
            progress_path=progress_path,
            end_date=end_date,
            capital=capital,
            max_position_percent=max_position_percent,
            universe_limit=universe_limit,
            min_market_cap=min_market_cap,
            min_amount=min_amount,
            top_n=top_n,
            lookback_days=lookback_days,
            volume_window_days=volume_window_days,
            hold_days=hold_days,
            cost_rate=cost_rate,
        )
        payload = _read_dict_snapshot(progress_path, cache_key) or _read_dict_snapshot(cache_path, cache_key)
        if payload is not None:
            return payload
        return {
            "strategy_key": "hk_connect_hsi60_largecap_volmom_top2",
            "strategy_name": "港股通恒生60日线大市值成交额动量",
            "source": "running:0/0",
            "status": "running",
            "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
            "signal_date": "",
            "hsi_date": "",
            "hsi_close": None,
            "hsi_ma60": None,
            "hsi_filter_passed": False,
            "action": "wait",
            "summary": "后台复盘已启动",
            "pool_count": 0,
            "usable_count": 0,
            "capital": capital,
            "max_position_percent": max_position_percent,
            "single_position_budget": capital * max_position_percent / max(1, top_n),
            "cost_rate": cost_rate,
            "universe_limit": universe_limit,
            "min_market_cap": min_market_cap,
            "min_amount": min_amount,
            "top_n": top_n,
            "lookback_days": lookback_days,
            "volume_window_days": volume_window_days,
            "hold_days": hold_days,
            "error": "",
            "candidates": [],
            "selected": [],
        }
    if not refresh:
        payload = _read_dict_snapshot(cache_path, cache_key)
        if payload is not None:
            return payload
    result = compute_hk_connect_momentum_review(
        refresh=refresh,
        end_date=end_date,
        capital=capital,
        max_position_percent=max_position_percent,
        universe_limit=universe_limit,
        min_market_cap=min_market_cap,
        min_amount=min_amount,
        top_n=top_n,
        lookback_days=lookback_days,
        volume_window_days=volume_window_days,
        hold_days=hold_days,
        cost_rate=cost_rate,
    )
    payload = serialize_hk_connect_momentum_review_result(result)
    _write_dict_snapshot(cache_path, cache_key, payload)
    return payload


def get_hk_pool_one_lot_score_backtest(
    refresh: bool = False,
    background: bool = False,
    progress: bool = False,
    limit: int | None = None,
    detail_limit: int = 300,
    start_date: str = '2025-01-01',
    end_date: str | None = None,
    score_threshold: int = 84,
    score_profile: str = 'balanced',
    take_profit_percent: float = 5.0,
    stop_loss_percent: float = 0.0,
    max_holding_days: int = 0,
    cost_rate: float = 0.01,
    force_liquidate_end: bool = True,
):
    """读取港股池回测或提交后台计算；detail_limit 仅控制返回明细。"""
    cache_key = _hk_pool_backtest_cache_key(
        limit=limit,
        start_date=start_date,
        end_date=end_date,
        score_threshold=score_threshold,
        score_profile=score_profile,
        take_profit_percent=take_profit_percent,
        stop_loss_percent=stop_loss_percent,
        max_holding_days=max_holding_days,
        cost_rate=cost_rate,
        force_liquidate_end=force_liquidate_end,
    )
    cache_path, progress_path = _hk_pool_backtest_cache_paths(cache_key)
    job_key = str(cache_key)
    if progress:
        result = _read_hk_pool_backtest_cache(progress_path, cache_key) or _read_hk_pool_backtest_cache(cache_path, cache_key)
        if result is not None:
            return serialize_qlib_pool_backtest_result(result, detail_limit=detail_limit)
        return {
            "pool": "hk_pool",
            "source": "running:0/0",
            "target_count": 0,
            "tested_count": 0,
            "skipped_count": 0,
            "start_date": start_date,
            "end_date": end_date or dt.date.today().isoformat(),
            "score_threshold": score_threshold,
            "score_profile": score_profile,
            "take_profit_percent": take_profit_percent,
            "stop_loss_percent": stop_loss_percent,
            "max_holding_days": max_holding_days,
            "cost_rate": cost_rate,
            "total_profit": 0,
            "total_invested": 0,
            "total_fee": 0,
            "max_capital_used": 0,
            "trade_count": 0,
            "closed_trade_count": 0,
            "open_position_count": 0,
            "force_liquidate_end": force_liquidate_end,
            "benchmarks": [],
            "error": "",
            "items": [],
        }
    if background and refresh:
        _start_hk_pool_backtest_job(
            job_key=job_key,
            cache_key=cache_key,
            progress_path=progress_path,
            refresh=refresh,
            limit=limit,
            start_date=start_date,
            end_date=end_date,
            score_threshold=score_threshold,
            score_profile=score_profile,
            take_profit_percent=take_profit_percent,
            stop_loss_percent=stop_loss_percent,
            max_holding_days=max_holding_days,
            cost_rate=cost_rate,
            force_liquidate_end=force_liquidate_end,
        )
        result = _read_hk_pool_backtest_cache(progress_path, cache_key) or _read_hk_pool_backtest_cache(cache_path, cache_key)
        if result is not None:
            return serialize_qlib_pool_backtest_result(result, detail_limit=detail_limit)
        return {
            "pool": "hk_pool",
            "source": "running:0/0",
            "target_count": 0,
            "tested_count": 0,
            "skipped_count": 0,
            "start_date": start_date,
            "end_date": end_date or dt.date.today().isoformat(),
            "score_threshold": score_threshold,
            "score_profile": score_profile,
            "take_profit_percent": take_profit_percent,
            "stop_loss_percent": stop_loss_percent,
            "max_holding_days": max_holding_days,
            "cost_rate": cost_rate,
            "total_profit": 0,
            "total_invested": 0,
            "total_fee": 0,
            "max_capital_used": 0,
            "trade_count": 0,
            "closed_trade_count": 0,
            "open_position_count": 0,
            "force_liquidate_end": force_liquidate_end,
            "benchmarks": [],
            "error": "",
            "items": [],
        }
    return serialize_qlib_pool_backtest_result(
        backtest_hk_pool_one_lot_score(
            refresh=refresh,
            limit=limit,
            start_date=start_date,
            end_date=end_date,
            score_threshold=score_threshold,
            score_profile=score_profile,
            take_profit_percent=take_profit_percent,
            stop_loss_percent=stop_loss_percent,
            max_holding_days=max_holding_days,
            cost_rate=cost_rate,
            force_liquidate_end=force_liquidate_end,
        ),
        detail_limit=detail_limit,
    )


def get_hk_pool_strategy_search(
    years: str = '2023,2024,2025',
    limit: int | None = 300,
    score_thresholds: str = '70,76,80,84,88,90',
    take_profit_percents: str = '5,8,10,15',
    stop_loss_percents: str = '0,8',
    max_holding_days: str = '0,60',
    score_profiles: str = 'balanced,trend_momentum,short_reversal,low_volatility,volume_breakout',
    cost_rate: float = 0.01,
    min_annual_return_percent: float = 5.0,
    require_beat_benchmark: bool = True,
    background: bool = False,
    progress: bool = False,
):
    """构建候选、读取进度或运行策略搜索；后台去重由 Local Job 提供。"""
    parsed_years = tuple(sorted({year for year in _parse_int_list(years, default=(2023, 2024, 2025)) if year >= 1990}))
    candidates = build_qlib_strategy_candidates(
        score_thresholds=_parse_int_list(score_thresholds, default=(70, 76, 80, 84, 88, 90)),
        take_profit_percents=_parse_float_list(take_profit_percents, default=(5.0, 8.0, 10.0, 15.0)),
        stop_loss_percents=_parse_float_list(stop_loss_percents, default=(0.0, 8.0)),
        max_holding_days_values=_parse_int_list(max_holding_days, default=(0, 60)),
        score_profiles=tuple(part.strip() for part in score_profiles.replace("，", ",").split(",") if part.strip()),
        cost_rate=cost_rate,
    )
    cache_key = _strategy_search_cache_key(
        years=parsed_years,
        limit=limit,
        candidates=candidates,
        force_liquidate_end=True,
        min_annual_return_percent=min_annual_return_percent,
        require_beat_benchmark=require_beat_benchmark,
    )
    cache_path, progress_path = _strategy_search_cache_paths()
    if progress:
        result = _read_strategy_search_cache(progress_path, cache_key) or _read_strategy_search_cache(cache_path, cache_key)
        if result is not None:
            return serialize_qlib_strategy_search_result(result)
        return {
            "pool": "hk_pool",
            "source": "running:0/0",
            "years": list(parsed_years),
            "limit": limit,
            "benchmark_name": "恒生指数",
            "min_annual_return_percent": min_annual_return_percent,
            "require_beat_benchmark": require_beat_benchmark,
            "qualified_count": 0,
            "done_count": 0,
            "candidate_count": len(candidates),
            "status": "running",
            "error": "",
            "items": [],
        }
    if background:
        _start_strategy_search_job(
            job_key=str(cache_key),
            cache_key=cache_key,
            progress_path=progress_path,
            years=parsed_years,
            limit=limit,
            candidates=candidates,
            min_annual_return_percent=min_annual_return_percent,
            require_beat_benchmark=require_beat_benchmark,
        )
        result = _read_strategy_search_cache(progress_path, cache_key) or _read_strategy_search_cache(cache_path, cache_key)
        if result is not None:
            return serialize_qlib_strategy_search_result(result)
        return {
            "pool": "hk_pool",
            "source": "running:0/0",
            "years": list(parsed_years),
            "limit": limit,
            "benchmark_name": "恒生指数",
            "min_annual_return_percent": min_annual_return_percent,
            "require_beat_benchmark": require_beat_benchmark,
            "qualified_count": 0,
            "done_count": 0,
            "candidate_count": len(candidates),
            "status": "running",
            "error": "",
            "items": [],
        }
    return serialize_qlib_strategy_search_result(
        search_hk_pool_one_lot_score_strategies(
            years=parsed_years,
            limit=limit,
            candidates=candidates,
            min_annual_return_percent=min_annual_return_percent,
            require_beat_benchmark=require_beat_benchmark,
        )
    )


def get_hk_pool_rotation_strategy_search(
    years: str = '2023,2024,2025',
    limit: int | None = 300,
    score_profiles: str = 'balanced',
    rank_metrics: str = 'score,volume_breakout_rank,value_score_rank',
    market_filters: str = 'none,hsi_ma60',
    score_thresholds: str = '0,70,76',
    min_amounts: str = '10000000',
    top_n_values: str = '3,5,10',
    rebalances: str = 'monthly,quarterly',
    cost_rate: float = 0.01,
    min_annual_return_percent: float = 5.0,
    require_beat_benchmark: bool = True,
    background: bool = False,
    progress: bool = False,
):
    """构建轮动候选、读取快照或运行搜索；计算仍由 qlib_screening 提供。"""
    parsed_years = tuple(sorted({year for year in _parse_int_list(years, default=(2023, 2024, 2025)) if year >= 1990}))
    candidates = build_qlib_rotation_strategy_candidates(
        score_profiles=tuple(part.strip() for part in score_profiles.replace("，", ",").split(",") if part.strip()),
        rank_metrics=tuple(part.strip() for part in rank_metrics.replace("，", ",").split(",") if part.strip()),
        market_filters=tuple(part.strip() for part in market_filters.replace("，", ",").split(",") if part.strip()),
        score_thresholds=_parse_int_list(score_thresholds, default=(0, 70, 76)),
        min_amounts=_parse_float_list(min_amounts, default=(10_000_000.0,)),
        top_n_values=_parse_int_list(top_n_values, default=(3, 5, 10)),
        rebalances=tuple(part.strip() for part in rebalances.replace("，", ",").split(",") if part.strip()),
        cost_rate=cost_rate,
    )
    cache_key = _rotation_strategy_search_cache_key(
        years=parsed_years,
        limit=limit,
        candidates=candidates,
        min_annual_return_percent=min_annual_return_percent,
        require_beat_benchmark=require_beat_benchmark,
    )
    cache_path, progress_path = _rotation_strategy_search_cache_paths()
    if progress:
        payload = _read_rotation_strategy_search_snapshot(progress_path, cache_key) or _read_rotation_strategy_search_snapshot(cache_path, cache_key)
        if payload is not None:
            return payload
        return {
            "pool": "hk_pool",
            "source": "running:0/0",
            "years": list(parsed_years),
            "limit": limit,
            "benchmark_name": "恒生指数",
            "min_annual_return_percent": min_annual_return_percent,
            "require_beat_benchmark": require_beat_benchmark,
            "qualified_count": 0,
            "done_count": 0,
            "candidate_count": len(candidates),
            "status": "running",
            "error": "",
            "items": [],
        }
    if background:
        _start_rotation_strategy_search_job(
            job_key=f"rotation:{cache_key}",
            cache_key=cache_key,
            cache_path=cache_path,
            progress_path=progress_path,
            years=parsed_years,
            limit=limit,
            candidates=candidates,
            min_annual_return_percent=min_annual_return_percent,
            require_beat_benchmark=require_beat_benchmark,
        )
        payload = _read_rotation_strategy_search_snapshot(progress_path, cache_key) or _read_rotation_strategy_search_snapshot(cache_path, cache_key)
        if payload is not None:
            return payload
        return {
            "pool": "hk_pool",
            "source": "running:0/0",
            "years": list(parsed_years),
            "limit": limit,
            "benchmark_name": "恒生指数",
            "min_annual_return_percent": min_annual_return_percent,
            "require_beat_benchmark": require_beat_benchmark,
            "qualified_count": 0,
            "done_count": 0,
            "candidate_count": len(candidates),
            "status": "running",
            "error": "",
            "items": [],
        }
    result = search_hk_pool_ranked_rotation_strategies(
        years=parsed_years,
        limit=limit,
        candidates=candidates,
        min_annual_return_percent=min_annual_return_percent,
        require_beat_benchmark=require_beat_benchmark,
    )
    payload = serialize_qlib_rotation_strategy_search_result(result)
    _write_rotation_strategy_search_snapshot(cache_path, cache_key, payload)
    return payload


def get_cross_asset_etf_canary_rotation_backtest(
    refresh: bool = False,
    progress: bool = False,
    start_date: str = '2021-01-01',
    hold_days: int = 10,
    top_n: int = 1,
    cost: float = 0.001,
    canary_threshold: float = 0.5,
):
    """按原缓存键读取或计算 ETF 轮动；进度查询沿用原同步回退行为。"""
    cache_key = _etf_canary_rotation_cache_key(
        start_date=start_date,
        hold_days=hold_days,
        top_n=top_n,
        cost=cost,
        canary_threshold=canary_threshold,
    )
    cache_path, progress_path = _etf_canary_rotation_cache_paths()
    if progress:
        payload = _read_dict_snapshot(progress_path, cache_key) or _read_dict_snapshot(cache_path, cache_key)
        if payload is not None:
            return payload
    if not refresh:
        payload = _read_dict_snapshot(cache_path, cache_key)
        if payload is not None:
            return payload
    payload = serialize_etf_rotation_backtest_result(
        compute_cross_asset_etf_canary_rotation(
            start_date=start_date,
            hold_days=hold_days,
            top_n=top_n,
            cost=cost,
            canary_threshold=canary_threshold,
        )
    )
    _write_dict_snapshot(cache_path, cache_key, payload)
    _write_dict_snapshot(progress_path, cache_key, payload)
    return payload
