"""Per-provider balance shown on the Lingnet combos page.

Providers with an existing quota collector (DeepSeek, hahamodel, OpenCode Go,
OpenAI API credits) are mapped from their latest snapshot. OpenRouter, AIHubMix
and 302.AI are read here with the provider's own API key; each provider keeps
its last successful reading when a later probe fails.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import requests
from filelock import FileLock

from backend.core.settings import get_settings

_TIMEOUT_SECONDS = 20.0
_LOW_USD = 1.0
_LOW_CNY = 5.0
_LOW_PERCENT = 10

# provider id → (host suffix, top-up / usage page)
BALANCE_PAGES = {
    "deepseek": ("deepseek.com", "https://platform.deepseek.com/usage"),
    "hahamodel": ("hahamodel.com", "https://hahamodel.com/profile"),
    "opencode-go": ("opencode.ai", "https://opencode.ai/workspace"),
    "openai": ("api.openai.com", "https://platform.openai.com/settings/organization/billing/overview"),
    "openrouter": ("openrouter.ai", "https://openrouter.ai/settings/credits"),
    "aihubmix": ("aihubmix.com", "https://aihubmix.com/statistics"),
    "302ai": ("302.ai", "https://dash.302.ai/charge"),
    "origincoder": ("origincoder.com", "https://origincoder.com/keys"),
    # 百炼由 iMac 每天爬费用页后用 record 命令推送
    "bailian": ("aliyuncs.com", "https://billing-cost.console.aliyun.com/home"),
}


def get_provider_balance_snapshot_path() -> Path:
    return get_settings().data_dir / "codex" / "provider_balances.json"


def _state_lock() -> FileLock:
    return FileLock(str(get_provider_balance_snapshot_path()) + ".lock", timeout=30)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")
    temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp_path, path)


def _usd(value: float) -> dict[str, Any]:
    return {"text": f"${value:.2f}", "low": value < _LOW_USD}


def _get_json(url: str, api_key: str) -> dict[str, Any]:
    response = requests.get(
        url,
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        timeout=_TIMEOUT_SECONDS,
    )
    if response.status_code >= 400:
        try:
            message = response.json().get("error", {}).get("message") or ""
        except (ValueError, AttributeError):
            message = ""
        raise RuntimeError(f"HTTP {response.status_code} {message}".strip())
    payload = response.json()
    return payload if isinstance(payload, dict) else {}


def read_openrouter_balance(api_key: str) -> dict[str, Any]:
    data = _get_json("https://openrouter.ai/api/v1/credits", api_key).get("data") or {}
    return _usd(float(data["total_credits"]) - float(data["total_usage"]))


def read_aihubmix_balance(api_key: str) -> dict[str, Any]:
    # OpenAI 风格计费：hard_limit_usd 为美元总额度，total_usage 单位为美分
    subscription = _get_json("https://aihubmix.com/dashboard/billing/subscription", api_key)
    usage = _get_json("https://aihubmix.com/dashboard/billing/usage", api_key)
    return _usd(float(subscription["hard_limit_usd"]) - float(usage["total_usage"]) / 100)


def read_302ai_balance(api_key: str) -> dict[str, Any]:
    # 需要该 Key 在 302.AI 后台开启「用于系统管理」权限
    data = _get_json("https://api.302.ai/dashboard/balance", api_key).get("data") or {}
    return _usd(float(data["balance"]))


KEY_COLLECTORS: dict[str, Callable[[str], dict[str, Any]]] = {
    "openrouter": read_openrouter_balance,
    "aihubmix": read_aihubmix_balance,
    "302ai": read_302ai_balance,
}


def collect_provider_balance_snapshots(resolve_key: Callable[[str], str]) -> dict[str, Any]:
    """Read every key-based provider; failures are recorded without dropping the last reading."""
    readings: dict[str, dict[str, Any]] = {}
    errors: dict[str, str] = {}
    for provider_id, read in KEY_COLLECTORS.items():
        try:
            api_key = resolve_key(provider_id)
            if not api_key:
                continue
            readings[provider_id] = {**read(api_key), "observed_at": int(dt.datetime.now().timestamp()), "error": ""}
        except Exception as exc:  # noqa: BLE001 - 单家失败只记录，保留上次读数
            readings[provider_id] = {"error": str(exc)[:300]}
            errors[provider_id] = readings[provider_id]["error"]
    # 只合并本次采集的几家；外部推送的条目（如百炼）原样保留
    providers = _update_providers(lambda providers: {
        provider_id: {**(providers.get(provider_id) or {}), **reading} for provider_id, reading in readings.items()
    })
    return {"providers": providers, "errors": errors}


def _update_providers(change: Callable[[dict[str, Any]], dict[str, Any | None]]) -> dict[str, Any]:
    """Merge ``change(providers)`` into the stored providers; ``None`` removes an entry."""
    path = get_provider_balance_snapshot_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _state_lock():
        state = _read_json(path)
        providers = state.get("providers") if isinstance(state.get("providers"), dict) else {}
        for provider_id, entry in change(providers).items():
            if entry is None:
                providers.pop(provider_id, None)
            else:
                providers[provider_id] = entry
        _write_json(path, {"version": 1, "providers": providers})
    return providers


def record_balance(provider_id: str, text: str, low: bool = False) -> dict[str, Any]:
    """Store a balance read elsewhere (e.g. a browser scrape on another device)."""
    entry = {"text": text, "low": bool(low), "observed_at": int(dt.datetime.now().timestamp()), "error": ""}
    _update_providers(lambda providers: {provider_id: entry})
    return entry


def read_recorded_balance(provider_id: str) -> dict[str, Any]:
    """Return a recorded balance including its latest collection error."""
    return (_read_json(get_provider_balance_snapshot_path()).get("providers") or {}).get(provider_id) or {}


def record_balance_error(provider_id: str, error: str) -> dict[str, Any]:
    """Retain the last successful display and timestamp on collection failure."""
    return _update_providers(lambda providers: {
        provider_id: {**(providers.get(provider_id) or {}), "error": error},
    })[provider_id]


def clear_balance(provider_id: str) -> None:
    _update_providers(lambda providers: {provider_id: None})


def _unix(raw: Any) -> int | None:
    try:
        value = dt.datetime.fromisoformat(str(raw or "").strip())
    except ValueError:
        return None
    return int(value.timestamp())


def _deepseek_balance() -> dict[str, Any] | None:
    from backend.core.ai.providers.deepseek_balance import load_deepseek_balance_snapshot

    snapshot = load_deepseek_balance_snapshot()
    balances = (snapshot.get("payload") or {}).get("balances") or []
    item = next((b for b in balances if b.get("currency") == "CNY"), balances[0] if balances else None)
    if not item:
        return None
    value = float(item.get("total_balance") or 0)
    symbol = "¥" if item.get("currency") == "CNY" else "$"
    result = {"text": f"{symbol}{value:.2f}", "low": value < _LOW_CNY, "observed_at": _unix(snapshot.get("observed_at"))}
    # 附上官方闲忙时段，供组合页 DS 卡片直接展示
    try:
        from backend.core.ai.providers.deepseek_pricing import deepseek_phase_status

        result.update(deepseek_phase_status())
    except Exception:  # noqa: BLE001 - 闲忙状态失败不影响余额展示
        pass
    return result


def _hahamodel_balance() -> dict[str, Any] | None:
    from backend.core.ai.providers.hahamodel_usage import load_hahamodel_snapshot

    snapshot = load_hahamodel_snapshot()
    payload = snapshot.get("payload") or {}
    if payload.get("balance") is None:
        return None
    return {**_usd(float(payload["balance"])), "observed_at": _unix(snapshot.get("observed_at"))}


def opencode_balance_for(credential_id: str) -> dict[str, Any] | None:
    """One credential's tightest window, used by resource cards and Lingnet."""

    from backend.core.ai.providers.opencode_usage import load_opencode_usage_snapshot

    snapshot = load_opencode_usage_snapshot(credential_id=credential_id)
    windows = [
        w for w in (snapshot.get("payload") or {}).get("windows") or []
        if isinstance(w.get("remaining_percent"), (int, float))
    ]
    if not windows:
        return None
    # 额度制：显示最紧的那个窗口
    tightest = min(windows, key=lambda w: w["remaining_percent"])
    percent = int(tightest["remaining_percent"])
    return {
        "text": f"{tightest.get('label') or ''}剩 {percent}%".strip(),
        "low": percent <= _LOW_PERCENT,
        "observed_at": _unix(snapshot.get("observed_at")),
    }


def _opencode_balance() -> dict[str, Any] | None:
    # Provider-level fallback uses the legacy branch; resource_service replaces
    # it with each credential's own reading for Go1/Go2 cards.
    return opencode_balance_for("")


def _openai_balance() -> dict[str, Any] | None:
    from backend.core.ai.providers.openai_credit_usage import get_openai_credit_usage

    usage = get_openai_credit_usage()
    if usage.get("balance") is None:
        return None
    return {**_usd(float(usage["balance"])), "observed_at": _unix(usage.get("observed_at"))}


SNAPSHOT_READERS: dict[str, Callable[[], dict[str, Any] | None]] = {
    "deepseek": _deepseek_balance,
    "hahamodel": _hahamodel_balance,
    "opencode-go": _opencode_balance,
    "openai": _openai_balance,
}


def balance_provider_for(base_url: str) -> str | None:
    host = (urlparse(base_url or "").hostname or "").lower()
    for provider_id, (suffix, _url) in BALANCE_PAGES.items():
        if host == suffix or host.endswith(f".{suffix}"):
            return provider_id
    return None


def read_provider_balances() -> dict[str, dict[str, Any]]:
    """provider id → {text, observed_at, url, low}; providers without a reading are omitted."""
    balances: dict[str, dict[str, Any]] = {}
    for provider_id, read in SNAPSHOT_READERS.items():
        try:
            balance = read()
        except Exception:  # noqa: BLE001 - 快照损坏时该家留空
            balance = None
        if balance:
            balances[provider_id] = balance
    stored = _read_json(get_provider_balance_snapshot_path()).get("providers") or {}
    for provider_id, entry in stored.items():
        if isinstance(entry, dict) and entry.get("text"):
            balances[provider_id] = {key: entry.get(key) for key in ("text", "low", "observed_at")}
    for provider_id, balance in balances.items():
        balance["url"] = BALANCE_PAGES.get(provider_id, ("", ""))[1]
    return balances


def main(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="灵网 AI 搭配页的供应余额")
    commands = parser.add_subparsers(dest="command", required=True)
    record = commands.add_parser("record", help="写入一家的余额，如 record bailian ¥20.00")
    record.add_argument("provider_id")
    record.add_argument("text", help="人看的短串；终端不便输入符号时可写 CNY20.00 / USD3.20")
    record.add_argument("--low", action="store_true", help="快用完")
    clear = commands.add_parser("clear", help="删除一家的余额")
    clear.add_argument("provider_id")
    args = parser.parse_args(argv)
    if args.command == "record":
        text = re.sub(r"^USD\s*", "$", re.sub(r"^CNY\s*", "¥", args.text.strip()))
        print(json.dumps({args.provider_id: record_balance(args.provider_id, text, args.low)}, ensure_ascii=False))
    else:
        clear_balance(args.provider_id)
        print(json.dumps({args.provider_id: None}))


if __name__ == "__main__":
    main()
