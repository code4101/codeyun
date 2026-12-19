from __future__ import annotations

import datetime as dt
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlmodel import Session

from backend.core.access.auth import get_optional_current_user_from_token
from backend.core.access.layout_preferences import read_layout_preference, write_layout_preference
from backend.core.codex.app_processes import start_codex_app, stop_codex_processes
from backend.core.codex.app_server import CodexAppServerError
from backend.core.codex.app_state import set_current_model
from backend.core.codex.official_setup import (
    GPT_MODE,
    PROVIDER_ID,
    CodexSetupError,
    read_codex_status,
    resolve_codex_home,
)
from backend.core.codex.switch import (
    PROVIDERS as CODEX_SETUP_PROVIDERS,
    OPENAI_PROVIDER_ID,
    CodexSwitchError,
    cleanup_generated_catalogs,
    detect_provider,
    discover_opencode_models,
    drop_managed_provider_blocks,
    restore_codeyun_backup,
    switch_codex,
)
from backend.core.runtime.opencode_proxy_runtime import get_opencode_proxy_status
from backend.core.codex.weekly_quota import (
    build_codex_general_quota_window,
    build_codex_window_histories,
    collect_codex_quota_snapshot,
    describe_codex_quota_error,
    list_codex_weekly_quota_snapshots,
    load_codex_quota_snapshot,
)
from backend.core.ai.providers.deepseek_balance import (
    build_deepseek_balance_window,
    collect_deepseek_balance_snapshot,
    load_deepseek_balance_snapshot,
    read_deepseek_balance_history,
    total_balance_value,
)
from backend.core.ai.providers.hahamodel_usage import (
    read_hahamodel_daily_usage,
    read_hahamodel_aligned_history,
    build_hahamodel_weekly_window,
    collect_hahamodel_usage_snapshot,
    load_hahamodel_snapshot,
    read_hahamodel_history,
    read_hahamodel_token_config,
)
from backend.core.ai.providers.opencode_usage import (
    build_opencode_monthly_window,
    build_opencode_window_histories,
    collect_opencode_usage_accounts_snapshot,
    collect_opencode_usage_snapshot,
    list_opencode_go_accounts,
    load_opencode_usage_snapshot,
    read_opencode_usage_history,
)
from backend.core.ai.quota_refresh import resolve_deepseek_key
from backend.core.codex.quota_notifications import CodexQuotaNotificationError
from backend.db import get_session
from backend.models import User


router = APIRouter()


@router.get('/openai-api-credits')
def get_openai_api_credits(current_user: Optional[User] = Depends(get_optional_current_user_from_token)):
    _ensure_codex_setup_access(current_user)
    from backend.core.ai.providers.openai_credit_usage import get_openai_credit_usage
    return get_openai_credit_usage()


@router.post('/openai-api-credits/refresh')
def refresh_openai_api_credits(current_user: Optional[User] = Depends(get_optional_current_user_from_token)):
    _ensure_codex_setup_access(current_user)
    from backend.core.ai.providers.openai_credit_usage import collect_openai_credit_snapshot
    return collect_openai_credit_snapshot(force=True)['payload']


@router.get('/origincoder-balance')
def get_origincoder_balance(current_user: Optional[User] = Depends(get_optional_current_user_from_token)):
    _ensure_codex_setup_access(current_user)
    from backend.core.ai.providers.origincoder_balance import get_origincoder_balance_snapshot
    return get_origincoder_balance_snapshot()


@router.post('/origincoder-balance/refresh')
def refresh_origincoder_balance(current_user: Optional[User] = Depends(get_optional_current_user_from_token)):
    _ensure_codex_setup_access(current_user)
    from backend.core.ai.providers.origincoder_balance import collect_origincoder_balance
    return collect_origincoder_balance()


class OrigincoderBudget(BaseModel):
    annual_budget: float = Field(gt=0)
    weekly_allowance: float = Field(gt=0)
    first_week_start: str


@router.get('/origincoder-budget')
def get_origincoder_budget(current_user: Optional[User] = Depends(get_optional_current_user_from_token)):
    """Planning rule drawn as the wallet's total-remaining denominator."""
    _ensure_codex_setup_access(current_user)
    from backend.core.ai.providers.origincoder_balance import read_origincoder_budget
    budget = read_origincoder_budget()
    return {**budget, 'first_week_start': budget['first_week_start'].isoformat()}


@router.put('/origincoder-budget')
def update_origincoder_budget(body: OrigincoderBudget,
                              current_user: Optional[User] = Depends(get_optional_current_user_from_token)):
    _ensure_codex_setup_access(current_user)
    from backend.core.ai.providers.origincoder_balance import (
        configure_origincoder_budget,
        read_origincoder_budget,
    )
    try:
        configure_origincoder_budget(annual_budget=body.annual_budget,
                                     weekly_allowance=body.weekly_allowance,
                                     first_week_start=body.first_week_start)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    budget = read_origincoder_budget()
    return {**budget, 'first_week_start': budget['first_week_start'].isoformat()}


QUOTA_CARD_ORDER_KEY = "quota.card_order"
QUOTA_CARD_HIDDEN_KEY = "quota.card_hidden"
QUOTA_CARD_IDS = ("openai", "origin", "opencode", "deepseek", "hahamodel")
QUOTA_CARD_ALIASES = {"codex": "openai"}
QUOTA_CARD_PART_IDS = ("openai:codex", "openai:api")


class QuotaCardOrder(BaseModel):
    order: list[str] = Field(default_factory=list)
    hidden: Optional[list[str]] = None


def _normalize_quota_card_order(order: list[str], *, strict: bool) -> list[str]:
    """Keep one copy of every provider subject and append subjects introduced later.

    Codex account quota and OpenAI API balance are two views of the same OpenAI
    subject, so the legacy ``codex`` id maps to ``openai`` instead of creating a
    second ordering dimension.
    """
    known: list[str] = []
    for item in order:
        subject = QUOTA_CARD_ALIASES.get(item, item)
        if subject not in QUOTA_CARD_IDS:
            if strict:
                raise ValueError(f"未知的额度卡片：{item}")
            continue
        if subject not in known:
            known.append(subject)
    return known + [item for item in QUOTA_CARD_IDS if item not in known]


def _normalize_quota_card_hidden(hidden: list[str], *, strict: bool) -> list[str]:
    """Store one copy of each hidden row or column.

    ``openai`` hides the whole panel; ``openai:codex`` / ``openai:api`` hide one
    column. OpenCode columns are keyed by credential so each login keeps its own
    visibility across refreshes.
    """

    known: list[str] = []
    for item in hidden:
        subject = QUOTA_CARD_ALIASES.get(item, item)
        is_part = subject in QUOTA_CARD_PART_IDS or (
            subject.startswith("opencode:") and len(subject) > len("opencode:")
        )
        if subject not in QUOTA_CARD_IDS and not is_part:
            if strict:
                raise ValueError(f"未知的额度卡片：{item}")
            continue
        if subject not in known:
            known.append(subject)
    rows = [item for item in QUOTA_CARD_IDS if item in known]
    columns = [item for item in known if item not in QUOTA_CARD_IDS]
    return rows + columns


@router.get('/quota-card-order')
def get_quota_card_order(response: Response,
                         current_user: Optional[User] = Depends(get_optional_current_user_from_token)):
    _ensure_codex_setup_access(current_user)
    response.headers['Cache-Control'] = 'private, no-store'
    stored = read_layout_preference(current_user.id, QUOTA_CARD_ORDER_KEY, [])
    hidden = read_layout_preference(current_user.id, QUOTA_CARD_HIDDEN_KEY, [])
    return {
        'order': _normalize_quota_card_order(stored if isinstance(stored, list) else [], strict=False),
        'hidden': _normalize_quota_card_hidden(hidden if isinstance(hidden, list) else [], strict=False),
    }


@router.put('/quota-card-order')
def update_quota_card_order(change: QuotaCardOrder, response: Response,
                            current_user: Optional[User] = Depends(get_optional_current_user_from_token)):
    _ensure_codex_setup_access(current_user)
    response.headers['Cache-Control'] = 'private, no-store'
    try:
        order = _normalize_quota_card_order(change.order, strict=True)
        if change.hidden is not None:
            hidden = _normalize_quota_card_hidden(change.hidden, strict=True)
        else:
            stored = read_layout_preference(current_user.id, QUOTA_CARD_HIDDEN_KEY, [])
            hidden = _normalize_quota_card_hidden(stored if isinstance(stored, list) else [], strict=False)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    write_layout_preference(current_user.id, QUOTA_CARD_ORDER_KEY, order)
    if change.hidden is not None:
        write_layout_preference(current_user.id, QUOTA_CARD_HIDDEN_KEY, hidden)
    return {'order': order, 'hidden': hidden}

DEEPSEEK_PROVIDER = "deepseek"

# A provider switch only rewrites the machine-wide config; every existing Codex
# thread keeps its own saved model selection, so the switch looks like a no-op
# inside threads that are already open.
SESSION_SCOPE_NOTICE = (
    "切换只改本机默认配置：已存在的 Codex 会话会沿用它们各自的模型设置，"
    "需要在 Codex 内逐个重新选择模型才会走新的 provider。"
)

# Restoring OpenAI drops the DeepSeek/opencode provider blocks so new threads can
# never fall back to the local proxy.  Codex threads are pinned to the provider
# they were created with, so threads from those providers stop working.
OPENAI_RESET_NOTICE = (
    "已还原为 OpenAI 默认配置：之前用 DeepSeek / OpenCode 建立的会话会失去对应供应商，"
    "无法继续使用，请新建会话。"
)


class CodexProviderModel(BaseModel):
    id: str
    label: str


class CodexProviderInfo(BaseModel):
    id: str
    label: str
    # Slug written into config.toml when the caller picks the provider without a
    # model; empty means "the official default of that provider".
    default_model: str = ""
    models: list[CodexProviderModel] = Field(default_factory=list)


class CodexSetupStatusResponse(BaseModel):
    provider: str = OPENAI_PROVIDER_ID
    model: str = ""
    model_provider: str = ""
    codex_home: str
    config_path: str
    config_exists: bool
    models_json_exists: bool
    backup_exists: bool
    deepseek_configured: bool
    deepseek_api_key_present: bool
    deepseek_key_available: bool
    opencode_proxy_running: bool = False
    opencode_proxy_url: str = ""
    providers: list[CodexProviderInfo] = Field(default_factory=list)


class CodexQuotaWindow(BaseModel):
    label: str = ""
    remaining_percent: int
    reset_at: str = ""
    window_minutes: int = 0


class CodexQuotaGroup(BaseModel):
    id: str
    name: str
    windows: list[CodexQuotaWindow] = Field(default_factory=list)


class CodexQuotaPoint(BaseModel):
    at: str
    # None marks a reset break: the chart must not connect the periods across it.
    remaining_percent: Optional[int] = None


class CodexQuotaPeriod(BaseModel):
    # One measured reset cycle: ``start_at`` is the cycle's first-use start
    # (nominal reset minus one period) and ``reset_at`` is the next real reset,
    # clipped to the cycle's own scheduled deadline.
    start_at: str = ""
    reset_at: str = ""


class CodexQuotaWindowHistory(BaseModel):
    name: str = ""
    window_start: str = ""
    window_end: str = ""
    reset_at: str = ""
    # Reset period of the window (minutes); the client draws the even-burn
    # reference line across one period. 0 means the window has no reset concept.
    period_minutes: int = 0
    periods: list[CodexQuotaPeriod] = Field(default_factory=list)
    remaining_percent: Optional[int] = None
    points: list[CodexQuotaPoint] = Field(default_factory=list)


class CodexQuotaResponse(BaseModel):
    groups: list[CodexQuotaGroup] = Field(default_factory=list)
    general_window: Optional[CodexQuotaWindowHistory] = None
    window_histories: dict[str, CodexQuotaWindowHistory] = Field(default_factory=dict)
    observed_at: str = ""
    error: str = ""


class QuotaRevisionsResponse(BaseModel):
    codex: str = ""
    openai: str = ""
    origin: str = ""
    opencode: str = ""
    deepseek: str = ""
    hahamodel: str = ""


class OpenCodeUsageWindow(BaseModel):
    # Stable source id (rolling/weekly/monthly); older cached snapshots may omit it.
    id: str = ""
    label: str
    remaining_percent: int
    reset_at: str = ""
    status: str = ""


class OpenCodeUsageResponse(BaseModel):
    available: bool = False
    windows: list[OpenCodeUsageWindow] = Field(default_factory=list)
    # Keyed by the same stable id as ``windows`` so the selected bottleneck can
    # supply both the ring percentage and its own even-burn reference.
    window_histories: dict[str, CodexQuotaWindowHistory] = Field(default_factory=dict)
    # Kept for older clients; new clients choose by bottleneck id.
    monthly_window: Optional[CodexQuotaWindowHistory] = None
    observed_at: str = ""
    error: str = ""
    # observed_at of the last successful probe, plus the latest failed probe if newer.
    last_success_at: str = ""
    last_error: str = ""
    last_error_at: str = ""


class OpenCodeUsageAccount(OpenCodeUsageResponse):
    """One independent quota branch; OpenCode Go1 and Go2 never share counters."""

    resource: str = ""
    label: str = ""
    credential_id: str = ""


class OpenCodeUsageAccountsResponse(BaseModel):
    accounts: list[OpenCodeUsageAccount] = Field(default_factory=list)
    observed_at: str = ""
    error: str = ""


class DeepSeekBalanceItem(BaseModel):
    currency: str = ""
    total_balance: str = ""
    granted_balance: str = ""
    topped_up_balance: str = ""


class BalancePoint(BaseModel):
    at: str
    value: float


class BalanceWindow(BaseModel):
    window_start: str = ""
    window_end: str = ""
    points: list[BalancePoint] = Field(default_factory=list)


class DeepSeekBalanceResponse(BaseModel):
    available: bool = False
    is_available: bool = False
    balances: list[DeepSeekBalanceItem] = Field(default_factory=list)
    total_window: Optional[BalanceWindow] = None
    observed_at: str = ""
    error: str = ""


class HahaModelWeekPeriod(BaseModel):
    start_at: str = ""
    reset_at: str = ""
    # Estimated weekly quota (USD) this week's remaining line starts from.
    start_value: float = 0


class HahaModelWeek(BaseModel):
    week_start: str = ""
    week_end: str = ""
    used: float = 0
    # Finished week: actual spend; running week: spend scaled by elapsed share.
    quota: float = 0
    complete: bool = False


class HahaModelPoint(BaseModel):
    at: str
    # None marks the break between weeks.
    value: Optional[float] = None


class HahaModelWeeklyWindow(BaseModel):
    window_start: str = ""
    window_end: str = ""
    # Largest estimated weekly quota over every recorded week (USD).
    max: float = 0
    periods: list[HahaModelWeekPeriod] = Field(default_factory=list)
    weeks: list[HahaModelWeek] = Field(default_factory=list)
    points: list[HahaModelPoint] = Field(default_factory=list)


class HahaModelDay(BaseModel):
    date: str
    values: dict[str, float]


class HahaModelErrorDay(BaseModel):
    date: str
    total: int
    categories: dict[str, int] = Field(default_factory=dict)
    keys: dict[str, int] = Field(default_factory=dict)


class CodeHubErrorDay(BaseModel):
    date: str
    final_errors: int
    requests: int = 0
    retries: int = 0
    error_total: int | None = None
    error_categories: dict[str, int] = Field(default_factory=dict)
    by_status: dict[str, int] = Field(default_factory=dict)
    by_kind: dict[str, int] = Field(default_factory=dict)
    by_entrypoint: dict[str, int] = Field(default_factory=dict)
    by_model: dict[str, int] = Field(default_factory=dict)


class HahaModelUsageResponse(BaseModel):
    configured: bool = True
    available: bool = False
    balance: Optional[float] = None
    used_total: float = 0
    request_count: Optional[int] = None
    source: str = "account"
    token_name: str = ""
    active_key: str = ""
    stale: bool = False
    weekly_window: Optional[HahaModelWeeklyWindow] = None
    daily_usage: list[HahaModelDay] = Field(default_factory=list)
    daily_errors: list[HahaModelErrorDay] = Field(default_factory=list)
    errors_observed_at: str = ''
    errors_error: str = ''
    codehub_errors: list[CodeHubErrorDay] = Field(default_factory=list)
    codehub_errors_error: str = ''
    codehub_errors_observed_at: str = ''
    observed_at: str = ""
    error: str = ""


class CodexSetupSwitchRequest(BaseModel):
    provider: str
    model: Optional[str] = None
    api_key: Optional[str] = None


class CodexSetupSwitchResponse(BaseModel):
    ok: bool
    provider: str
    model: str = ""
    changed: bool
    message: str
    output: str = ""
    notice: str = ""
    closed_process_count: int = 0
    restarted_app: bool = False
    status: CodexSetupStatusResponse


def _ensure_codex_setup_access(current_user: Optional[User]) -> None:
    # The CodeYun host can be publicly proxied in any runtime mode.
    if current_user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="重置 Codex 仅对登录用户开放",
        )
    if not current_user.is_active or not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="重置 Codex 仅对管理员开放",
        )


def _build_status(session: Session, raw: dict[str, Any] | None = None) -> CodexSetupStatusResponse:
    payload = dict(raw if raw is not None else read_codex_status())
    payload["provider"] = detect_provider(str(payload.get("model_provider") or ""))
    payload["deepseek_key_available"] = bool(resolve_deepseek_key(session))
    providers = [dict(item) for item in CODEX_SETUP_PROVIDERS]
    for item in providers:
        if item["id"] == "opencode":
            item["models"] = discover_opencode_models()
    payload["providers"] = [CodexProviderInfo(**item) for item in providers]
    proxy = get_opencode_proxy_status(probe=False)
    payload["opencode_proxy_running"] = bool(proxy.get("running"))
    payload["opencode_proxy_url"] = str(proxy.get("base_url") or "")
    return CodexSetupStatusResponse(**payload)


def _switch_message(
    provider: str,
    model: str,
    *,
    closed_count: int = 0,
    app_restarted: bool = False,
    app_was_running: bool = False,
) -> str:
    if provider == OPENAI_PROVIDER_ID:
        base = "已还原为 OpenAI 默认配置"
    elif provider == DEEPSEEK_PROVIDER:
        base = f"已切换到 DeepSeek · {model}"
    else:
        base = f"已切换到 OpenCode Go · {model}"

    parts = [base]
    if closed_count:
        parts.append(f"已关闭 {closed_count} 个 Codex 进程")
    if app_was_running:
        parts.append("已重新打开 ChatGPT 客户端" if app_restarted else "请手动重新打开 ChatGPT 客户端")
    return "；".join(parts)


_PROVIDER_MAP = {item["id"]: item for item in CODEX_SETUP_PROVIDERS}


@router.get("/status", response_model=CodexSetupStatusResponse)
def get_codex_setup_status(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_codex_setup_access(current_user)
    return _build_status(session)


def _quota_response(groups: list[dict[str, Any]], observed_at: str, error: str = "") -> CodexQuotaResponse:
    snapshots = list_codex_weekly_quota_snapshots()
    window = build_codex_general_quota_window(groups, snapshots)
    return CodexQuotaResponse(
        groups=[CodexQuotaGroup(**item) for item in groups],
        general_window=CodexQuotaWindowHistory(**window),
        window_histories={
            key: CodexQuotaWindowHistory(**history)
            for key, history in build_codex_window_histories(groups, snapshots).items()
        },
        observed_at=observed_at,
        error=error,
    )


@router.get("/quota/revisions", response_model=QuotaRevisionsResponse)
def get_quota_revisions(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
):
    _ensure_codex_setup_access(current_user)
    from backend.core.ai.providers.quota_revision import quota_revisions
    return QuotaRevisionsResponse(**quota_revisions())


@router.get("/quota", response_model=CodexQuotaResponse)
def get_codex_quota(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    compact: bool = False,
):
    _ensure_codex_setup_access(current_user)
    snapshot = load_codex_quota_snapshot()
    from backend.core.codex.weekly_quota import codex_quota_snapshot_warning
    groups = snapshot["groups"]
    snapshots = list_codex_weekly_quota_snapshots()
    window = build_codex_general_quota_window(groups, snapshots)
    histories = build_codex_window_histories(groups, snapshots)
    points = window.get("points") or []
    observed_at = snapshot["observed_at"] or (points[-1]["at"] if points else "")
    if not groups and not points:
        return CodexQuotaResponse(error="尚未采集额度，点击刷新")
    return CodexQuotaResponse(
        groups=[CodexQuotaGroup(**item) for item in groups],
        general_window=None if compact and histories else CodexQuotaWindowHistory(**window),
        window_histories={
            key: CodexQuotaWindowHistory(**history)
            for key, history in histories.items()
        },
        observed_at=observed_at,
        error=codex_quota_snapshot_warning(snapshot),
    )


@router.post("/quota/refresh", response_model=CodexQuotaResponse)
def refresh_codex_quota(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
):
    _ensure_codex_setup_access(current_user)
    try:
        snapshot = collect_codex_quota_snapshot()
    except (CodexAppServerError, OSError, CodexQuotaNotificationError) as exc:
        # Keep showing the last successful reading instead of blanking the panel
        # when a refresh fails (e.g. the Codex account is logged out).
        cached = load_codex_quota_snapshot()
        message = describe_codex_quota_error(exc)
        if cached["groups"]:
            return _quota_response(cached["groups"], cached["observed_at"], error=message)
        return CodexQuotaResponse(error=message)
    return _quota_response(snapshot["groups"], snapshot["observed_at"])


def _opencode_histories(
    histories: dict[str, dict[str, Any]], payload: dict[str, Any], *, compact: bool,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any] | None]:
    if compact:
        return ({
            key: ({**value, "points": []} if key in ("rolling", "weekly") else value)
            for key, value in histories.items()
        }, None)
    monthly = histories.get("monthly") or (build_opencode_monthly_window(payload, []) if payload else None)
    return histories, monthly


@router.get("/opencode-usage", response_model=OpenCodeUsageResponse)
def get_opencode_usage(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    compact: bool = False,
):
    _ensure_codex_setup_access(current_user)
    snapshot = load_opencode_usage_snapshot()
    payload = snapshot["payload"]
    failure = {"last_error": snapshot.get("last_error", ""), "last_error_at": snapshot.get("last_error_at", "")}
    if not payload:
        return OpenCodeUsageResponse(error=failure["last_error"] or "尚未采集 opencode 用量，点击刷新", **failure)
    histories = build_opencode_window_histories(
        payload, read_opencode_usage_history(), latest_at=snapshot["observed_at"]
    )
    histories, monthly = _opencode_histories(histories, payload, compact=compact)
    return OpenCodeUsageResponse(
        **{**payload, "error": failure["last_error"] or payload.get("error", "")},
        observed_at=snapshot["observed_at"],
        last_success_at=snapshot["observed_at"] if payload.get("available") else "",
        window_histories={key: CodexQuotaWindowHistory(**value) for key, value in histories.items()},
        monthly_window=CodexQuotaWindowHistory(**monthly) if monthly else None,
        **failure,
    )


@router.post("/opencode-usage/refresh", response_model=OpenCodeUsageResponse)
def refresh_opencode_usage(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
):
    _ensure_codex_setup_access(current_user)
    snapshot = collect_opencode_usage_snapshot()
    payload = snapshot["payload"]
    observed_at = snapshot["observed_at"]
    last_success_at = observed_at if payload.get("available") else ""
    failure = {"last_error": "", "last_error_at": ""}
    if not payload.get("available"):
        failure = {"last_error": str(payload.get("error") or ""), "last_error_at": observed_at}
        cached = load_opencode_usage_snapshot()
        cached_payload = cached["payload"]
        if cached_payload.get("available"):
            payload = {**cached_payload, "error": payload.get("error") or cached_payload.get("error", "")}
            observed_at = cached["observed_at"]
            last_success_at = observed_at
    histories = build_opencode_window_histories(
        payload, read_opencode_usage_history(), latest_at=observed_at
    )
    histories, monthly = _opencode_histories(histories, payload, compact=False)
    return OpenCodeUsageResponse(
        **payload,
        observed_at=observed_at,
        last_success_at=last_success_at,
        window_histories={key: CodexQuotaWindowHistory(**value) for key, value in histories.items()},
        monthly_window=CodexQuotaWindowHistory(**monthly) if monthly else None,
        **failure,
    )


def _opencode_account_response(account: dict[str, Any], *, compact: bool = False) -> OpenCodeUsageAccount:
    """Render one credential's branch; an empty snapshot never borrows another."""

    credential_id = str(account.get("credential_id") or "")
    snapshot = load_opencode_usage_snapshot(credential_id=credential_id)
    payload = snapshot["payload"]
    failure = {"last_error": snapshot.get("last_error", ""), "last_error_at": snapshot.get("last_error_at", "")}
    identity = {"resource": account.get("resource", ""), "label": account.get("label", ""),
                "credential_id": credential_id}
    if not payload:
        return OpenCodeUsageAccount(
            **identity, error=failure["last_error"] or "尚未采集 opencode 用量，点击刷新", **failure
        )
    histories = build_opencode_window_histories(
        payload, read_opencode_usage_history(credential_id=credential_id),
        latest_at=snapshot["observed_at"]
    )
    histories, monthly = _opencode_histories(histories, payload, compact=compact)
    return OpenCodeUsageAccount(
        **identity,
        **{**payload, "error": failure["last_error"] or payload.get("error", "")},
        observed_at=snapshot["observed_at"],
        last_success_at=snapshot["observed_at"] if payload.get("available") else "",
        window_histories={key: CodexQuotaWindowHistory(**value) for key, value in histories.items()},
        monthly_window=CodexQuotaWindowHistory(**monthly) if monthly else None,
        **failure,
    )


def _opencode_accounts_response(
    accounts: list[dict[str, Any]], *, compact: bool = False,
) -> OpenCodeUsageAccountsResponse:
    items = [_opencode_account_response(account, compact=compact) for account in accounts]
    observed_at = max((item.observed_at for item in items if item.observed_at), default="")
    errors = [f"{item.label}：{item.error}" for item in items if item.error]
    return OpenCodeUsageAccountsResponse(
        accounts=items, observed_at=observed_at, error="；".join(errors)
    )


@router.get("/opencode-usage/accounts", response_model=OpenCodeUsageAccountsResponse)
def get_opencode_usage_accounts(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    compact: bool = False,
):
    """Two OpenCode Go logins are two independent quota branches, not one pool."""

    _ensure_codex_setup_access(current_user)
    accounts = list_opencode_go_accounts()
    if not accounts:
        legacy = get_opencode_usage(current_user=current_user, compact=compact)
        item = OpenCodeUsageAccount(**legacy.model_dump(), label="OpenCode Go")
        return OpenCodeUsageAccountsResponse(
            accounts=[item], observed_at=legacy.observed_at, error=legacy.error
        )
    return _opencode_accounts_response(accounts, compact=compact)


@router.post("/opencode-usage/accounts/refresh", response_model=OpenCodeUsageAccountsResponse)
def refresh_opencode_usage_accounts(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
):
    _ensure_codex_setup_access(current_user)
    collect_opencode_usage_accounts_snapshot()
    accounts = list_opencode_go_accounts(refresh=True)
    if not accounts:
        legacy = refresh_opencode_usage(current_user=current_user)
        item = OpenCodeUsageAccount(**legacy.model_dump(), label="OpenCode Go")
        return OpenCodeUsageAccountsResponse(
            accounts=[item], observed_at=legacy.observed_at, error=legacy.error
        )
    return _opencode_accounts_response(accounts)


@router.get("/deepseek-balance", response_model=DeepSeekBalanceResponse)
def get_deepseek_balance(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_codex_setup_access(current_user)
    snapshot = load_deepseek_balance_snapshot()
    payload = snapshot["payload"]
    if not payload:
        return DeepSeekBalanceResponse(error="尚未采集 DeepSeek 余额，点击刷新")
    window = build_deepseek_balance_window(
        read_deepseek_balance_history(),
        latest_value=total_balance_value(payload),
        latest_at=snapshot["observed_at"],
    )
    return DeepSeekBalanceResponse(
        **payload,
        observed_at=snapshot["observed_at"],
        total_window=BalanceWindow(**window),
    )


@router.post("/deepseek-balance/refresh", response_model=DeepSeekBalanceResponse)
def refresh_deepseek_balance(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_codex_setup_access(current_user)
    snapshot = collect_deepseek_balance_snapshot(resolve_deepseek_key(session))
    payload = snapshot["payload"]
    observed_at = snapshot["observed_at"]
    if not payload.get("available"):
        cached = load_deepseek_balance_snapshot()
        cached_payload = cached["payload"]
        if cached_payload.get("available"):
            payload = {**cached_payload, "error": payload.get("error") or cached_payload.get("error", "")}
            observed_at = cached["observed_at"]
    window = build_deepseek_balance_window(
        read_deepseek_balance_history(),
        latest_value=total_balance_value(payload),
        latest_at=observed_at,
    )
    return DeepSeekBalanceResponse(
        **payload,
        observed_at=observed_at,
        total_window=BalanceWindow(**window),
    )


def _hahamodel_response(
    payload: dict[str, Any], observed_at: str, *, now: dt.datetime | None = None,
    compact: bool = False,
) -> HahaModelUsageResponse:
    from backend.core.ai.providers.hahamodel_errors import read_hahamodel_errors, read_codehub_errors
    errors = {'days': [], 'observed_at': '', 'error': ''} if compact else read_hahamodel_errors()
    codehub = read_codehub_errors()
    # The estimate and curve end belong to the successful observation, not the
    # page read time. Recomputing against now makes a stale snapshot look live.
    try:
        observed = dt.datetime.fromisoformat(observed_at)
    except ValueError:
        observed = None
    window = None
    if not compact:
        hours = (read_hahamodel_aligned_history(observed_at=observed_at)
                 if payload.get('source') == 'token' and observed_at else read_hahamodel_history())
        window = build_hahamodel_weekly_window(hours, now=observed) if hours and observed else None
    current = now or dt.datetime.now().astimezone()
    # Balance checks run daily at midnight; allow one day plus two hours of
    # collection grace instead of warning between normal daily checks.
    stale = observed is None or current.timestamp() - observed.timestamp() > 26 * 3600
    # Resolve the active local key on every read, independently of account
    # history. Key rotation must never reset or splice account counters.
    token = read_hahamodel_token_config().get('token', '')
    active_key = f'{token[:7]}…{token[-4:]}' if len(token) > 12 else ''
    return HahaModelUsageResponse(
        **payload,
        active_key=active_key,
        stale=stale,
        observed_at=observed_at,
        weekly_window=HahaModelWeeklyWindow(**window) if window else None,
        daily_usage=read_hahamodel_daily_usage(observed_at=observed_at) if payload.get('source') == 'account' else [],
        daily_errors=[] if compact else errors['days'][-14:],
        errors_observed_at='' if compact else errors['observed_at'],
        errors_error='' if compact else errors.get('error', ''),
        codehub_errors=codehub['days'][-14:], codehub_errors_error=codehub.get('error', ''),
        codehub_errors_observed_at=codehub['observed_at'],
    )


@router.get("/hahamodel-usage", response_model=HahaModelUsageResponse)
def get_hahamodel_usage(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    compact: bool = False,
):
    _ensure_codex_setup_access(current_user)
    snapshot = load_hahamodel_snapshot()
    if not snapshot["payload"]:
        return HahaModelUsageResponse(error="尚未采集 hahamodel 消耗，点击刷新")
    return _hahamodel_response(snapshot["payload"], snapshot["observed_at"], compact=compact)


@router.post("/hahamodel-usage/refresh", response_model=HahaModelUsageResponse)
def refresh_hahamodel_usage(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
):
    _ensure_codex_setup_access(current_user)
    from backend.core.jobs.scheduler import is_background_task_enabled
    from backend.core.ai.quota_refresh import HAHAMODEL_BALANCE_TASK_KEY
    if not is_background_task_enabled(HAHAMODEL_BALANCE_TASK_KEY):
        # Retired provider: old browser tabs must not restart external collection.
        return get_hahamodel_usage(current_user=current_user)
    snapshot = collect_hahamodel_usage_snapshot()
    payload = snapshot["payload"]
    observed_at = snapshot["observed_at"]
    if not payload.get("available"):
        cached = load_hahamodel_snapshot()
        if cached["payload"].get("available"):
            payload = {**cached["payload"], "error": payload.get("error", "")}
            observed_at = cached["observed_at"]
    return _hahamodel_response(payload, observed_at)


@router.post("/switch", response_model=CodexSetupSwitchResponse)
def switch_codex_setup(
    payload: CodexSetupSwitchRequest,
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_codex_setup_access(current_user)

    provider = str(payload.provider or "").strip().lower()
    provider_info = _PROVIDER_MAP.get(provider)
    if provider_info is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="未知的供应商")

    model = str(payload.model or "").strip()
    if provider != OPENAI_PROVIDER_ID and model:
        allowed_models = {item["id"] for item in provider_info.get("models", [])}
        if model not in allowed_models:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{provider_info['label']} 不支持该模型",
            )

    before = read_codex_status()
    before_provider = detect_provider(str(before.get("model_provider") or ""))
    before_model = str(before.get("model") or "")

    api_key = ""
    if provider == DEEPSEEK_PROVIDER:
        api_key = str(payload.api_key or "").strip() or resolve_deepseek_key(session)
        if not api_key and not before["deepseek_api_key_present"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="未找到可用的 DeepSeek API Key，无法写入 Codex 配置",
            )

    codex_home = resolve_codex_home()
    snapshot: dict[str, Any] = {"was_app_running": False, "app_exe": "", "stopped": []}
    try:
        snapshot = stop_codex_processes()
        if provider == OPENAI_PROVIDER_ID:
            # Prefer CodeYun's pristine baseline so the result is the original
            # config, not whatever the official DeepSeek script happened to back
            # up (it can hold a DeepSeek/opencode config).
            if restore_codeyun_backup(codex_home):
                result = {"mode": GPT_MODE, "output": "", "status": read_codex_status()}
            elif before["backup_exists"]:
                result = switch_codex(OPENAI_PROVIDER_ID)
            elif before_provider == OPENAI_PROVIDER_ID:
                # No snapshot yet and already on OpenAI: drop any leftover
                # provider blocks and generated catalogs so nothing can route
                # new threads to the local proxy.
                drop_managed_provider_blocks(codex_home / "config.toml")
                cleanup_generated_catalogs(codex_home)
                result = {"mode": GPT_MODE, "output": "", "status": read_codex_status()}
            else:
                raise CodexSwitchError("未找到备份，无法还原 OpenAI 默认配置")
        elif provider == DEEPSEEK_PROVIDER:
            result = switch_codex(DEEPSEEK_PROVIDER, model, api_key=api_key)
        else:
            result = switch_codex(provider, model)
    except CodexSetupError as exc:
        start_codex_app(snapshot)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception:
        start_codex_app(snapshot)
        raise

    after = result.get("status") if isinstance(result, dict) else None
    target_model = str((after or {}).get("model") or model or "").strip()
    if target_model:
        # The desktop app defaults new threads to its own persisted model choice,
        # so move it onto the provider we just wrote while the app is stopped.
        set_current_model(codex_home, target_model)
    restarted = start_codex_app(snapshot)
    closed_count = len(snapshot.get("stopped") or [])
    new_status = _build_status(session, after if isinstance(after, dict) else None)
    changed = new_status.provider != before_provider or new_status.model != before_model
    return CodexSetupSwitchResponse(
        ok=True,
        provider=provider,
        model=model or new_status.model,
        changed=changed,
        message=_switch_message(
            provider,
            model or new_status.model,
            closed_count=closed_count,
            app_restarted=restarted,
            app_was_running=bool(snapshot.get("was_app_running")),
        ),
        output=str(result.get("output") or ""),
        notice=OPENAI_RESET_NOTICE if provider == OPENAI_PROVIDER_ID else (SESSION_SCOPE_NOTICE if changed else ""),
        closed_process_count=closed_count,
        restarted_app=restarted,
        status=new_status,
    )
