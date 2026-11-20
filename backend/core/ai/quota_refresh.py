"""Hourly quota collection shared by the runtime job and the quota page."""
from __future__ import annotations

import logging

from sqlmodel import Session

from backend.core.codex.official_setup import PROVIDER_ID, read_existing_deepseek_token
from backend.core.codex.weekly_quota import collect_codex_quota_snapshot
from backend.core.ai.providers.deepseek_balance import collect_deepseek_balance_snapshot
from backend.core.ai.providers.hahamodel_usage import collect_hahamodel_usage_snapshot
from backend.core.ai.providers.opencode_usage import collect_opencode_usage_snapshot
from backend.core.ai.providers.openai_credit_usage import collect_openai_credit_snapshot
from backend.core.ai.system_resources import SystemAiResourceError, resolve_system_ai_resource

AI_QUOTA_REFRESH_TASK_KEY = "ai_quota_refresh"
HAHAMODEL_BALANCE_TASK_KEY = 'hahamodel_daily_balance'
logger = logging.getLogger(__name__)


def resolve_deepseek_key(session: Session) -> str:
    try:
        runtime = resolve_system_ai_resource(session=session, provider_id=PROVIDER_ID)
        key = str(runtime.get("api_key") or "").strip()
    except SystemAiResourceError:
        key = ""
    if key:
        return key
    return read_existing_deepseek_token()


def collect_provider_balances() -> None:
    """灵网 AI 搭配页的按 Key 余额；单家失败只记在快照里，不让整次任务重试。"""
    try:
        from backend.core.ai.providers.balances import collect_provider_balance_snapshots
        from backend.core.ai.resource_service import provider_api_key

        collect_provider_balance_snapshots(provider_api_key)
    except Exception:  # noqa: BLE001
        logger.exception("按 Key 余额采集失败")


def collect_ai_quota_snapshots() -> dict:
    """Collect all providers; any failed reading fails the job for scheduler retry.

    Successful providers still persist their snapshots when another provider fails.
    Collectors preserve the last successful snapshot on a failed probe.
    """
    from backend.db import engine

    def collect_deepseek():
        with Session(engine) as session:
            key = resolve_deepseek_key(session)
        return collect_deepseek_balance_snapshot(key)

    results = {}
    errors = []
    collect_provider_balances()
    for provider, collect in (
        ("Codex", collect_codex_quota_snapshot),
        ("OpenCode Go", collect_opencode_usage_snapshot),
        ("DeepSeek", collect_deepseek),
        ("OpenAI API", collect_openai_credit_snapshot),
    ):
        try:
            snapshot = collect()
            if snapshot.get('skipped'):
                continue
            payload = snapshot.get("payload", snapshot)
            if payload.get("configured") is False:
                # Optional account: no credentials means nothing to collect.
                continue
            if payload.get("error") or payload.get("available") is False:
                raise RuntimeError(payload.get("error") or "额度采集不可用")
            results[provider] = snapshot.get("observed_at", "")
        except Exception as exc:
            errors.append(f"{provider}: {exc}")
    if errors:
        raise RuntimeError("；".join(errors))
    return {"observed_at": results}


def collect_hahamodel_daily_balance() -> dict:
    """One midnight account check; failures wait until tomorrow, not hourly retry."""
    snapshot = collect_hahamodel_usage_snapshot()
    if snapshot.get('skipped'):
        return snapshot
    payload = snapshot.get('payload', {})
    if payload.get('configured') is False:
        return snapshot
    if payload.get('error') or payload.get('available') is False:
        raise RuntimeError(payload.get('error') or 'hahamodel 余额采集不可用，保留缓存，次日再查')
    return snapshot
