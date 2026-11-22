"""Read the USD wallet balance used by OriginCoder's key usage page."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from urllib.parse import urlsplit

import requests
from filelock import FileLock

from backend.core.ai.providers.balances import (
    get_provider_balance_snapshot_path,
    record_balance,
    record_balance_error,
)

PROVIDER_ID = "origincoder"
ORIGINCODER_BALANCE_TASK_KEY = "origincoder_daily_balance"
ORIGINCODER_BALANCE_JOB_TYPE = "ai.origincoder-balance"
ORIGINCODER_BALANCE_TIME = "00:00"


def resolve_origincoder_key() -> str:
    key = os.getenv("ORIGINCODER_API_KEY", "").strip()
    if key:
        return key

    # Re-read the active Claude Code configuration on every check. A switch
    # to another gateway must never send its credentials to OriginCoder.
    path = Path.home() / ".claude" / "settings.json"
    try:
        settings = json.loads(path.read_text(encoding="utf-8-sig"))
        env = settings.get("env") or {}
        base = urlsplit(env.get("ANTHROPIC_BASE_URL") or "")
        if base.scheme == "https" and base.hostname == "origincoder.com":
            return str(env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY") or "").strip()
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return ""


def read_origincoder_balance(api_key: str) -> float:
    try:
        response = requests.get(
            "https://origincoder.com/v1/usage",
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=15,
            allow_redirects=False,
        )
    except requests.RequestException:
        raise ValueError("OriginCoder 余额查询连接失败") from None
    if response.status_code != 200:
        raise ValueError(f"OriginCoder 余额查询失败（HTTP {response.status_code}）")
    try:
        payload = response.json()
        balance = payload.get("balance")
        if payload.get("isValid") is not False and payload.get("unit") == "USD" and (
            type(balance) in (float, int) and math.isfinite(balance)
        ):
            return float(balance)
    except (ValueError, AttributeError, OverflowError):
        pass
    raise ValueError("OriginCoder 未返回有效的美元钱包余额，请检查 Key 的计费类型")


def collect_origincoder_balance() -> dict:
    path = get_provider_balance_snapshot_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # The manual refresh and the daily worker share this lock across processes.
    with FileLock(str(path.with_name("origincoder.collect.lock")), timeout=20):
        try:
            key = resolve_origincoder_key()
            if not key:
                raise ValueError("未找到 OriginCoder API Key，请检查 Claude Code 配置或 ORIGINCODER_API_KEY")
            balance = read_origincoder_balance(key)
        except ValueError as exc:
            return record_balance_error(PROVIDER_ID, str(exc))
        return record_balance(PROVIDER_ID, f"${balance:.2f}", low=balance < 1)
