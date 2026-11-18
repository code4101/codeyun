"""Historical/intraday market queries and snapshot backfill shared by HTTP and Scheduler.

This application layer chooses cached/live data and preserves fallback/date semantics.
market_data owns database connections, schema and upserts; akshare_market owns fetch
and serialization. No account state, scheduler instance or connection is held here.
Importing this module does not fetch data or start jobs. Callers own authorization
and scheduling. HTTPException is retained for error compatibility; HTTP query
binding stays in api.eastmoney. Updates follow the shared staged release boundary.
"""
from __future__ import annotations

import datetime as dt
import csv
from fastapi import HTTPException
from backend.core.settings import get_settings
from backend.core.stock.market_data import (
    MARKET_DATA_PROVIDER_AKSHARE, MarketHistoryTarget, connect_market_data_db,
    normalize_autype, normalize_ktype, normalize_market_code,
    upsert_intraday_rows, upsert_kline_rows,
)
from backend.core.stock.akshare_market import (
    AkshareEtfIntraday, AkshareEtfIntradayRow, AkshareStockHistory,
    AkshareStockHistoryRow, _aggregate_history_rows, _normalize_ohlc_prices,
    fetch_akshare_etf_intraday, fetch_akshare_stock_history,
    serialize_akshare_etf_intraday, serialize_akshare_stock_history,
)


def _float_or_none(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _read_qlib_source_history(
    *,
    market: str,
    symbol: str,
    name: str,
    period: str,
    start_date: str,
    end_date: str | None,
    adjust: str,
) -> AkshareStockHistory | None:
    normalized_market = (market or "").strip().upper()
    normalized_symbol = (symbol or "").strip()
    if not normalized_market or not normalized_symbol:
        return None

    csv_path = get_settings().data_dir / "stock" / "qlib" / "source" / "day" / f"{normalized_market.lower()}{normalized_symbol}.csv"
    if not csv_path.exists():
        return None

    start_iso = akshare_date_to_iso(start_date)
    end_iso = akshare_date_to_iso(end_date) if end_date else ""
    rows: list[AkshareStockHistoryRow] = []
    with csv_path.open("r", encoding="utf-8", newline="") as file:
        for record in csv.DictReader(file):
            row_date = str(record.get("date") or "")
            if start_iso and row_date < start_iso:
                continue
            if end_iso and row_date > end_iso:
                continue
            open_price, close_price, high_price, low_price = _normalize_ohlc_prices(
                _float_or_none(record.get("open")),
                _float_or_none(record.get("close")),
                _float_or_none(record.get("high")),
                _float_or_none(record.get("low")),
            )
            rows.append(
                AkshareStockHistoryRow(
                    date=row_date,
                    symbol=normalized_symbol,
                    open=open_price,
                    close=close_price,
                    high=high_price,
                    low=low_price,
                    volume=_float_or_none(record.get("volume")),
                    amount=_float_or_none(record.get("amount")),
                    amplitude=None,
                    change_percent=_float_or_none(record.get("change")),
                    change_amount=None,
                    turnover_rate=None,
                )
            )
    normalized_period = normalize_ktype(period)
    tuple_rows = tuple(rows)
    if normalized_period in {"weekly", "monthly", "quarterly", "yearly"}:
        tuple_rows = _aggregate_history_rows(tuple_rows, normalized_symbol, normalized_period)
    return AkshareStockHistory(
        provider="qlib-source-cache",
        market=normalized_market,
        symbol=normalized_symbol,
        name=name.strip() or normalized_symbol,
        period=normalized_period,
        adjust=adjust,
        start_date=start_iso,
        end_date=end_iso,
        rows=tuple_rows,
    )


def _build_akshare_history_error_result(
    *,
    market: str,
    symbol: str,
    name: str,
    period: str,
    start_date: str,
    end_date: str | None,
    adjust: str,
    error: Exception,
) -> AkshareStockHistory:
    market_code, normalized_symbol = resolve_akshare_market_symbol(format_market_symbol(market, symbol))
    return AkshareStockHistory(
        provider="akshare-error",
        market=market_code,
        symbol=normalized_symbol,
        name=name,
        period=normalize_ktype(period),
        adjust=adjust,
        start_date=akshare_date_to_iso(start_date),
        end_date=akshare_date_to_iso(end_date) if end_date else "",
        rows=(),
        error=str(error),
    )


def run_market_intraday_persist_snapshot_job(
    *,
    include_market_kline: bool = True,
    limit: int | None = 300,
    day_count: int = 5,
    max_trade_days: int = 20,
    max_fetch_rounds: int = 4,
) -> dict:
    targets = _collect_market_intraday_persist_targets(
        include_market_kline=include_market_kline,
        limit=limit,
    )
    target_trade_date = dt.date.today().isoformat()
    normalized_day_count = max(1, min(int(day_count or 1), 5))
    normalized_max_trade_days = max(1, min(int(max_trade_days or 1), 120))
    normalized_max_fetch_rounds = max(1, min(int(max_fetch_rounds or 1), 24))
    items: list[dict] = []
    for target in targets:
        market_code, normalized_symbol = resolve_akshare_market_symbol(
            format_market_symbol(target["market"], target["symbol"])
        )
        coverage = _read_market_intraday_coverage(
            market=market_code,
            symbol=normalized_symbol,
            period="1",
            max_trade_days=normalized_max_trade_days,
        )
        latest_trade_date = coverage["latest_daily_date"]
        missing_dates = list(coverage["missing_dates"])
        item = {
            "market": market_code,
            "symbol": normalized_symbol,
            "name": target["name"],
            "latest_daily_date": latest_trade_date,
            "latest_intraday_date": coverage["latest_intraday_date"],
            "target_trade_date": target_trade_date,
            "status": "complete" if coverage["is_complete"] else "skipped",
            "rows": 0,
            "trade_dates": [],
            "daily_dates_checked": coverage["daily_dates"],
            "existing_intraday_dates": coverage["intraday_dates"],
            "missing_dates": missing_dates,
            "remaining_missing_dates": missing_dates,
            "error": "",
        }
        if coverage["is_complete"]:
            items.append(item)
            continue

        fetch_dates = missing_dates or ([latest_trade_date] if latest_trade_date else [target_trade_date])
        persisted_dates: set[str] = set()
        fetch_errors: list[str] = []
        try:
            remaining_dates = list(fetch_dates)
            for _round in range(normalized_max_fetch_rounds):
                if not remaining_dates:
                    break
                fetch_date = remaining_dates[0]
                intraday = fetch_akshare_etf_intraday(
                    market=market_code,
                    symbol=normalized_symbol,
                    name=target["name"],
                    trade_date=fetch_date,
                    period="1",
                    day_count=normalized_day_count,
                )
                if not intraday.rows:
                    fetch_errors.append(f"{fetch_date}: 数据源未返回分时数据")
                    remaining_dates = remaining_dates[1:]
                    continue
                persist_akshare_intraday(intraday)
                trade_dates = sorted({akshare_date_to_iso(row.time[:10]) for row in intraday.rows if row.time})
                persisted_dates.update(date for date in trade_dates if date)
                item["rows"] += len(intraday.rows)
                remaining_dates = [date for date in remaining_dates if date not in persisted_dates]

            item["trade_dates"] = sorted(persisted_dates)
            item["remaining_missing_dates"] = [date for date in missing_dates if date not in persisted_dates]
            if persisted_dates and item["remaining_missing_dates"]:
                item["status"] = "partial"
            elif persisted_dates:
                item["status"] = "persisted"
            else:
                item["status"] = "empty"
            if fetch_errors:
                item["error"] = "；".join(fetch_errors[:3])
        except Exception as exc:
            item["status"] = "partial" if persisted_dates else "error"
            item["error"] = str(exc)
        items.append(item)
    return {
        "provider": "akshare",
        "period": "1",
        "day_count": normalized_day_count,
        "max_trade_days": normalized_max_trade_days,
        "max_fetch_rounds": normalized_max_fetch_rounds,
        "target_trade_date": target_trade_date,
        "target_count": len(targets),
        "items": items,
        "persisted": sum(1 for item in items if item["status"] == "persisted"),
        "partial": sum(1 for item in items if item["status"] == "partial"),
        "complete": sum(1 for item in items if item["status"] == "complete"),
        "failed": sum(1 for item in items if item["status"] == "error"),
        "missing_after": sum(len(item.get("remaining_missing_dates") or []) for item in items),
    }


def _read_market_intraday_coverage(
    *,
    market: str,
    symbol: str,
    period: str,
    max_trade_days: int,
) -> dict:
    normalized_period = str(period or "1")
    normalized_max_trade_days = max(1, min(int(max_trade_days or 1), 120))
    with connect_market_data_db() as conn:
        daily_rows = conn.execute(
            """
            SELECT time_key
            FROM market_kline
            WHERE provider = ?
              AND market = ?
              AND symbol = ?
              AND ktype = 'daily'
              AND time_key GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*'
            GROUP BY time_key
            ORDER BY time_key DESC
            LIMIT ?
            """,
            (MARKET_DATA_PROVIDER_AKSHARE, market, symbol, normalized_max_trade_days),
        ).fetchall()
        intraday_rows = conn.execute(
            """
            SELECT DISTINCT trade_date
            FROM market_intraday
            WHERE provider = ?
              AND market = ?
              AND symbol = ?
              AND period = ?
            ORDER BY trade_date DESC
            """,
            (MARKET_DATA_PROVIDER_AKSHARE, market, symbol, normalized_period),
        ).fetchall()

    daily_dates = [str(row["time_key"] or "")[:10] for row in daily_rows if row["time_key"]]
    intraday_dates = {str(row["trade_date"] or "")[:10] for row in intraday_rows if row["trade_date"]}
    missing_dates = [date for date in daily_dates if date and date not in intraday_dates]
    return {
        "latest_daily_date": daily_dates[0] if daily_dates else "",
        "latest_intraday_date": max(intraday_dates) if intraday_dates else "",
        "daily_dates": daily_dates,
        "intraday_dates": sorted(intraday_dates, reverse=True),
        "missing_dates": missing_dates,
        "is_complete": bool(daily_dates) and not missing_dates,
    }


def _collect_market_intraday_persist_targets(
    *,
    include_market_kline: bool,
    limit: int | None,
) -> list[dict]:
    base_targets = [
        {"market": "SZ", "symbol": "159278", "name": "机器人PH"},
        {"market": "HK", "symbol": "03896", "name": "金山云"},
        {"market": "HK", "symbol": "01810", "name": "小米集团"},
    ]
    targets_by_key: dict[tuple[str, str], dict] = {}
    for target in base_targets:
        market, symbol = resolve_akshare_market_symbol(format_market_symbol(target["market"], target["symbol"]))
        targets_by_key[(market, symbol)] = {"market": market, "symbol": symbol, "name": target["name"], "priority": 0}

    if include_market_kline:
        with connect_market_data_db() as conn:
            rows = conn.execute(
                """
                SELECT
                    k.market,
                    k.symbol,
                    COALESCE(MAX(k.name), '') AS name,
                    MAX(k.time_key) AS latest_daily_date,
                    MAX(i.trade_date) AS latest_intraday_date,
                    COUNT(*) AS daily_rows
                FROM market_kline AS k
                LEFT JOIN market_intraday AS i
                  ON i.provider = k.provider
                 AND i.market = k.market
                 AND i.symbol = k.symbol
                 AND i.period = '1'
                WHERE k.provider = ?
                  AND k.ktype = 'daily'
                  AND k.time_key GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*'
                GROUP BY k.market, k.symbol
                """,
                (MARKET_DATA_PROVIDER_AKSHARE,),
            ).fetchall()
        for row in rows:
            market = str(row["market"] or "")
            symbol = str(row["symbol"] or "")
            if not market or not symbol:
                continue
            latest_daily_date = str(row["latest_daily_date"] or "")[:10]
            latest_intraday_date = str(row["latest_intraday_date"] or "")[:10]
            has_recent_intraday = bool(latest_intraday_date and latest_intraday_date >= latest_daily_date)
            is_cn_fund = market in {"SH", "SZ"} and symbol.startswith(("15", "16", "50", "51", "52", "56", "58"))
            priority = 1 if is_cn_fund else 2
            if latest_intraday_date:
                priority += 2
            if has_recent_intraday:
                priority += 3
            key = (market, symbol)
            targets_by_key.setdefault(
                key,
                {
                    "market": market,
                    "symbol": symbol,
                    "name": str(row["name"] or ""),
                    "priority": priority,
                    "latest_daily_date": latest_daily_date,
                    "latest_intraday_date": latest_intraday_date,
                    "daily_rows": int(row["daily_rows"] or 0),
                },
            )

    targets = sorted(
        targets_by_key.values(),
        key=lambda item: (
            int(item.get("priority") or 99),
            str(item.get("latest_intraday_date") or ""),
            -int(item.get("daily_rows") or 0),
            str(item.get("market") or ""),
            str(item.get("symbol") or ""),
        ),
    )
    if limit is not None and limit > 0:
        targets = targets[:limit]
    return targets


def get_akshare_market_history(market: str='SZ', symbol: str='159278', name: str='机器人PH', period: str='daily', start_date: str='2025-08-12', end_date: str | None=None, adjust: str='', refresh: bool=False):
    if not refresh and period in {"daily", "weekly", "monthly"}:
        cached = read_cached_akshare_history(
            symbol=symbol,
            market=market,
            name=name,
            period=period,
            start_date=start_date,
            end_date=end_date,
            adjust=adjust,
        )
        if cached is not None:
            return serialize_akshare_stock_history(cached)

    try:
        history = fetch_akshare_stock_history(
            market=market,
            symbol=symbol,
            name=name,
            period=period,
            start_date=start_date,
            end_date=end_date,
            adjust=adjust,
        )
        if not history.rows:
            qlib_cached = _read_qlib_source_history(
                market=market,
                symbol=symbol,
                name=name,
                period=period,
                start_date=start_date,
                end_date=end_date,
                adjust=adjust,
            )
            if qlib_cached is not None and qlib_cached.rows:
                return serialize_akshare_stock_history(qlib_cached)
        if history.period in {"daily", "weekly", "monthly"}:
            cache_akshare_history(history)
        return serialize_akshare_stock_history(history)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        if period in {"daily", "weekly", "monthly"}:
            cached = read_cached_akshare_history(
                symbol=symbol,
                market=market,
                name=name,
                period=period,
                start_date=start_date,
                end_date=end_date,
                adjust=adjust,
            )
            if cached is not None:
                return serialize_akshare_stock_history(cached)
        qlib_cached = _read_qlib_source_history(
            market=market,
            symbol=symbol,
            name=name,
            period=period,
            start_date=start_date,
            end_date=end_date,
            adjust=adjust,
        )
        if qlib_cached is not None and qlib_cached.rows:
            return serialize_akshare_stock_history(qlib_cached)
        return serialize_akshare_stock_history(
            _build_akshare_history_error_result(
                market=market,
                symbol=symbol,
                name=name,
                start_date=start_date,
                end_date=end_date,
                period=period,
                adjust=adjust,
                error=exc,
            )
        )


def get_akshare_market_intraday(market: str='SZ', symbol: str='159278', name: str='机器人PH', trade_date: str | None=None, period: str='1', day_count: int=1, refresh: bool=False):
    market_code, normalized_symbol = resolve_akshare_market_symbol(format_market_symbol(market, symbol))
    latest_trade_date = read_latest_persisted_history_date(
        market=market_code,
        symbol=normalized_symbol,
    )
    requested_trade_date = akshare_date_to_iso(trade_date) if trade_date else ""
    today = _intraday_today_iso()
    target_trade_date = requested_trade_date or (
        today if _is_intraday_weekday(today) else latest_trade_date
    )
    should_fetch_live = bool(refresh or (not requested_trade_date and target_trade_date == today and _is_intraday_weekday(today)))

    def serialize_with_target(intraday: AkshareEtfIntraday) -> dict:
        payload = serialize_akshare_etf_intraday(intraday)
        payload["target_trade_date"] = target_trade_date or intraday.trade_date
        payload["display_trade_date"] = intraday.trade_date
        return payload

    if not should_fetch_live:
        cached = read_persisted_akshare_intraday(
            market=market,
            symbol=symbol,
            name=name,
            trade_date=requested_trade_date or target_trade_date or trade_date,
            period=period,
            day_count=day_count,
        )
        if cached is not None:
            if not requested_trade_date and latest_trade_date and cached.trade_date < latest_trade_date:
                return serialize_with_target(
                    AkshareEtfIntraday(
                        provider=cached.provider,
                        market=cached.market,
                        symbol=cached.symbol,
                        name=cached.name,
                        period=cached.period,
                        trade_date=cached.trade_date,
                        rows=cached.rows,
                        error=f"目标交易日 {latest_trade_date} 分时数据尚未持久化，当前显示最近已持久化交易日 {cached.trade_date}",
                    )
                )
            return serialize_with_target(cached)
        return serialize_with_target(
            AkshareEtfIntraday(
                provider="market-data",
                market=market_code,
                symbol=normalized_symbol,
                name=name,
                period=period,
                trade_date=target_trade_date,
                rows=(),
                error=(
                    f"本地暂无目标交易日 {target_trade_date} 分时持久化数据；可点补下载尝试拉取并落库"
                    if target_trade_date
                    else "本地暂无分时持久化数据；可点补下载尝试拉取并落库"
                ),
            )
        )

    try:
        intraday = fetch_akshare_etf_intraday(
            market=market,
            symbol=symbol,
            name=name,
            trade_date=requested_trade_date or target_trade_date or latest_trade_date or None,
            period=period,
            day_count=day_count,
        )
        if intraday.rows:
            persist_akshare_intraday(intraday)
            return serialize_with_target(intraday)
        return serialize_with_target(
            AkshareEtfIntraday(
                provider="akshare-empty",
                market=intraday.market,
                symbol=intraday.symbol,
                name=intraday.name,
                period=intraday.period,
                trade_date=intraday.trade_date,
                rows=(),
                error=f"AKShare 未返回 {intraday.trade_date} 分时数据",
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        cached = read_persisted_akshare_intraday(
            market=market,
            symbol=symbol,
            name=name,
            trade_date=requested_trade_date or target_trade_date or latest_trade_date or trade_date,
            period=period,
            day_count=day_count,
        )
        if cached is not None:
            return serialize_with_target(
                AkshareEtfIntraday(
                    provider=cached.provider,
                    market=cached.market,
                    symbol=cached.symbol,
                    name=cached.name,
                    period=cached.period,
                    trade_date=cached.trade_date,
                    rows=cached.rows,
                    error=str(exc),
                )
            )
        if not requested_trade_date:
            fallback_cached = read_persisted_akshare_intraday(
                market=market,
                symbol=symbol,
                name=name,
                trade_date=None,
                period=period,
                day_count=day_count,
            )
            if fallback_cached is not None:
                target_date = latest_trade_date or fallback_cached.trade_date
                return serialize_with_target(
                    AkshareEtfIntraday(
                        provider=fallback_cached.provider,
                        market=fallback_cached.market,
                        symbol=fallback_cached.symbol,
                        name=fallback_cached.name,
                        period=fallback_cached.period,
                        trade_date=fallback_cached.trade_date,
                        rows=fallback_cached.rows,
                        error=f"补下载目标交易日 {target_date} 分时失败，当前显示最近已持久化交易日 {fallback_cached.trade_date}：{exc}",
                    )
                )
        return serialize_with_target(
            AkshareEtfIntraday(
                provider="akshare-error",
                market=market_code,
                symbol=normalized_symbol,
                name=name,
                period=period,
                trade_date=requested_trade_date or target_trade_date or latest_trade_date or "",
                rows=(),
                error=(
                    f"本地暂无目标交易日 {target_trade_date} 分时持久化数据；补下载失败：{exc}"
                    if target_trade_date
                    else str(exc)
                ),
            )
        )


def _intraday_today_iso() -> str:
    return dt.date.today().isoformat()


def _is_intraday_weekday(value: str) -> bool:
    try:
        return dt.date.fromisoformat(value[:10]).weekday() < 5
    except ValueError:
        return False


def persist_akshare_intraday(intraday: AkshareEtfIntraday) -> None:
    market, symbol = resolve_akshare_market_symbol(format_market_symbol(intraday.market, intraday.symbol))
    fallback_trade_date = akshare_date_to_iso(intraday.trade_date)
    rows_by_trade_date: dict[str, list[dict]] = {}
    for row in intraday.rows:
        row_trade_date = akshare_date_to_iso(row.time[:10]) or fallback_trade_date
        if not row_trade_date:
            continue
        rows_by_trade_date.setdefault(row_trade_date, []).append(
            {
            "time_key": row.time,
            "trade_date": row_trade_date,
            "open": row.open,
            "close": row.close,
            "high": row.high,
            "low": row.low,
            "volume": row.volume,
            "turnover": row.amount,
            "average_price": row.average_price,
            "raw_symbol": row.symbol,
            }
        )
    with connect_market_data_db() as conn:
        for trade_date, rows in rows_by_trade_date.items():
            target = MarketHistoryTarget(
                market=market,
                symbol=symbol,
                provider_code=symbol,
                name=intraday.name,
                sources=("akshare:intraday",),
                first_trade_date=trade_date,
                start_date=trade_date,
                end_date=trade_date,
            )
            upsert_intraday_rows(
                conn,
                provider=MARKET_DATA_PROVIDER_AKSHARE,
                target=target,
                period=intraday.period,
                trade_date=trade_date,
                rows=rows,
            )


def read_persisted_akshare_intraday(
    *,
    market: str,
    symbol: str,
    name: str,
    trade_date: str | None,
    period: str,
    day_count: int,
) -> AkshareEtfIntraday | None:
    market_code, normalized_symbol = resolve_akshare_market_symbol(format_market_symbol(market, symbol))
    normalized_period = str(period or "1")
    normalized_day_count = max(1, min(int(day_count or 1), 5))
    requested_trade_date = akshare_date_to_iso(trade_date) if trade_date else ""

    with connect_market_data_db() as conn:
        if requested_trade_date:
            trade_dates = [requested_trade_date]
        else:
            date_rows = conn.execute(
                """
                SELECT DISTINCT trade_date
                FROM market_intraday
                WHERE provider = ?
                  AND market = ?
                  AND symbol = ?
                  AND period = ?
                ORDER BY trade_date DESC
                LIMIT ?
                """,
                (
                    MARKET_DATA_PROVIDER_AKSHARE,
                    market_code,
                    normalized_symbol,
                    normalized_period,
                    normalized_day_count,
                ),
            ).fetchall()
            trade_dates = [str(row["trade_date"] or "") for row in reversed(date_rows) if row["trade_date"]]
        if not trade_dates:
            return None

        rows = conn.execute(
            f"""
            SELECT *
            FROM market_intraday
            WHERE provider = ?
              AND market = ?
              AND symbol = ?
              AND period = ?
              AND trade_date IN ({",".join("?" for _ in trade_dates)})
            ORDER BY time_key
            """,
            (
                MARKET_DATA_PROVIDER_AKSHARE,
                market_code,
                normalized_symbol,
                normalized_period,
                *trade_dates,
            ),
        ).fetchall()

    if not rows:
        return None

    intraday_rows = [
        AkshareEtfIntradayRow(
            time=str(row["time_key"] or ""),
            symbol=normalized_symbol,
            open=row["open"],
            close=row["close"],
            high=row["high"],
            low=row["low"],
            volume=row["volume"],
            amount=row["turnover"],
            average_price=row["average_price"],
        )
        for row in rows
    ]
    return AkshareEtfIntraday(
        provider="market-data",
        market=market_code,
        symbol=normalized_symbol,
        name=name.strip() or str(rows[-1]["name"] or ""),
        period=normalized_period,
        trade_date=str(rows[-1]["trade_date"] or ""),
        rows=tuple(intraday_rows),
    )


def read_latest_persisted_history_date(*, market: str, symbol: str) -> str:
    with connect_market_data_db() as conn:
        row = conn.execute(
            """
            SELECT MAX(time_key) AS max_time_key
            FROM market_kline
            WHERE provider = ?
              AND market = ?
              AND symbol = ?
              AND ktype = 'daily'
              AND time_key GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*'
            """,
            (MARKET_DATA_PROVIDER_AKSHARE, market, symbol),
        ).fetchone()
    return str(row["max_time_key"] or "")[:10] if row else ""


def cache_akshare_history(history: AkshareStockHistory) -> None:
    market, symbol = resolve_akshare_market_symbol(format_market_symbol(history.market, history.symbol))
    target = MarketHistoryTarget(
        market=market,
        symbol=symbol,
        provider_code=symbol,
        name=history.name,
        sources=("akshare:history",),
        first_trade_date=history.start_date,
        start_date=akshare_date_to_iso(history.start_date),
        end_date=akshare_date_to_iso(history.end_date),
    )
    rows = [
        {
            "time_key": row.date,
            "date": row.date,
            "open": row.open,
            "close": row.close,
            "high": row.high,
            "low": row.low,
            "volume": row.volume,
            "turnover": row.amount,
            "turnover_rate": row.turnover_rate,
            "change_rate": row.change_percent,
            "change_amount": row.change_amount,
            "amplitude": row.amplitude,
            "raw_symbol": row.symbol,
        }
        for row in history.rows
    ]
    with connect_market_data_db() as conn:
        upsert_kline_rows(
            conn,
            provider=MARKET_DATA_PROVIDER_AKSHARE,
            target=target,
            ktype=normalize_ktype(history.period),
            autype=normalize_autype(history.adjust),
            rows=rows,
            provisional_date=target.end_date,
        )


def read_cached_akshare_history(
    *,
    market: str,
    symbol: str,
    name: str,
    period: str,
    start_date: str,
    end_date: str | None,
    adjust: str,
) -> AkshareStockHistory | None:
    market, normalized_symbol = resolve_akshare_market_symbol(format_market_symbol(market, symbol))
    normalized_period = normalize_ktype(period)
    normalized_adjust = normalize_autype(adjust)
    start_iso = akshare_date_to_iso(start_date)
    end_iso = akshare_date_to_iso(end_date) if end_date else None
    query = """
        SELECT *
        FROM market_kline
        WHERE provider = ?
          AND market = ?
          AND symbol = ?
          AND ktype = ?
          AND autype = ?
          AND time_key >= ?
    """
    params: list[object] = [
        MARKET_DATA_PROVIDER_AKSHARE,
        market,
        normalized_symbol,
        normalized_period,
        normalized_adjust,
        start_iso,
    ]
    if end_iso:
        query += " AND time_key <= ?"
        params.append(end_iso)
    query += " ORDER BY time_key"

    with connect_market_data_db() as conn:
        rows = conn.execute(query, params).fetchall()
    if not rows:
        return None

    cached_history_rows: list[AkshareStockHistoryRow] = []
    for row in rows:
        open_price, close_price, high_price, low_price = _normalize_ohlc_prices(
            row["open"],
            row["close"],
            row["high"],
            row["low"],
        )
        cached_history_rows.append(
            AkshareStockHistoryRow(
                date=str(row["time_key"] or "")[:10],
                symbol=normalized_symbol,
                open=open_price,
                close=close_price,
                high=high_price,
                low=low_price,
                volume=row["volume"],
                amount=row["turnover"],
                amplitude=None,
                change_percent=row["change_rate"],
                change_amount=None,
                turnover_rate=row["turnover_rate"],
            )
        )

    return AkshareStockHistory(
        provider="akshare-cache",
        market=market,
        symbol=normalized_symbol,
        name=name.strip() or str(rows[-1]["name"] or ""),
        period=normalized_period,
        adjust="" if normalized_adjust == "none" else normalized_adjust,
        start_date=start_iso.replace("-", ""),
        end_date=(end_iso or str(rows[-1]["time_key"])[:10]).replace("-", ""),
        rows=tuple(cached_history_rows),
    )


def resolve_akshare_market_symbol(symbol: str) -> tuple[str, str]:
    text = str(symbol or "").strip()
    market = ""
    if "." in text:
        market, text = text.split(".", 1)
    normalized = normalize_market_code(market, text)
    if normalized is None:
        raise ValueError("股票代码不能为空")
    return normalized


def format_market_symbol(market: str, symbol: str) -> str:
    text = str(symbol or "").strip()
    return text if "." in text else f"{market}.{text}"


def akshare_date_to_iso(value: str | None) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) == 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return text[:10]
