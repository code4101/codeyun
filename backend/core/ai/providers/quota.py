"""额度页和灵网共用的只读快照。读取不触发浏览器采集，不读取供应商 Key。"""
from __future__ import annotations

import datetime as dt
import threading
import time
from typing import Any

_refresh_locks: dict[str, threading.Lock] = {}
_refresh_guard = threading.Lock()
_refresh_attempts: dict[str, float] = {}
# 同一轮汇总里多个供应常映射到同一 provider，短缓存只用来合并这些重复读取。
_QUOTA_DATA_TTL = 2.0
_quota_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_quota_cache_guard = threading.Lock()


def invalidate_quota_data(provider: str) -> None:
    """采集完成后丢弃该 provider 的快照缓存，下一次读取必须看到新结果。"""
    with _quota_cache_guard:
        _quota_cache.pop(provider, None)
        if provider == "opencode":
            # OpenCode Go keeps one cache branch per credential; a collection
            # refreshes every account, so all branches are invalidated together.
            for key in [key for key in _quota_cache if key.startswith("opencode:")]:
                _quota_cache.pop(key, None)


def cached_quota_data(provider: str) -> dict[str, Any]:
    now = time.monotonic()
    with _quota_cache_guard:
        entry = _quota_cache.get(provider)
        if entry and now - entry[0] < _QUOTA_DATA_TTL:
            return entry[1]
    data = read_quota_data(provider)
    # An empty reading usually means "not collected yet" and may become a real
    # snapshot moments later; caching it would make a forced refresh look stale.
    if data:
        with _quota_cache_guard:
            _quota_cache[provider] = (now, data)
    return data


def refresh_resource_quota(resource_id: str, resources: list[dict[str, Any]], *, force: bool = False) -> dict[str, Any] | None:
    """组合供应按需采集目标供应。复用已有采集器；同供应并发合并，一分钟内只尝试一次。"""
    snapshot = resource_quota(resource_id, resources)
    if not snapshot:
        return None
    provider = snapshot["provider"]
    # 目标快照足够新鲜时不访问官网。unknown 与 stale 都通过同一公共入口处理。
    observed = snapshot["data"].get("observed_at")
    try:
        stamp = float(observed) if isinstance(observed, (int, float)) else dt.datetime.fromisoformat(str(observed).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        stamp = 0
    if not force and time.time() - stamp < 300 and not snapshot["data"].get("error"):
        return snapshot
    with _refresh_guard:
        lock = _refresh_locks.setdefault(provider, threading.Lock())
    with lock:
        if time.monotonic() - _refresh_attempts.get(provider, -1000) < 60:
            return resource_quota(resource_id, resources)
        _refresh_attempts[provider] = time.monotonic()
        try:
            if provider == "codex":
                from backend.core.codex.weekly_quota import collect_codex_quota_snapshot
                collect_codex_quota_snapshot()
            elif provider == "opencode":
                from backend.core.ai.providers.opencode_usage import collect_opencode_usage_accounts_snapshot
                collect_opencode_usage_accounts_snapshot()
            elif provider == "deepseek":
                from backend.core.ai.quota_refresh import resolve_deepseek_key
                from backend.core.ai.providers.deepseek_balance import collect_deepseek_balance_snapshot
                from backend.db import engine
                from sqlmodel import Session
                with Session(engine) as session:
                    collect_deepseek_balance_snapshot(resolve_deepseek_key(session))
            elif provider == "hahamodel":
                from backend.core.ai.providers.hahamodel_usage import collect_hahamodel_usage_snapshot
                collect_hahamodel_usage_snapshot()
            elif provider == "openai":
                from backend.core.ai.providers.openai_credit_usage import collect_openai_credit_snapshot
                collect_openai_credit_snapshot()
        except Exception:
            # 查询失败不等于没有额度；由原快照与已有实际失败证据决定。
            pass
        finally:
            invalidate_quota_data(provider)
        return resource_quota(resource_id, resources)


def read_quota_data(provider: str) -> dict[str, Any]:
    """provider 是额度来源，区分 ChatGPT 账号 codex 与 OpenAI API openai。"""
    if provider == "codex":
        from backend.core.codex.weekly_quota import (
            load_codex_quota_snapshot, build_codex_general_quota_window, build_codex_window_histories,
            list_codex_weekly_quota_snapshots,
        )
        snapshot = load_codex_quota_snapshot()
        snapshots = list_codex_weekly_quota_snapshots()
        window = build_codex_general_quota_window(snapshot["groups"], snapshots)
        points = window.get("points") or []
        return {"groups": snapshot["groups"], "general_window": window,
                "window_histories": build_codex_window_histories(snapshot["groups"], snapshots),
                "observed_at": snapshot["observed_at"] or (points[-1]["at"] if points else ""),
                "error": "" if snapshot["groups"] or points else "尚未采集额度"}
    if provider == "openai":
        from backend.core.ai.providers.openai_credit_usage import get_openai_credit_usage
        return get_openai_credit_usage()
    if provider == "opencode" or provider.startswith("opencode:"):
        from backend.core.ai.providers.opencode_usage import (
            build_opencode_monthly_window, build_opencode_window_histories,
            load_opencode_usage_snapshot, read_opencode_usage_history,
        )
        credential_id = provider.partition(":")[2]
        snapshot = load_opencode_usage_snapshot(credential_id=credential_id)
        payload = snapshot["payload"]
        histories = build_opencode_window_histories(
            payload, read_opencode_usage_history(credential_id=credential_id),
            latest_at=snapshot["observed_at"]
        ) if payload else {}
        return {**payload, "observed_at": snapshot["observed_at"],
                "error": snapshot.get("last_error") or payload.get("error", ""),
                "window_histories": histories,
                # Legacy field retained until every client uses window_histories.
                "monthly_window": histories.get("monthly") or (build_opencode_monthly_window(payload, []) if payload else None)}
    if provider == "deepseek":
        from backend.core.ai.providers.deepseek_balance import (
            load_deepseek_balance_snapshot, build_deepseek_balance_window, read_deepseek_balance_history, total_balance_value,
        )
        snapshot = load_deepseek_balance_snapshot()
        payload = snapshot["payload"]
        return {**payload, "observed_at": snapshot["observed_at"], "total_window": build_deepseek_balance_window(
            read_deepseek_balance_history(), latest_value=total_balance_value(payload), latest_at=snapshot["observed_at"],
        ) if payload else None}
    if provider == "hahamodel":
        from backend.core.ai.providers.hahamodel_usage import load_hahamodel_snapshot, read_hahamodel_daily_usage
        from backend.core.ai.providers.hahamodel_errors import read_codehub_errors
        snapshot = load_hahamodel_snapshot()
        observed = snapshot["observed_at"]
        return {**snapshot["payload"], "observed_at": observed,
                "daily_usage": read_hahamodel_daily_usage(observed_at=observed) if snapshot["payload"].get("source") == "account" else [],
                "codehub_errors": read_codehub_errors()["days"][-14:]}
    from backend.core.ai.providers.balances import read_provider_balances
    balance = read_provider_balances().get(provider) or {}
    return {"balance_text": balance.get("text", ""), "observed_at": balance.get("observed_at"),
            "url": balance.get("url", ""), "error": "" if balance else "该供应尚未提供额度数据"}


def resource_quota(resource_id: str, resources: list[dict[str, Any]]) -> dict[str, Any] | None:
    """用资源元数据匹配额度来源；未知账号不映射成 Codex，多 Key 行明确展示供应账户口径。"""
    from backend.core.ai.providers.balances import balance_provider_for

    if resource_id == "account:codex":
        provider, label = "codex", "ChatGPT 账号额度"
    else:
        item = next((r for r in resources if r["id"] == resource_id), None)
        if not item:
            return None
        provider = balance_provider_for(item.get("base_url", "")) or ""
        provider = {"opencode-go": "opencode"}.get(provider, provider)
        label = item.get("label") or resource_id
        # OpenCode Go 的同一上游类型下，Google/GitHub 登录是两个独立额度账户。
        # 资源 id 先解析到凭证，再读该凭证自己的快照分支。
    quota_key = provider
    if provider == "opencode":
        from backend.core.ai.providers.opencode_usage import find_opencode_go_account
        account = find_opencode_go_account(resource_id)
        if account:
            quota_key = f"opencode:{account['credential_id']}"
    data = cached_quota_data(quota_key)
    observed = data.get("observed_at")
    try:
        stamp = float(observed) if isinstance(observed, (int, float)) else dt.datetime.fromisoformat(observed).timestamp()
        stale = dt.datetime.now().timestamp() - stamp > 2 * 3600
    except (TypeError, ValueError):
        stale = True
    return {"resource": resource_id, "provider": provider, "label": label,
            "scope": "账号" if resource_id.startswith("account:") else "供应账户",
            "data": data, "stale": stale}
