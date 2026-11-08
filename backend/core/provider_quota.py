"""额度页和灵网共用的只读快照。读取不触发浏览器采集，不读取供应商 Key。"""
from __future__ import annotations

import datetime as dt
from typing import Any


def read_quota_data(provider: str) -> dict[str, Any]:
    """provider 是额度来源，区分 ChatGPT 账号 codex 与 OpenAI API openai。"""
    if provider == "codex":
        from backend.core.codex.weekly_quota import (
            load_codex_quota_snapshot, build_codex_general_quota_window, list_codex_weekly_quota_snapshots,
        )
        snapshot = load_codex_quota_snapshot()
        window = build_codex_general_quota_window(snapshot["groups"], list_codex_weekly_quota_snapshots())
        points = window.get("points") or []
        return {"groups": snapshot["groups"], "general_window": window,
                "observed_at": snapshot["observed_at"] or (points[-1]["at"] if points else ""),
                "error": "" if snapshot["groups"] or points else "尚未采集额度"}
    if provider == "openai":
        from backend.core.openai_credit_usage import get_openai_credit_usage
        return get_openai_credit_usage()
    if provider == "opencode":
        from backend.core.opencode_usage import load_opencode_usage_snapshot, build_opencode_monthly_window, read_opencode_usage_history
        snapshot = load_opencode_usage_snapshot()
        payload = snapshot["payload"]
        return {**payload, "observed_at": snapshot["observed_at"],
                "error": snapshot.get("last_error") or payload.get("error", ""),
                "monthly_window": build_opencode_monthly_window(payload, read_opencode_usage_history()) if payload else None}
    if provider == "deepseek":
        from backend.core.deepseek_balance import (
            load_deepseek_balance_snapshot, build_deepseek_balance_window, read_deepseek_balance_history, total_balance_value,
        )
        snapshot = load_deepseek_balance_snapshot()
        payload = snapshot["payload"]
        return {**payload, "observed_at": snapshot["observed_at"], "total_window": build_deepseek_balance_window(
            read_deepseek_balance_history(), latest_value=total_balance_value(payload), latest_at=snapshot["observed_at"],
        ) if payload else None}
    if provider == "hahamodel":
        from backend.core.hahamodel_usage import load_hahamodel_snapshot, read_hahamodel_daily_usage
        from backend.core.hahamodel_errors import read_codehub_errors
        snapshot = load_hahamodel_snapshot()
        observed = snapshot["observed_at"]
        return {**snapshot["payload"], "observed_at": observed,
                "daily_usage": read_hahamodel_daily_usage(observed_at=observed) if snapshot["payload"].get("source") == "account" else [],
                "codehub_errors": read_codehub_errors()["days"][-14:]}
    from backend.core.provider_balances import read_provider_balances
    balance = read_provider_balances().get(provider) or {}
    return {"balance_text": balance.get("text", ""), "observed_at": balance.get("observed_at"),
            "url": balance.get("url", ""), "error": "" if balance else "该供应尚未提供额度数据"}


def resource_quota(resource_id: str, resources: list[dict[str, Any]]) -> dict[str, Any] | None:
    """用资源元数据匹配额度来源；未知账号不映射成 Codex，多 Key 行明确展示供应账户口径。"""
    from backend.core.provider_balances import balance_provider_for

    if resource_id == "account:codex":
        provider, label = "codex", "ChatGPT 账号额度"
    else:
        item = next((r for r in resources if r["id"] == resource_id), None)
        if not item:
            return None
        provider = balance_provider_for(item.get("base_url", "")) or ""
        provider = {"opencode-go": "opencode"}.get(provider, provider)
        label = item.get("label") or resource_id
        # 当前采集器按供应账户采集。多 Key 行沿用账户快照，并在详情标明口径。
    data = read_quota_data(provider)
    observed = data.get("observed_at")
    try:
        stamp = float(observed) if isinstance(observed, (int, float)) else dt.datetime.fromisoformat(observed).timestamp()
        stale = dt.datetime.now().timestamp() - stamp > 2 * 3600
    except (TypeError, ValueError):
        stale = True
    return {"resource": resource_id, "provider": provider, "label": label,
            "scope": "账号" if resource_id.startswith("account:") else "供应账户",
            "data": data, "stale": stale}
