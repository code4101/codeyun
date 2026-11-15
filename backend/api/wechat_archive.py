from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import hashlib
import inspect
import ipaddress
import os
from pathlib import Path
import re
import sqlite3
import time
from urllib.parse import quote, unquote, urlparse
from typing import Annotated, Any, Literal

import psutil
import requests
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import object_session
from sqlmodel import Session, select
from starlette.background import BackgroundTask

from backend.core.jobs.local_runtime import (
    find_active_local_job_run,
    list_local_job_runs,
    serialize_local_job_run,
    submit_local_job_once,
)
from backend.core.access.auth import (
    extract_api_token,
    get_current_active_user,
    get_optional_current_user_from_token,
    validate_api_token_value,
)
from backend.core.access.feature_access_guard import ensure_feature_access
from backend.core.ai.app_config import AI_APP_WECHAT_CHAT_BOOK, resolve_ai_app_runtime_config
from backend.core.devices.http_proxy import REMOTE_DEVICE_DIRECT_PROXIES
from backend.core.library.wechat_chat_book import (
    WeChatChatBookError,
    book_cache_key,
    generate_wechat_chat_book,
    read_snapshot,
    snapshot_path,
    write_snapshot,
)
from backend.core.settings import get_settings
from backend.db import engine, get_session
from backend.models import User, UserDevice


FEATURE_KEY = "notes.wechat"
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 500
WECHAT_ARCHIVE_SYNC_TASK_NAME = "wechat_archive_incremental_sync"
_WECHAT_ARCHIVE_LAST_SYNC_RESULT: dict[str, Any] | None = None
REMOTE_WECHAT_DEVICE_PREFIX = "entry:"


async def require_wechat_archive_access(
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
    authorization: str | None = Header(None),
    x_device_token: str | None = Header(None),
    token: str | None = Query(None),
    sec_websocket_protocol: str | None = Header(None),
) -> User | None:
    api_token = extract_api_token(
        authorization=authorization,
        x_device_token=x_device_token,
        token=token,
        sec_websocket_protocol=sec_websocket_protocol,
    )
    if api_token:
        try:
            validate_api_token_value(api_token)
            return current_user
        except HTTPException:
            pass
    return ensure_feature_access(session, feature_key=FEATURE_KEY, current_user=current_user)


router = APIRouter(dependencies=[Depends(require_wechat_archive_access)])


class WeChatArchiveImportRequest(BaseModel):
    chat_name: str = Field(min_length=1, max_length=120)
    mode: Literal["loaded", "scroll", "full"] = "loaded"
    max_scrolls: int | None = Field(default=0, ge=0, le=10000)
    exact: bool = True
    save_media: bool = False


class WeChatArchiveSyncStartRequest(BaseModel):
    mode: Literal["incremental", "latest", "history", "history_clearance", "full"] = "incremental"
    chat_name: str | None = Field(default=None, max_length=120)
    chat_names: list[str] | None = None
    max_runtime: int = Field(default=90, ge=5, le=3600)
    max_chats: int = Field(default=6, ge=1, le=50)
    max_scrolls_total: int = Field(default=8, ge=0, le=10000)
    max_scrolls_per_chat: int = Field(default=1, ge=0, le=1000)
    exact: bool = True
    save_media: bool = False


class WeChatChatBookStartRequest(BaseModel):
    chat_username: str = Field(min_length=1, max_length=200)
    device_id: str | None = Field(default=None, max_length=200)
    title: str = Field(default="", max_length=240)
    bookshelf_id: str | None = Field(default=None, max_length=64)
    start_time: int | None = Field(default=None, ge=1)
    end_time: int | None = Field(default=None, ge=1)
    force: bool = False


class WeChatSendTextRequest(BaseModel):
    recipient: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=10000)
    sender_account_id: str | None = Field(default=None, min_length=1, max_length=200)


class WeChatSendImageRequest(BaseModel):
    recipient: str = Field(min_length=1, max_length=200)
    path: str = Field(min_length=1, description="本机图片绝对路径；通过剪贴板粘贴发送并回读核验")
    sender_account_id: str = Field(min_length=1, max_length=200)


class WeChatSendFileRequest(WeChatSendImageRequest):
    path: str = Field(min_length=1, description="本机附件绝对路径；通过剪贴板粘贴发送并校验内容")


class WeChatQuoteReplyRequest(BaseModel):
    chat_id: str = Field(min_length=1, max_length=200)
    source_local_id: int = Field(ge=1, description="被引用消息ID；先用 GET /quote-targets 唯一定位")
    text: str = Field(min_length=1, max_length=2000, pattern=r"^[^\r\n]*\S[^\r\n]*$",
                      description="单行非空回复正文")
    sender_account_id: str = Field(min_length=1, max_length=200)


class WeChatOfficialArticlesRequest(BaseModel):
    account_id: str = Field(pattern=r'^wxid_[A-Za-z0-9]+$', max_length=100)
    name: str = Field(min_length=1, max_length=100)
    expected_username: str = Field(pattern=r'^gh_[A-Za-z0-9]+$', max_length=100)
    max_items: int = Field(default=3, ge=1, le=10, strict=True)


@router.post('/official-accounts/articles/latest', status_code=202)
def queue_official_articles(payload: WeChatOfficialArticlesRequest,
                            user: User = Depends(get_current_active_user)):
    """Queue a durable, deterministic read; inspect/cancel it through /api/local-jobs/runs.

    The exact gh_ identity must already be verified. This endpoint never
    follows accounts or publishes anything; article bodies go to scoped cache.
    """
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail='仅项目所有者可操作本机微信公众号')
    from backend.core.messaging.wechat_social import validate_official_target
    try:
        validate_official_target(payload.name, payload.expected_username, payload.max_items)
        run, created = submit_local_job_once(job_type='wechat.official-articles',
            payload=payload.model_dump(), user_id=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {**serialize_local_job_run(run), 'created': created}


class WeChatResourceAcquisitionRequest(BaseModel):
    account_id: str = Field(pattern=r"^wxid_[A-Za-z0-9]+$")
    chat_id: str = Field(min_length=1, max_length=200)
    local_id: int = Field(ge=1)
    allow_gui: bool = Field(default=False, description="明确授权后允许 GUI 自动下载未缓存的转发附件")


@router.post("/message-resources/acquire")
def acquire_wechat_message_resources(payload: WeChatResourceAcquisitionRequest):
    """Acquire one exact local-account forward; cache first, opt-in GUI fallback."""
    from backend.core.messaging.wechat_resource_acquisition import acquire_message_resources
    try:
        return acquire_message_resources(payload.account_id, payload.chat_id, payload.local_id,
                                         allow_gui=payload.allow_gui)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"微信附件获取失败：{exc}") from exc




class WechatAgentConfigRequest(BaseModel):
    enabled: bool = False
    poll_seconds: float = Field(default=5, ge=1, le=300)
    reply_max_chars: int = Field(default=800, ge=100, le=800)
    accounts: list[str]
    hooks: list[dict] = Field(default_factory=list, max_length=0, description='旧 hook 已退役，聊天配置使用新版直连接口')


class WechatAgentReplyResolution(BaseModel):
    sent: bool
    evidence: str = Field(min_length=1, max_length=2000)


class CodexResultSubscription(BaseModel):
    thread_id: str = Field(min_length=1, max_length=100)
    account_id: str
    chat_id: str
    enabled: bool = True
    include_latest: bool = False
    allow_images: bool = False


@router.post('/agent/codex-results/subscriptions')
def subscribe_wechat_codex_results(request: CodexResultSubscription,
                                   user: User = Depends(get_current_active_user)):
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail='仅项目所有者可绑定桌面会话结果')
    from backend.core.messaging.codex_results import subscribe_codex_results
    try:
        return subscribe_codex_results(**request.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get('/agent/codex-results')
def read_wechat_codex_results(user: User = Depends(get_current_active_user)):
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail='仅项目所有者可读取桌面会话结果')
    from backend.core.messaging.codex_results import result_store
    store = result_store()
    result = store.codex_notifications_status()
    for notification in result['notifications']:
        notification['verification'] = store.get_meta(f"codex_result_verification:{notification['id']}")
    return {**result, 'worker': store.get_meta('codex_results_worker')}


@router.post("/agent/replies/{reply_id}/resolve")
def resolve_wechat_agent_reply(reply_id: int, request: WechatAgentReplyResolution):
    """Resolve uncertain delivery from observed WeChat facts; never blind retry."""
    from backend.core.messaging.wechat_agent import agent_root
    from backend.core.messaging.wechat_agent_store import AgentStore
    try:
        return AgentStore(agent_root() / "events.sqlite").reconcile_reply(reply_id, sent=request.sent, evidence=request.evidence)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/agent/status")
def read_wechat_agent_status():
    """Listener freshness, durable hook progress, daily threads and reply delivery."""
    from backend.core.messaging.wechat_agent import wechat_agent_status
    return wechat_agent_status()


@router.get('/agent/diagnostics')
def read_wechat_agent_diagnostics(user: User = Depends(get_current_active_user)):
    """Owner-only operational findings, without roles, prompts or conversation bodies.

    Uses the same read-only contract as ``scripts/wechat_agent.py doctor``;
    a failed check is an explicit ``ok=false`` report, never a send or repair.
    """
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail='仅项目所有者可查看机器人诊断')
    from backend.core.messaging.wechat_agent_doctor import diagnose_wechat_agent
    return diagnose_wechat_agent()


@router.post('/agent/direct/sends/{send_id}/resolve')
def resolve_direct_send(send_id: int, request: WechatAgentReplyResolution,
                        user: User = Depends(get_current_active_user)):
    """Reconcile a direct delivery using observed facts, without resending."""
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail='仅项目所有者可核验发送结果')
    from backend.core.messaging.wechat_agent import agent_root
    from backend.core.messaging.wechat_direct.store import DirectStore
    try:
        return DirectStore(agent_root() / 'direct.sqlite').reconcile_send(
            send_id, sent=request.sent, evidence=request.evidence)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class WechatDirectManualReply(BaseModel):
    chat_id: str = Field(min_length=1, max_length=200)
    sender_account_id: str = Field(min_length=1, max_length=200)
    local_id: int = Field(gt=0)
    retry_turn_id: int | None = Field(default=None, gt=0, description='精确重做已结束的补回复轮次；重复请求幂等')


@router.post('/agent/direct/manual-replies', status_code=202)
def queue_direct_manual_reply(request: WechatDirectManualReply,
                              user: User = Depends(get_current_active_user)):
    """Ask the registered group robot to answer one archived message once."""
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail='仅项目所有者可触发补回复')
    from backend.core.messaging.wechat_agent import agent_root
    from backend.core.messaging.wechat_direct import compose
    from backend.core.messaging.wechat_direct.config import load_config
    from backend.core.messaging.wechat_direct.store import DirectStore, read_inbox

    chat = next((c for c in load_config()['chats'] if c['chat_id'] == request.chat_id
                 and c['account_id'] == request.sender_account_id and c.get('kind') == 'group'
                 and c.get('enabled', True)), None)
    if chat is None:
        raise HTTPException(status_code=404, detail='未找到启用的群机器人')
    root = agent_root()
    events, commands = read_inbox(root / 'events.sqlite', request.sender_account_id,
                                  request.chat_id, 0, local_id=request.local_id, limit=2)
    if len(events) != 1 or not compose.is_conversational(events[0], chat, commands):
        raise HTTPException(status_code=404, detail='未找到可补回复的唯一原消息')
    store = DirectStore(root / 'direct.sqlite')
    try:
        result = store.queue_manual_reply(chat['key'], events[0], retry_turn_id=request.retry_turn_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    turn = store.turn(result['turn_id']) if result['turn_id'] else None
    return {**result, 'status': turn['status'] if turn else 'queued'}


class WechatDirectTurnRetry(BaseModel):
    chat_id: str = Field(min_length=1, max_length=200)
    sender_account_id: str = Field(pattern=r'^wxid_[A-Za-z0-9]+$', max_length=100)


@router.post('/agent/direct/turns/{turn_id}/retry', status_code=202)
def retry_direct_turn(turn_id: int, request: WechatDirectTurnRetry,
                       user: User = Depends(get_current_active_user)):
    """Replay one failed task once, with its original request and material manifest."""
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail='仅项目所有者可重试机器人任务')
    from backend.core.messaging.wechat_agent import agent_root
    from backend.core.messaging.wechat_direct.config import find_chat
    from backend.core.messaging.wechat_direct.store import DirectStore
    chat = find_chat(request.sender_account_id, request.chat_id)
    if chat is None or not chat.get('enabled', True):
        raise HTTPException(status_code=404, detail='未找到启用的机器人')
    store = DirectStore(agent_root() / 'direct.sqlite')
    try:
        result = store.queue_turn_retry(chat['key'], turn_id, events_path=agent_root() / 'events.sqlite')
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    successor = store.turn(result['turn_id']) if result['turn_id'] else None
    return {**result, 'status': successor['status'] if successor else 'queued'}


class WechatDirectDeliveryConfirmation(BaseModel):
    evidence: str = Field(min_length=1, max_length=6000)


@router.post('/agent/direct/turns/{turn_id}/confirm-delivery')
def confirm_direct_turn_delivery(turn_id: int, request: WechatDirectDeliveryConfirmation,
                                 user: User = Depends(get_current_active_user)):
    """Close a delivery failure only after every planned reply part is verified."""
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail='仅项目所有者可核验发送结果')
    from backend.core.messaging.wechat_agent import agent_root
    from backend.core.messaging.wechat_direct.store import DirectStore
    try:
        DirectStore(agent_root() / 'direct.sqlite').confirm_delivered_turn(turn_id, evidence=request.evidence)
        return {'turn_id': turn_id, 'status': 'replied'}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/agent/config")
def read_wechat_agent_config():
    from backend.core.messaging.wechat_agent import load_config
    return load_config()


















@router.put("/agent/config")
def update_wechat_agent_config(request: WechatAgentConfigRequest):
    """Save exact IDs for the next start; never silently reroute a running hook."""
    from backend.core.messaging.wechat_agent import save_config
    try:
        return save_config(request.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/agent/start")
def start_wechat_agent():
    from backend.core.messaging.wechat_agent import start_wechat_agent_service
    try:
        return start_wechat_agent_service()
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/agent/stop")
def stop_wechat_agent():
    from backend.core.messaging.wechat_agent import stop_wechat_agent_service
    return stop_wechat_agent_service()


def _settings_wechat_db_storage_path() -> Path:
    env_path = (os.environ.get("CODEYUN_WECHAT_DB_STORAGE") or "").strip()
    if env_path:
        return Path(env_path).expanduser()
    legacy_codepc_mf_path = Path(r"C:\home\chenkunze\data\d2605微信逆向\decrypted\db_storage")
    if legacy_codepc_mf_path.exists():
        return legacy_codepc_mf_path
    return get_settings().data_dir / "wechat_db" / "decrypted" / "db_storage"


def _settings_wechat_legacy_storage_path() -> Path:
    env_path = (os.environ.get("CODEYUN_WECHAT_LEGACY_STORAGE") or "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return get_settings().data_dir / "wechat_legacy" / "decrypted"


def _settings_tim_legacy_storage_path() -> Path:
    env_path = (os.environ.get("CODEYUN_TIM_LEGACY_STORAGE") or "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return get_settings().data_dir / "tim_legacy" / "decrypted"


def _settings_wechat_db_storage_path_for_device(device_root: Path) -> Path:
    default_path = _settings_wechat_db_storage_path()
    device_root_path = device_root / "wechat_db" / "decrypted" / "db_storage"
    if device_root_path.exists():
        return device_root_path
    if device_root.resolve() == get_settings().data_dir.resolve():
        return default_path
    if (device_root / "wechat_legacy").exists() or (device_root / "tim_legacy").exists() or _is_tim_account_root(device_root):
        return device_root / "wechat_db" / "decrypted" / "db_storage"
    if not default_path.exists():
        return device_root_path
    return default_path


def _settings_wechat_legacy_storage_path_for_device(device_root: Path) -> Path:
    default_path = _settings_wechat_legacy_storage_path()
    device_root_path = device_root / "wechat_legacy" / "decrypted"
    if device_root_path.exists():
        return device_root_path
    if _is_tim_account_root(device_root):
        return device_root / "wechat_legacy" / "decrypted"
    if device_root.resolve() == get_settings().data_dir.resolve():
        return default_path
    if not default_path.exists():
        return device_root_path
    return default_path


def _is_tim_account_root(device_root: Path) -> bool:
    return any((device_root / name).exists() for name in ("Msg3.0.db", "Msg2.0.db"))


def _settings_tim_legacy_storage_path_for_device(device_root: Path) -> Path:
    default_path = _settings_tim_legacy_storage_path()
    if _is_tim_account_root(device_root):
        return device_root
    device_root_path = device_root / "tim_legacy" / "decrypted"
    if device_root_path.exists():
        return device_root_path
    if device_root.resolve() == get_settings().data_dir.resolve():
        return default_path
    if not default_path.exists():
        return device_root_path
    return default_path


def _settings_archive_db_path() -> Path:
    settings = get_settings()
    env_path = (os.environ.get("CODEYUN_WECHAT_ARCHIVE_DB") or "").strip()
    if env_path:
        return Path(env_path).expanduser()

    default_path = settings.data_dir / "wechat_archive" / "archive.sqlite"
    legacy_probe = Path(r"C:\home\chenkunze\data\wechat_archive\archive.sqlite")
    if legacy_probe.exists():
        return legacy_probe
    return default_path


def _connect_archive(readonly: bool = True):
    db_path = _settings_archive_db_path()
    if readonly:
        if not db_path.exists():
            raise FileNotFoundError(db_path)
        uri = "{}?mode=ro".format(db_path.resolve().as_uri())
        conn = sqlite3.connect(uri, uri=True)
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _chat_names_from_payload(payload: WeChatArchiveSyncStartRequest) -> list[str] | None:
    names: list[str] = []
    if payload.chat_name and payload.chat_name.strip():
        names.append(payload.chat_name.strip())
    if payload.chat_names:
        names.extend(name.strip() for name in payload.chat_names if name and name.strip())
    deduped = list(dict.fromkeys(names))
    return deduped or None


def _is_wechat_sync_task(snapshot: dict[str, Any] | None) -> bool:
    return bool(snapshot and snapshot.get("name") == WECHAT_ARCHIVE_SYNC_TASK_NAME)


def _queue_has_wechat_sync_task() -> bool:
    return find_active_local_job_run("archive.wechat-sync") is not None


def _wechat_local_run_as_queue_item(run) -> dict[str, Any]:
    payload = serialize_local_job_run(run)
    status_map = {
        "queued": "pending",
        "running": "running",
        "succeeded": "completed",
        "cancelled": "cancelled",
        "interrupted": "failed",
    }
    return {
        **payload,
        "task_id": run.id,
        "name": WECHAT_ARCHIVE_SYNC_TASK_NAME,
        "status": status_map.get(run.status, run.status),
        "metadata": {
            "mode": (run.input_json or {}).get("mode"),
            "save_media": (run.input_json or {}).get("save_media"),
        },
    }


def _wechat_sync_queue_projection() -> dict[str, Any]:
    runs = [run for run in list_local_job_runs(limit=50) if run.job_type == "archive.wechat-sync"]
    active = next((run for run in runs if run.status in {"queued", "running"}), None)
    recent = [
        _wechat_local_run_as_queue_item(run)
        for run in runs
        if run.status not in {"queued", "running"}
    ][:10]
    return {
        "running": _wechat_local_run_as_queue_item(active) if active and active.status == "running" else None,
        "pending": [_wechat_local_run_as_queue_item(active)] if active and active.status == "queued" else [],
        "recent": recent,
    }


def _latest_wechat_sync_queue_run(queue: dict[str, Any]) -> dict[str, Any] | None:
    for item in queue.get("recent") or []:
        if _is_wechat_sync_task(item):
            return item
    if _is_wechat_sync_task(queue.get("running")):
        return queue.get("running")
    return None


def _run_wechat_archive_sync_job(payload: dict[str, Any]) -> dict[str, Any]:
    global _WECHAT_ARCHIVE_LAST_SYNC_RESULT

    from pyxllib.autogui.wechat_archive import WeChatArchive

    started_at = time.time()
    db_path = _settings_archive_db_path()
    archive = WeChatArchive(db_path)
    mode = payload.get("mode") or "incremental"
    chat_names = payload.get("chat_names")

    if mode == "full":
        if not chat_names:
            raise ValueError("full sync requires chat_name")
        result = archive.full_chat(
            chat_names[0],
            exact=bool(payload.get("exact", True)),
            save_media=bool(payload.get("save_media", False)),
        )
    elif mode == "history_clearance":
        result = archive.sync_history_clearance(
            chat_name=chat_names[0] if chat_names else None,
            max_runtime=payload.get("max_runtime", 1800),
            max_scrolls=payload.get("max_scrolls_total", 200),
            exact=bool(payload.get("exact", True)),
            save_media=bool(payload.get("save_media", False)),
        )
    elif mode == "history":
        result = archive.sync_incremental(
            chat_names=chat_names,
            max_runtime=payload.get("max_runtime", 90),
            max_chats=payload.get("max_chats", 6),
            max_scrolls_total=payload.get("max_scrolls_total", 8),
            max_scrolls_per_chat=payload.get("max_scrolls_per_chat", 1),
            sync_latest=False,
            backfill_history=True,
            exact=bool(payload.get("exact", True)),
            save_media=bool(payload.get("save_media", False)),
        )
    elif mode == "latest":
        result = archive.sync_incremental(
            chat_names=chat_names,
            max_runtime=payload.get("max_runtime", 90),
            max_chats=payload.get("max_chats", 6),
            max_scrolls_total=0,
            max_scrolls_per_chat=0,
            sync_latest=True,
            backfill_history=False,
            exact=bool(payload.get("exact", True)),
            save_media=bool(payload.get("save_media", False)),
        )
    else:
        result = archive.sync_incremental(
            chat_names=chat_names,
            max_runtime=payload.get("max_runtime", 90),
            max_chats=payload.get("max_chats", 6),
            max_scrolls_total=payload.get("max_scrolls_total", 8),
            max_scrolls_per_chat=payload.get("max_scrolls_per_chat", 1),
            exact=bool(payload.get("exact", True)),
            save_media=bool(payload.get("save_media", False)),
        )

    _WECHAT_ARCHIVE_LAST_SYNC_RESULT = {
        "mode": mode,
        "started_at": started_at,
        "finished_at": time.time(),
        "payload": payload,
        "result": result,
    }
    return _WECHAT_ARCHIVE_LAST_SYNC_RESULT


def _run_wechat_db_live_sync_job(payload: dict[str, Any]) -> dict[str, Any]:
    global _WECHAT_ARCHIVE_LAST_SYNC_RESULT

    started_at = time.time()
    storage = _open_wechat_db_storage()
    result = storage.sync_from_live(export_media=bool(payload.get("save_media", True)))
    from backend.core.freebill.wechat_local_db import sync_wechat_local_db_to_freebill

    freebill_result = sync_wechat_local_db_to_freebill(
        db_storage_root=storage.root,
        refresh_source=False,
    )
    _WECHAT_ARCHIVE_LAST_SYNC_RESULT = {
        "mode": payload.get("mode") or "db_storage_live",
        "started_at": started_at,
        "finished_at": time.time(),
        "payload": payload,
        "result": result,
        "freebill": freebill_result,
    }
    return _WECHAT_ARCHIVE_LAST_SYNC_RESULT


def _enqueue_wechat_archive_sync(payload: dict[str, Any]) -> str:
    if _queue_has_wechat_sync_task():
        raise HTTPException(status_code=409, detail="微信归档同步任务已在队列中")
    run, _created = submit_local_job_once(job_type="archive.wechat-sync", payload=payload)
    return run.id


def _enqueue_wechat_db_live_sync(payload: dict[str, Any] | None = None) -> str:
    task_payload = {
        "mode": "db_storage_live",
        "save_media": True,
        **(payload or {}),
    }
    if _queue_has_wechat_sync_task():
        raise HTTPException(status_code=409, detail="微信数据库同步任务已在队列中")
    run, _created = submit_local_job_once(job_type="archive.wechat-sync", payload=task_payload)
    return run.id


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _parse_json(value: str | None) -> Any:
    if not value:
        return None
    try:
        import json

        return json.loads(value)
    except Exception:
        return value


def _archive_status_payload() -> dict[str, Any]:
    db_path = _settings_archive_db_path()
    payload: dict[str, Any] = {
        "db_path": os.fspath(db_path),
        "exists": db_path.exists(),
        "accounts": 0,
        "chats": 0,
        "messages": 0,
        "latest_collected_at": None,
    }
    if not db_path.exists():
        return payload

    conn = _connect_archive(readonly=True)
    try:
        payload["accounts"] = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
        payload["chats"] = conn.execute("SELECT COUNT(*) FROM chats").fetchone()[0]
        payload["messages"] = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        payload["latest_collected_at"] = conn.execute("SELECT MAX(collected_at) FROM messages").fetchone()[0]
        return payload
    finally:
        conn.close()


def _ensure_archive_schema_if_exists() -> None:
    db_path = _settings_archive_db_path()
    if not db_path.exists():
        return
    from pyxllib.autogui.wechat_archive import WeChatArchive

    WeChatArchive(db_path)


@dataclass(frozen=True)
class RemoteWeChatDeviceRef:
    entry: UserDevice
    remote_device_id: str
    public_device_id: str


def _has_user_device_context(session: Any, current_user: Any) -> bool:
    return hasattr(session, "exec") and getattr(current_user, "id", None) is not None


def _release_user_device_session(entry: UserDevice) -> None:
    entry_session = object_session(entry)
    if entry_session is not None:
        entry_session.expunge(entry)
        entry_session.close()


def _remote_wechat_device_public_id(entry_id: str, remote_device_id: str) -> str:
    return f"{REMOTE_WECHAT_DEVICE_PREFIX}{entry_id}:{quote(remote_device_id, safe='')}"


def _parse_remote_wechat_device_id(device_id: str | None) -> tuple[str, str] | None:
    if not device_id or not device_id.startswith(REMOTE_WECHAT_DEVICE_PREFIX):
        return None
    rest = device_id[len(REMOTE_WECHAT_DEVICE_PREFIX) :]
    entry_id, sep, encoded_remote_id = rest.partition(":")
    if not entry_id or not sep:
        return None
    return entry_id, unquote(encoded_remote_id)


def _remote_wechat_headers(entry: UserDevice) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {entry.token}",
        "X-Device-Token": entry.token,
    }


def _remote_wechat_base_url(entry: UserDevice) -> str:
    if entry.mode != "remote":
        raise HTTPException(status_code=400, detail="该设备不是远程设备")
    if not entry.server_url:
        raise HTTPException(status_code=400, detail="远程设备缺少后端地址")
    return entry.server_url.rstrip("/")


def _extract_remote_wechat_error(response: requests.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        detail = payload.get("detail") or payload.get("message") or payload.get("error")
        if isinstance(detail, str) and detail.strip():
            return detail.strip()
    return response.text.strip() or f"远程设备返回 HTTP {response.status_code}"


def _remote_wechat_json(
    ref: RemoteWeChatDeviceRef,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    timeout: int = 20,
) -> Any:
    query = {key: value for key, value in (params or {}).items() if value is not None}
    if ref.remote_device_id:
        query["device_id"] = ref.remote_device_id
    entry = ref.entry
    url = f"{_remote_wechat_base_url(entry)}/api{path}"
    headers = _remote_wechat_headers(entry)
    _release_user_device_session(entry)
    try:
        response = requests.get(
            url,
            headers=headers,
            params=query,
            proxies=REMOTE_DEVICE_DIRECT_PROXIES.copy(),
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"远程微信数据设备不可达：{exc}") from exc
    if response.status_code >= 400:
        raise HTTPException(status_code=response.status_code, detail=_extract_remote_wechat_error(response))
    try:
        return response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="远程微信数据接口返回了无效 JSON") from exc


def _remote_wechat_stream(
    ref: RemoteWeChatDeviceRef,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    timeout: int = 60,
) -> StreamingResponse:
    query = {key: value for key, value in (params or {}).items() if value is not None}
    if ref.remote_device_id:
        query["device_id"] = ref.remote_device_id
    entry = ref.entry
    url = f"{_remote_wechat_base_url(entry)}/api{path}"
    headers = _remote_wechat_headers(entry)
    _release_user_device_session(entry)
    try:
        response = requests.get(
            url,
            headers=headers,
            params=query,
            proxies=REMOTE_DEVICE_DIRECT_PROXIES.copy(),
            timeout=timeout,
            stream=True,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"远程微信资源不可达：{exc}") from exc
    if response.status_code >= 400:
        detail = _extract_remote_wechat_error(response)
        response.close()
        raise HTTPException(status_code=response.status_code, detail=detail)
    headers = {
        key: value
        for key, value in response.headers.items()
        if key.lower() in {"cache-control", "content-disposition", "content-length", "etag", "last-modified"}
    }
    return StreamingResponse(
        response.iter_content(chunk_size=64 * 1024),
        status_code=response.status_code,
        media_type=response.headers.get("content-type") or None,
        headers=headers,
        background=BackgroundTask(response.close),
    )


def _remote_user_device_entries(session: Any, current_user: Any) -> list[UserDevice]:
    if not _has_user_device_context(session, current_user):
        return []
    entries = list(
        session.exec(
            select(UserDevice)
            .where(
                UserDevice.user_id == current_user.id,
                UserDevice.is_active == True,  # noqa: E712
                UserDevice.mode == "remote",
            )
            .order_by(UserDevice.order_index, UserDevice.created_at)
        )
    )
    return [entry for entry in entries if not _is_loopback_server_url(entry.server_url)]


def _is_loopback_server_url(value: str | None) -> bool:
    if not value:
        return False
    host = (urlparse(value).hostname or "").strip().lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _resolve_remote_wechat_device(
    device_id: str | None,
    session: Any,
    current_user: Any,
) -> RemoteWeChatDeviceRef | None:
    parsed = _parse_remote_wechat_device_id(device_id)
    if not parsed:
        return None
    if not _has_user_device_context(session, current_user):
        raise HTTPException(status_code=404, detail=f"微信数据设备不存在：{device_id}")
    entry_id, remote_device_id = parsed
    entry = session.get(UserDevice, entry_id)
    if not entry or entry.user_id != current_user.id or not entry.is_active:
        raise HTTPException(status_code=404, detail=f"微信数据设备不存在：{device_id}")
    if entry.mode != "remote":
        raise HTTPException(status_code=400, detail="该微信数据设备不是远程设备")
    return RemoteWeChatDeviceRef(entry=entry, remote_device_id=remote_device_id, public_device_id=device_id or "")


def _remote_wechat_device_payloads(session: Any, current_user: Any) -> list[dict[str, Any]]:
    devices: list[dict[str, Any]] = []
    for entry in _remote_user_device_entries(session, current_user):
        try:
            payload = _remote_wechat_json(
                RemoteWeChatDeviceRef(entry=entry, remote_device_id="", public_device_id=""),
                "/wechat-archive/db-devices",
                timeout=8,
            )
            remote_items = payload.get("items") if isinstance(payload, dict) else []
            if not isinstance(remote_items, list):
                remote_items = []
            for item in remote_items:
                if not isinstance(item, dict):
                    continue
                remote_device_id = str(item.get("id") or entry.device_id or entry.entry_id)
                public_id = _remote_wechat_device_public_id(entry.entry_id, remote_device_id)
                entry_label = str(entry.name or entry.device_id or entry.entry_id).strip()
                remote_label = str(item.get("label") or remote_device_id).replace("（本机）", "").strip() or remote_device_id
                label = entry_label if entry_label in {remote_label, remote_device_id} else f"{entry_label} · {remote_label}"
                devices.append(
                    {
                        **item,
                        "id": public_id,
                        "device_id": remote_device_id,
                        "entry_id": entry.entry_id,
                        "remote": True,
                        "label": label,
                        "current": False,
                        "can_sync_live": False,
                        "server_url": entry.server_url,
                    }
                )
        except Exception as exc:
            public_id = _remote_wechat_device_public_id(entry.entry_id, entry.device_id or entry.entry_id)
            devices.append(
                {
                    "id": public_id,
                    "device_id": entry.device_id,
                    "entry_id": entry.entry_id,
                    "remote": True,
                    "label": f"{entry.name} · 微信数据",
                    "current": False,
                    "ready": False,
                    "exists": False,
                    "source_format": "unknown",
                    "db_storage_path": "",
                    "self_username": None,
                    "can_sync_live": False,
                    "server_url": entry.server_url,
                    "error": str(exc),
                }
            )
    return devices


def _extra_wechat_device_roots() -> list[Path]:
    raw = (os.environ.get("CODEYUN_WECHAT_DEVICE_ROOTS") or "").strip()
    if not raw:
        return []

    values: list[str] = []
    try:
        import json

        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            values.extend(str(value) for value in parsed.values())
        elif isinstance(parsed, list):
            values.extend(str(value) for value in parsed)
    except Exception:
        for item in raw.replace("\n", ";").split(";"):
            value = item.strip()
            if not value:
                continue
            if "=" in value:
                value = value.split("=", 1)[1].strip()
            values.append(value)

    return [Path(value).expanduser() for value in values if value]


def _wechat_official_device_roots() -> list[Path]:
    home = Path.home()
    candidates = [
        *_wechat_live_process_device_roots(),
        home / "Documents" / "xwechat_files",
        home / "Documents" / "WeChat Files",
        home / "AppData" / "Roaming" / "Tencent" / "xwechat",
        home / "AppData" / "Roaming" / "Tencent" / "WeChat",
    ]
    resolved: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        if not candidate.exists() or not candidate.is_dir():
            continue
        key = os.fspath(candidate.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        resolved.append(candidate)
    return resolved


def _tim_official_device_roots() -> list[Path]:
    try:
        from backend.core.messaging.tim_legacy_db import tim_account_roots

        return tim_account_roots()
    except Exception:
        return []


@lru_cache(maxsize=1)
def _wechat_live_process_device_roots() -> tuple[Path, ...]:
    if os.name != "nt":
        return ()
    command_lines: list[str] = []
    process_names = {"weixin.exe", "wechat.exe", "wechatappex.exe"}
    for proc in psutil.process_iter(["name", "cmdline"]):
        try:
            name = str(proc.info.get("name") or "").lower()
            if name not in process_names:
                continue
            cmdline = proc.info.get("cmdline") or []
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue
        if isinstance(cmdline, list):
            command_lines.append(" ".join(str(part) for part in cmdline))
        elif cmdline:
            command_lines.append(str(cmdline))
    paths: list[Path] = []
    for command_line in command_lines:
        for match in re.finditer(r'--wechat-files-path=(?:"([^"]+)"|(\S+))', command_line, re.IGNORECASE):
            raw = (match.group(1) or match.group(2) or "").strip()
            if raw:
                paths.append(Path(raw).expanduser())
    return tuple(paths)


def _wechat_fallback_device_roots() -> list[Path]:
    settings = get_settings()
    roots: list[Path] = [settings.data_dir]
    parent = settings.data_dir.parent
    if parent.exists():
        roots.extend(path for path in parent.iterdir() if path.is_dir() and path.name.startswith("codepc_"))
    return roots


def _dedupe_existing_paths(paths: list[Path]) -> list[Path]:
    deduped: list[Path] = []
    seen: set[str] = set()
    for path in paths:
        if not path.exists() or not path.is_dir():
            continue
        key = os.fspath(path.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(path)
    return deduped


def _wechat_reverse_data_roots() -> list[Path]:
    env_path = (os.environ.get("CODEYUN_WECHAT_REVERSE_ROOT") or "").strip()
    candidates = [Path(env_path).expanduser()] if env_path else []
    legacy_root = Path(r"C:\home\chenkunze\data\d2605微信逆向")
    candidates.append(legacy_root)
    db_storage_root = _settings_wechat_db_storage_path()
    candidates.append(db_storage_root.parents[1] if len(db_storage_root.parents) > 1 else db_storage_root.parent)
    return _dedupe_existing_paths(candidates)


def _wechat_codeyun_data_roots() -> list[Path]:
    settings = get_settings()
    candidates = [
        settings.data_dir / "wechat-ilink",
        settings.data_dir / "wechat_archive",
        settings.data_dir / "wechat_db",
        settings.data_dir / "wechat_legacy",
    ]
    return _dedupe_existing_paths(candidates)


def _wechat_storage_scan_roots() -> list[tuple[str, str, Path, bool]]:
    roots: list[tuple[str, str, Path, bool]] = []
    for root in _wechat_official_device_roots():
        roots.append((f"official:{root.name}", f"官方微信：{root.name}", root, _is_current_device_root(root)))
    for root in _tim_official_device_roots():
        roots.append((f"tim:{root.name}", f"TIM：{root.name}", root, False))
    for root in _wechat_reverse_data_roots():
        roots.append((f"reverse:{root.name}", f"逆向数据：{root.name}", root, False))
    for root in _wechat_codeyun_data_roots():
        roots.append((f"codeyun:{root.name}", f"CodeYun微信：{root.name}", root, False))

    deduped: list[tuple[str, str, Path, bool]] = []
    seen_paths: set[str] = set()
    seen_ids: set[str] = set()
    for root_id, label, path, current in roots:
        key = os.fspath(path.resolve()).lower()
        if key in seen_paths:
            continue
        next_id = root_id
        index = 2
        while next_id in seen_ids:
            next_id = f"{root_id}-{index}"
            index += 1
        seen_paths.add(key)
        seen_ids.add(next_id)
        deduped.append((next_id, label, path, current))
    return deduped


def _wechat_default_current_device_root(roots: list[Path]) -> Path | None:
    if not roots:
        return None
    from backend.core.messaging.wechat_agent import ATTENDANCE_ACCOUNT
    from pyxllib.autogui.wechat_accounts import account_archive_root

    account_root = account_archive_root(ATTENDANCE_ACCOUNT).resolve()
    for root in roots:
        if root.resolve() == account_root:
            return root
    settings = get_settings()
    # 已配置的微信归档优先于扫描到的官方目录，避免默认落到 TIM 等旁路数据。
    if _settings_wechat_db_storage_path().exists():
        return settings.data_dir
    try:
        if settings.data_dir.exists() and any(
            (
                settings.data_dir / rel
            ).exists()
            for rel in (
                Path("wechat_db/decrypted/db_storage"),
                Path("wechat_legacy/decrypted"),
                Path("tim_legacy/decrypted"),
            )
        ):
            return settings.data_dir
    except OSError:
        pass
    official_roots = _wechat_official_device_roots()
    if official_roots:
        official_resolved: set[str] = set(
            os.fspath(candidate.resolve()) for candidate in official_roots if candidate.exists()
        )
        for root in roots:
            if os.fspath(root.resolve() if root.exists() else root) in official_resolved:
                return root
        return official_roots[0]
    for root in roots:
        if root.resolve() == settings.data_dir.resolve():
            return root
    return roots[0]


def _wechat_device_roots() -> list[Path]:
    from pyxllib.autogui.wechat_accounts import list_account_archive_roots

    official_roots = _wechat_official_device_roots()
    roots = list(_extra_wechat_device_roots())
    roots.extend(_wechat_fallback_device_roots())
    roots.extend(official_roots)
    roots.extend(_tim_official_device_roots())
    roots.extend(list_account_archive_roots())

    current_root = _wechat_default_current_device_root(roots)
    deduped: list[Path] = []
    seen: set[str] = set()
    current_root_key = os.fspath(current_root.resolve() if current_root and current_root.exists() else Path("")).lower()
    for root in roots:
        key = os.fspath(root.resolve() if root.exists() else root).lower()
        if key not in seen:
            seen.add(key)
            deduped.append(root)

    def _sort_key(item: Path) -> tuple[int, str]:
        item_key = os.fspath(item.resolve() if item.exists() else item).lower()
        is_current = int(item_key == current_root_key)
        return (-is_current, item.name.lower())

    return sorted(deduped, key=_sort_key)


def _device_id_for_root(root: Path) -> str:
    return root.name


def _is_current_device_root(root: Path) -> bool:
    try:
        current_root = _wechat_default_current_device_root(_wechat_device_roots())
        if current_root is None:
            return False
        return root.resolve() == current_root.resolve()
    except OSError:
        return False


def _choose_wechat_storage_for_device(device_root: Path):
    from pyxllib.autogui.wechat_db import WeChatDbStorage
    from backend.core.messaging.wechat_legacy_db import WeChatLegacyDbStorage, has_legacy_wechat_live_source
    from backend.core.messaging.tim_legacy_db import TimLegacyDbStorage, has_tim_live_source

    is_current = _is_current_device_root(device_root)
    source = (os.environ.get("CODEYUN_WECHAT_DB_SOURCE") or "auto").strip().lower() if is_current else "auto"
    v4_path = _settings_wechat_db_storage_path_for_device(device_root)
    legacy_path = _settings_wechat_legacy_storage_path_for_device(device_root)
    tim_path = _settings_tim_legacy_storage_path_for_device(device_root)
    if source in {"legacy", "v3", "wechat3", "wechat_3"}:
        return WeChatLegacyDbStorage(legacy_path)
    if source in {"v4", "wechat4", "wechat_4"}:
        return WeChatDbStorage(v4_path)
    if source in {"tim", "tim_legacy", "qq", "qq_legacy"}:
        return TimLegacyDbStorage(tim_path)
    if _is_tim_account_root(device_root):
        return TimLegacyDbStorage(tim_path)

    v4_storage = WeChatDbStorage(v4_path)
    try:
        if v4_storage.status().get("ready"):
            return v4_storage
    except Exception:
        pass

    legacy_storage = WeChatLegacyDbStorage(legacy_path)
    try:
        if legacy_storage.status().get("ready") or (is_current and has_legacy_wechat_live_source()):
            return legacy_storage
    except Exception:
        pass
    tim_storage = TimLegacyDbStorage(tim_path)
    try:
        if tim_storage.status().get("ready") or (is_current and has_tim_live_source()):
            return tim_storage
    except Exception:
        pass
    return v4_storage


def _wechat_storage_status(storage) -> dict[str, Any]:
    status = storage.status()
    if "source_format" not in status:
        status["source_format"] = "wechat_4"
    return status


def _wechat_db_device_payload(device_root: Path) -> dict[str, Any]:
    storage = _choose_wechat_storage_for_device(device_root)
    try:
        status = _wechat_storage_status(storage)
    except Exception as exc:
        status = {
            "db_storage_path": os.fspath(getattr(storage, "root", "")),
            "source_format": "unknown",
            "exists": False,
            "ready": False,
            "databases": {},
            "error": str(exc),
        }
    device_id = _device_id_for_root(device_root)
    is_current = _is_current_device_root(device_root)
    label = f"{device_id}（本机）" if is_current else device_id
    return {
        "id": device_id,
        "label": label,
        "current": is_current,
        "ready": bool(status.get("ready")),
        "exists": bool(status.get("exists")),
        "source_format": status.get("source_format") or "unknown",
        "db_storage_path": status.get("db_storage_path") or os.fspath(getattr(storage, "root", "")),
        "self_username": status.get("self_username"),
        "can_sync_live": is_current or status.get("source_format") == "tim_legacy",
        "error": status.get("error"),
    }


def _wechat_db_devices_payload(session: Any = None, current_user: Any = None) -> list[dict[str, Any]]:
    items = [_wechat_db_device_payload(root) for root in _wechat_device_roots()]
    visible_items = [item for item in items if item["current"] or item["ready"] or item["exists"]]
    visible_items.extend(_remote_wechat_device_payloads(session, current_user))
    return visible_items


def _wechat_storage_roots_payload() -> list[dict[str, Any]]:
    items = []
    for device_id, label, root, current in _wechat_storage_scan_roots():
        storage = _choose_wechat_storage_for_device(root)
        try:
            status = _wechat_storage_status(storage)
        except Exception as exc:
            status = {
                "db_storage_path": os.fspath(getattr(storage, "root", "")),
                "source_format": "unknown",
                "exists": False,
                "ready": False,
                "error": str(exc),
            }
        item = {
            "device_id": device_id,
            "label": label,
            "device_root": os.fspath(root),
            "db_storage_path": status.get("db_storage_path") or os.fspath(getattr(storage, "root", "")),
            "current": current,
            "source_format": status.get("source_format") or "unknown",
            "ready": bool(status.get("ready")),
            "exists": bool(status.get("exists")),
        }
        items.append(item)
    return items


def _wechat_storage_root_from_request(device_id: str | None) -> Path:
    if device_id:
        for root_id, _label, root, _current in _wechat_storage_scan_roots():
            if root_id == device_id:
                return root
        raise HTTPException(status_code=400, detail=f"未知微信数据设备：{device_id}")
    return _resolve_wechat_device_root(None)


def _normalize_wechat_storage_absolute_path(
    root: Path,
    path: str,
    absolute_path: str,
) -> Path:
    if absolute_path.strip():
        target = Path(absolute_path.strip())
    elif path.strip():
        target = root / path.strip()
    else:
        target = root

    normalized_target = target.resolve(strict=False)
    scope_roots = [root]
    if absolute_path.strip():
        scope_roots = [item[2] for item in _wechat_storage_scan_roots()]

    normalized_scope_roots = [scope_root.resolve(strict=False) for scope_root in scope_roots]
    target_key = os.path.normcase(os.fspath(normalized_target))
    matched = False
    for scope_root in normalized_scope_roots:
        scope_key = os.path.normcase(os.fspath(scope_root))
        try:
            if os.path.commonpath([target_key, scope_key]) == scope_key:
                matched = True
                break
        except ValueError:
            continue

    if not matched:
        raise HTTPException(status_code=400, detail="微信路径越界")

    return target


def _merge_wechat_directory_usage_stats(target: Path, payload: dict, session: Session | None = None) -> None:
    items = payload.get("items") or []
    directory_items = [item for item in items if item.get("is_dir")]
    if not directory_items:
        return
    if all(item.get("recursive_total_bytes") is not None for item in directory_items):
        return

    try:
        from backend.core.resources.storage_usage import collect_directory_usage

        summary = collect_directory_usage(
            target,
            top_limit=max(len(items), 1000),
            session=session,
        )
    except Exception:
        return

    usage_by_name = {entry.name: entry for entry in summary.top_entries}
    for item in directory_items:
        entry = usage_by_name.get(str(item.get("name") or ""))
        if entry is None:
            continue
        item["recursive_total_bytes"] = entry.logical_size_bytes
        item["recursive_file_count"] = entry.file_count
        item["latest_descendant_modified_at"] = (
            int(entry.modified_at * 1000) if entry.modified_at is not None else item.get("modified_at")
        )
        item["direct_file_count"] = item.get("direct_file_count")
        item["direct_file_bytes"] = item.get("direct_file_bytes")


def _resolve_wechat_device_root(device_id: str | None = None) -> Path:
    roots = _wechat_device_roots()
    if device_id:
        for root in roots:
            if _device_id_for_root(root) == device_id:
                return root
        raise HTTPException(status_code=404, detail=f"微信数据设备不存在：{device_id}")
    from backend.core.messaging.wechat_agent import ATTENDANCE_ACCOUNT
    from pyxllib.autogui.wechat_accounts import account_archive_root

    account_root = account_archive_root(ATTENDANCE_ACCOUNT).resolve()
    for root in roots:
        if root.resolve() == account_root:
            return root
    raise HTTPException(status_code=503, detail="微信机器人 4102 的本机归档尚未就绪")


def _open_wechat_db_storage(device_id: str | None = None):
    return _choose_wechat_storage_for_device(_resolve_wechat_device_root(device_id))


def _wechat_chat_book_source(
    storage: Any,
    *,
    chat_username: str,
    device_id: str | None,
) -> tuple[dict[str, Any], str]:
    items = storage.list_chats(limit=1000, q=chat_username, include_folded_entry=True)
    chat = next(
        (item for item in items if str(item.get("username") or "") == chat_username),
        None,
    )
    if chat is None:
        raise HTTPException(status_code=404, detail="微信会话不存在")
    if str(chat.get("chat_type") or "") != "chatroom":
        raise HTTPException(status_code=422, detail="当前成书功能只处理微信群聊")
    resolved_device_id = device_id or _device_id_for_root(_resolve_wechat_device_root(None))
    return chat, book_cache_key(
        device_id=resolved_device_id,
        chat_username=chat_username,
        first_time=chat.get("first_time"),
        last_time=chat.get("last_time"),
        message_count=int(chat.get("message_count") or 0),
    )


def _public_wechat_chat_book_snapshot(snapshot: dict[str, Any] | None) -> dict[str, Any] | None:
    if not snapshot:
        return None
    private_fields = {
        "leaf_results",
        "synthesis_results",
        "monthly_results",
        "final_payload",
    }
    return {key: value for key, value in snapshot.items() if key not in private_fields}


def _local_wechat_media_roots(device_id: str | None, kind: str) -> list[Path]:
    device_root = _resolve_wechat_device_root(device_id)
    candidates = [
        _settings_wechat_legacy_storage_path_for_device(device_root).parent / "exported_media" / kind,
        _settings_wechat_db_storage_path_for_device(device_root).parent / "exported_media" / kind,
        _settings_tim_legacy_storage_path_for_device(device_root).parent / "exported_media" / kind,
    ]
    roots: list[Path] = []
    seen: set[str] = set()
    for root in candidates:
        key = os.fspath(root.resolve() if root.exists() else root).lower()
        if key not in seen:
            seen.add(key)
            roots.append(root)
    return roots


@router.get("/storage-roots")
def list_wechat_storage_roots():
    return {"items": _wechat_storage_roots_payload()}


@router.get("/storage-directory")
def list_wechat_storage_directory(
    device_id: Annotated[str | None, Query(max_length=200)] = None,
    path: str = "",
    absolute_path: str = "",
    session: Session = Depends(get_session),
):
    root = _wechat_storage_root_from_request(device_id)
    target = _normalize_wechat_storage_absolute_path(root, path, absolute_path)
    if not target.exists():
        raise HTTPException(status_code=404, detail="路径不存在")
    if not target.is_dir():
        raise HTTPException(status_code=400, detail="路径不是目录")

    from backend.api.filesystem import list_directory_items

    payload = list_directory_items(
        absolute_path=os.fspath(target.resolve(strict=False)),
        session=session,
    )
    _merge_wechat_directory_usage_stats(target, payload, session)
    return {
        "device_id": _device_id_for_root(root),
        "device_root": os.fspath(root),
        "items": payload.get("items", []),
        "current_path": payload.get("current_path", ""),
        "absolute_path": payload.get("absolute_path", ""),
    }


@router.get("/db-devices")
def list_wechat_db_devices(
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    return {"items": _wechat_db_devices_payload(session, current_user)}


@router.get("/status")
def get_wechat_archive_status():
    return _archive_status_payload()


@router.get("/db-status")
def get_wechat_db_status(
    device_id: Annotated[str | None, Query(max_length=200)] = None,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    remote = _resolve_remote_wechat_device(device_id, session, current_user)
    if remote:
        status = _remote_wechat_json(remote, "/wechat-archive/db-status")
        if isinstance(status, dict):
            status["device_id"] = remote.public_device_id
            status["remote_device_id"] = remote.remote_device_id
            status["entry_id"] = remote.entry.entry_id
            status["remote"] = True
        return status
    storage = _open_wechat_db_storage(device_id)
    try:
        status = _wechat_storage_status(storage)
        status["device_id"] = _device_id_for_root(_resolve_wechat_device_root(device_id))
        return status
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"微信数据库读取失败：{exc}") from exc


@router.post("/db-sync-live")
def sync_wechat_db_from_live(
    device_id: Annotated[str | None, Query(max_length=200)] = None,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    if _resolve_remote_wechat_device(device_id, session, current_user):
        raise HTTPException(status_code=400, detail="只能同步当前节点正在运行的微信数据")
    device_root = _resolve_wechat_device_root(device_id)
    from pyxllib.autogui.wechat_accounts import list_account_archive_roots

    if not _is_current_device_root(device_root) and not _is_tim_account_root(device_root) and device_root not in list_account_archive_roots():
        raise HTTPException(status_code=400, detail="只能同步本机正在运行的微信数据")
    storage = _choose_wechat_storage_for_device(device_root)
    try:
        return storage.sync_from_live(export_media=True)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"微信数据库同步失败：{exc}") from exc


@router.get("/live-accounts")
def get_wechat_live_accounts():
    """只读枚举进程账号及默认发信号；不触发消息发送。"""
    from backend.core.messaging.wechat_agent import ATTENDANCE_ACCOUNT
    from pyxllib.autogui.weixin4_instrumentation import list_live_accounts

    return {"default_sender_account_id": ATTENDANCE_ACCOUNT, "accounts": list_live_accounts()}


@router.post("/send-text")
def send_wechat_text(payload: WeChatSendTextRequest):
    """Send plain text through the version-pinned process API; never use GUI fallback."""
    try:
        from backend.core.messaging.wechat_agent import ATTENDANCE_ACCOUNT
        from pyxllib.autogui.weixin4_instrumentation import send_text

        return send_text(payload.recipient, payload.text, sender_account_id=payload.sender_account_id or ATTENDANCE_ACCOUNT)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"微信 API 发送失败（已禁止 GUI 回退）：{exc}") from exc


@router.post("/send-image")
def send_wechat_image(payload: WeChatSendImageRequest):
    """Pinned clipboard/GUI image delivery, with archive verification and no retry."""
    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
    ensure_attendance_engine_importable()
    import xlproject.loadenv  # noqa: F401
    from backend.core.messaging.wechat_media_delivery import send_image

    try:
        return send_image(payload.recipient, payload.path, sender_account_id=payload.sender_account_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"图片送达未确认，请核对消息后再处理，勿盲目重发：{exc}") from exc


@router.post("/send-file")
def send_wechat_file(payload: WeChatSendFileRequest):
    """Pinned clipboard file delivery, verified against archived file content."""
    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
    ensure_attendance_engine_importable()
    import xlproject.loadenv  # noqa: F401
    from backend.core.messaging.wechat_media_delivery import send_file

    try:
        return send_file(payload.recipient, payload.path, sender_account_id=payload.sender_account_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"文件送达未确认，请核对消息后再处理，勿盲目重发：{exc}") from exc


@router.get("/quote-targets")
def find_wechat_quote_targets(
    chat_id: str = Query(min_length=1, max_length=200),
    sender_account_id: str = Query(min_length=1, max_length=200),
    local_id: int | None = Query(None, ge=1),
    text: str | None = Query(None, min_length=1, max_length=500, pattern=r"\S"),
    exclude_local_ids: list[int] = Query([]),
):
    """Read-only archive lookup (no GUI): found/ambiguous/missing/unquotable in this chat/account."""
    from backend.core.messaging.wechat_media_delivery import find_quote_targets

    try:
        return find_quote_targets(chat_id, sender_account_id=sender_account_id, local_id=local_id, text=text,
                                  exclude_local_ids=exclude_local_ids)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"引用目标定位失败（归档不可读或账号未初始化）：{type(exc).__name__}: {exc}") from exc


@router.post("/quote-reply")
def send_wechat_quote_reply(payload: WeChatQuoteReplyRequest):
    """Native quote card driven by the desktop GUI (the process API has no quote send),
    verified by archive readback; never retried."""
    from backend.core.messaging.wechat_media_delivery import quote_reply

    try:
        return quote_reply(payload.chat_id, payload.source_local_id, payload.text,
                           sender_account_id=payload.sender_account_id)
    except Exception as exc:
        committed = getattr(exc, "committed", None)
        if committed is False:
            raise HTTPException(status_code=409, detail={"committed": False, "error": f"引用回复未发出：{exc}"}) from exc
        raise HTTPException(status_code=502, detail={"committed": committed, "error":
                            f"引用回复送达未确认，请核对消息后再处理，勿盲目重发：{exc}"}) from exc


@router.get("/db-schema")
def get_wechat_db_schema(
    device_id: Annotated[str | None, Query(max_length=200)] = None,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    remote = _resolve_remote_wechat_device(device_id, session, current_user)
    if remote:
        payload = _remote_wechat_json(remote, "/wechat-archive/db-schema")
        if isinstance(payload, dict):
            payload["device_id"] = remote.public_device_id
            payload["remote_device_id"] = remote.remote_device_id
            payload["entry_id"] = remote.entry.entry_id
            payload["remote"] = True
    return payload


def _find_wechat_chat_book_run(
    cache_key: str,
    *,
    user_id: int,
    active_only: bool = False,
):
    for run in list_local_job_runs(user_id=user_id, limit=100):
        if run.job_type != "library.wechat-chat-book":
            continue
        if str((run.input_json or {}).get("cache_key") or "") != cache_key:
            continue
        if active_only and run.status not in {"queued", "running"}:
            continue
        return run
    return None


def _serialize_wechat_chat_book_local_run(run) -> dict[str, Any]:
    payload = serialize_local_job_run(run)
    status_map = {
        "succeeded": "completed",
        "interrupted": "failed",
    }
    inputs = run.input_json or {}
    return {
        **payload,
        "task_id": run.id,
        "kind": "wechat-chat-book",
        "status": status_map.get(run.status, run.status),
        "running": run.status in {"queued", "running"},
        "created_at": run.queued_at,
        "metadata": {
            "cache_key": inputs.get("cache_key"),
            "chat_username": inputs.get("chat_username"),
            "chat_name": inputs.get("chat_name"),
        },
        "elapsed_ms": int(round(((run.finished_at or time.time()) - run.queued_at) * 1000)),
    }


def run_wechat_chat_book_local_job_payload(context, payload: dict[str, Any]) -> dict[str, Any]:
    user_id = int(payload.get("user_id") or 0)
    cache_key = str(payload.get("cache_key") or "").strip()
    username = str(payload.get("chat_username") or "").strip()
    chat_name = str(payload.get("chat_name") or username)
    editor_name = str(payload.get("editor_name") or "")
    title = str(payload.get("title") or "").strip()
    device_id = payload.get("device_id")
    bookshelf_id = payload.get("bookshelf_id")
    start_time = payload.get("start_time")
    end_time = payload.get("end_time")
    if user_id <= 0 or not cache_key or not username or not title:
        raise ValueError("微信成书任务参数不完整。")

    try:
        with Session(engine) as task_session:
            task_user = task_session.get(User, user_id)
            if task_user is None:
                raise WeChatChatBookError("成书用户不存在")
            runtime = resolve_ai_app_runtime_config(
                session=task_session,
                current_user=task_user,
                app_id=AI_APP_WECHAT_CHAT_BOOK,
            )
        task_storage = _open_wechat_db_storage(device_id)

        def update_progress(progress: dict[str, Any]) -> None:
            phase = str(progress.get("phase") or "extracting")
            if phase == "monthly_editing":
                current = int(progress.get("month_done_count") or 0)
                total = int(progress.get("month_target_count") or 0)
                message = f"正在编辑月度事件 {current}/{total}"
            else:
                current = int(progress.get("done_count") or 0)
                total = int(progress.get("target_count") or 0)
                message = f"正在识别群聊事件 {current}/{total}" if total else "正在生成群聊事件集"
            context.heartbeat(
                stage=phase,
                message=message,
                progress_current=current,
                progress_total=total,
                metadata={"cache_key": cache_key},
            )

        document, snapshot = generate_wechat_chat_book(
            storage=task_storage,
            user_id=user_id,
            cache_key=cache_key,
            chat_username=username,
            chat_name=chat_name,
            editor_name=editor_name,
            title=title,
            runtime=runtime,
            start_time=start_time,
            end_time=end_time,
            progress_callback=update_progress,
        )
        from backend.core.library.rich_text_management import upsert_derived_rich_text_book

        with Session(engine) as task_session:
            task_user = task_session.get(User, user_id)
            if task_user is None:
                raise WeChatChatBookError("成书用户不存在")
            book = upsert_derived_rich_text_book(
                session=task_session,
                current_user=task_user,
                document=document,
                source_kind=f"wechat-chat-book:{hashlib.sha256(username.encode()).hexdigest()[:24]}",
                book_kind="wechat-chat-book",
                bookshelf_id=bookshelf_id,
                cover_color="#526f5d",
                metadata={
                    "chat_username": username,
                    "chat_name": chat_name,
                    "cache_key": cache_key,
                    "pipeline_version": snapshot.get("pipeline_version"),
                    "statistics": snapshot.get("statistics"),
                },
            )
        snapshot["book_id"] = book.id
        snapshot["library_path"] = "/notes/library"
        write_snapshot(user_id, cache_key, snapshot)
        return {
            "cache_key": cache_key,
            "book_id": book.id,
            "title": book.title,
            "estimated_page_count": book.estimated_page_count,
            "library_path": "/notes/library",
        }
    except Exception as exc:
        failed = read_snapshot(user_id, cache_key) or {
            "cache_key": cache_key,
            "chat_username": username,
            "chat_name": chat_name,
        }
        failed.update({"status": "error", "error": str(exc), "updated_at": time.time()})
        write_snapshot(user_id, cache_key, failed)
        raise
    storage = _open_wechat_db_storage(device_id)
    try:
        return {
            "items": storage.schema_overview(),
            "db_storage_path": os.fspath(storage.root),
            "device_id": _device_id_for_root(_resolve_wechat_device_root(device_id)),
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"微信数据库 schema 读取失败：{exc}") from exc


@router.get("/db-chats")
def list_wechat_db_chats(
    device_id: Annotated[str | None, Query(max_length=200)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
    offset: Annotated[int, Query(ge=0)] = 0,
    scope: Annotated[Literal["main", "folded", "all"], Query()] = "main",
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    remote = _resolve_remote_wechat_device(device_id, session, current_user)
    if remote:
        payload = _remote_wechat_json(
            remote,
            "/wechat-archive/db-chats",
            params={"q": q, "limit": limit, "offset": offset, "scope": scope},
        )
        if isinstance(payload, dict):
            payload["device_id"] = remote.public_device_id
            payload["remote_device_id"] = remote.remote_device_id
            payload["entry_id"] = remote.entry.entry_id
            payload["remote"] = True
        return payload
    storage = _open_wechat_db_storage(device_id)
    try:
        folded = True if scope == "folded" else None
        include_folded_entry = scope == "main"
        return {
            "items": storage.list_chats(
                limit=limit,
                offset=offset,
                q=q,
                folded=folded,
                include_folded_entry=include_folded_entry,
            ),
            "total": storage.count_chats(q=q, folded=folded, include_folded_entry=include_folded_entry),
            "db_storage_path": os.fspath(storage.root),
            "device_id": _device_id_for_root(_resolve_wechat_device_root(device_id)),
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"微信数据库会话读取失败：{exc}") from exc


def _merge_wechat_live_fragments(payload: dict[str, Any], *, order: str) -> dict[str, Any]:
    """Return one public message list, hiding persisted/WAL storage boundaries.

    Legacy WeChat may expose not-yet-checkpointed messages as provisional WAL
    fragments.  Callers should not understand or merge that storage detail, so
    this adapter normalizes fragments to the regular message shape, removes
    obvious duplicates, and marks provisional records explicitly.
    """

    result = dict(payload)
    items = [dict(item) for item in result.get("items") or [] if isinstance(item, dict)]
    fragments = [item for item in result.pop("live_wal_fragments", []) if isinstance(item, dict)]
    existing_text = {str(item.get("message_text") or item.get("message_content") or "").strip() for item in items}
    provisional: list[dict[str, Any]] = []
    for fragment in fragments:
        message_text = str(fragment.get("message_text") or "").strip()
        if not message_text or message_text in existing_text:
            continue
        existing_text.add(message_text)
        identity = "\x1f".join(
            str(fragment.get(key) or "")
            for key in ("source_db", "frame_index", "page_no", "message_text", "media_path_hint")
        )
        local_id = -int(hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12], 16)
        provisional.append(
            {
                "local_id": local_id,
                "raw_local_id": None,
                "source_db": fragment.get("source_db"),
                "server_id": None,
                "local_type": None,
                "local_type_normalized": None,
                "sort_seq": None,
                "sender_username": fragment.get("sender_username_hint"),
                "sender_name": fragment.get("sender_name_hint"),
                "sender_avatar_data_url": None,
                "create_time": None,
                "create_time_text": "实时增量（待归档）",
                "status": None,
                "upload_status": None,
                "download_status": None,
                "server_seq": None,
                "origin_source": None,
                "source": fragment.get("source"),
                "message_content": message_text,
                "message_text": message_text,
                "compress_content": None,
                "source_text": None,
                "appmsg": None,
                "packed_info_size": None,
                "resource": fragment.get("resource"),
                "provisional": True,
            }
        )
    result["items"] = provisional + items if order == "desc" else items + provisional
    result["provisional_count"] = len(provisional)
    result["item_count"] = len(result["items"])
    return result


@router.get("/db-messages")
def list_wechat_db_messages(
    chat_username: Annotated[str, Query(min_length=1, max_length=200, description="唯一微信会话 ID")],
    device_id: Annotated[str | None, Query(max_length=200, description="可选的 CodeYun 微信设备 ID")] = None,
    q: Annotated[str | None, Query(max_length=200, description="可选的消息正文搜索词")] = None,
    message_type: Annotated[str | None, Query(max_length=40, description="可选的规范化消息类型")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE, description="本页最多返回的消息数")] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0, description="持久化消息分页偏移")] = 0,
    order: Annotated[Literal["asc", "desc"], Query(description="消息顺序")] = "desc",
    include_resources: Annotated[bool, Query(description="是否解析并导出图片、文件等可读资源")] = True,
    known_total: Annotated[int | None, Query(ge=0, description="调用方已知总数，用于跳过重复计数")] = None,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    """Read one normalized message page including provisional live messages.

    The endpoint owns archive/WAL merging, duplicate suppression, sender names,
    and media export.  Callers consume ``items`` and must not inspect storage
    files or merge ``live_wal_fragments`` themselves. ``total`` remains the
    persisted-message total; ``item_count`` and ``provisional_count`` describe
    the returned page.
    """

    remote = _resolve_remote_wechat_device(device_id, session, current_user)
    if remote:
        payload = _remote_wechat_json(
            remote,
            "/wechat-archive/db-messages",
            params={
                "chat_username": chat_username,
                "q": q,
                "message_type": message_type,
                "limit": limit,
                "offset": offset,
                "order": order,
                "include_resources": include_resources,
                "known_total": known_total,
            },
            timeout=30,
        )
        if isinstance(payload, dict):
            payload = _merge_wechat_live_fragments(payload, order=order)
            payload["device_id"] = remote.public_device_id
            payload["remote_device_id"] = remote.remote_device_id
            payload["entry_id"] = remote.entry.entry_id
            payload["remote"] = True
        return payload
    storage = _open_wechat_db_storage(device_id)
    try:
        kwargs = {
            "chat_username": chat_username,
            "q": q,
            "message_type": message_type,
            "limit": limit,
            "offset": offset,
            "order": order,
            "include_resources": include_resources,
        }
        if known_total is not None and "known_total" in inspect.signature(storage.list_messages).parameters:
            kwargs["known_total"] = known_total
        payload = _merge_wechat_live_fragments(storage.list_messages(**kwargs), order=order)
        return {
            **payload,
            "db_storage_path": os.fspath(storage.root),
            "device_id": _device_id_for_root(_resolve_wechat_device_root(device_id)),
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"微信数据库消息读取失败：{exc}") from exc


@router.get("/db-message-count")
def count_wechat_db_messages(
    chat_username: Annotated[str, Query(min_length=1, max_length=200)],
    device_id: Annotated[str | None, Query(max_length=200)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    message_type: Annotated[str | None, Query(max_length=40)] = None,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    remote = _resolve_remote_wechat_device(device_id, session, current_user)
    if remote:
        payload = _remote_wechat_json(
            remote,
            "/wechat-archive/db-message-count",
            params={"chat_username": chat_username, "q": q, "message_type": message_type},
        )
        if isinstance(payload, dict):
            payload["device_id"] = remote.public_device_id
            payload["remote_device_id"] = remote.remote_device_id
            payload["entry_id"] = remote.entry.entry_id
            payload["remote"] = True
        return payload
    storage = _open_wechat_db_storage(device_id)
    try:
        payload = storage.count_messages(
            chat_username=chat_username,
            q=q,
            message_type=message_type,
        )
        return {
            **payload,
            "db_storage_path": os.fspath(storage.root),
            "device_id": _device_id_for_root(_resolve_wechat_device_root(device_id)),
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"微信数据库消息计数失败：{exc}") from exc


@router.get("/db-chat-book/status")
def get_wechat_chat_book_status(
    chat_username: Annotated[str, Query(min_length=1, max_length=200)],
    device_id: Annotated[str | None, Query(max_length=200)] = None,
    current_user: User = Depends(get_current_active_user),
):
    if device_id and device_id.startswith(REMOTE_WECHAT_DEVICE_PREFIX):
        raise HTTPException(status_code=422, detail="远程微信数据暂不支持直接成书")
    storage = _open_wechat_db_storage(device_id)
    chat, cache_key = _wechat_chat_book_source(
        storage,
        chat_username=chat_username,
        device_id=device_id,
    )
    local_run = _find_wechat_chat_book_run(cache_key, user_id=int(current_user.id), active_only=True)
    task = _serialize_wechat_chat_book_local_run(local_run) if local_run is not None else None
    return {
        "cache_key": cache_key,
        "chat_name": chat.get("name") or chat_username,
        "snapshot": _public_wechat_chat_book_snapshot(read_snapshot(int(current_user.id), cache_key)),
        "task": task,
    }


@router.get("/db-chat-book/tasks/{task_id}")
def get_wechat_chat_book_task(
    task_id: str,
    current_user: User = Depends(get_current_active_user),
):
    local_run = next(
        (
            run
            for run in list_local_job_runs(user_id=int(current_user.id), limit=100)
            if run.id == task_id and run.job_type == "library.wechat-chat-book"
        ),
        None,
    )
    if local_run is None:
        raise HTTPException(status_code=404, detail="成书任务不存在或已过期")
    return _serialize_wechat_chat_book_local_run(local_run)


@router.post("/db-chat-book/start")
def start_wechat_chat_book(
    payload: WeChatChatBookStartRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    if current_user.id is None:
        raise HTTPException(status_code=403, detail="当前用户无效")
    if payload.device_id and payload.device_id.startswith(REMOTE_WECHAT_DEVICE_PREFIX):
        raise HTTPException(status_code=422, detail="远程微信数据暂不支持直接成书")
    if payload.start_time and payload.end_time and payload.start_time >= payload.end_time:
        raise HTTPException(status_code=422, detail="开始时间必须早于结束时间")
    storage = _open_wechat_db_storage(payload.device_id)
    chat, cache_key = _wechat_chat_book_source(
        storage,
        chat_username=payload.chat_username,
        device_id=payload.device_id,
    )
    if payload.start_time or payload.end_time:
        scoped_key = f"{cache_key}|{payload.start_time or 0}|{payload.end_time or 0}"
        cache_key = hashlib.sha256(scoped_key.encode("utf-8")).hexdigest()[:24]
    existing = read_snapshot(int(current_user.id), cache_key)
    if existing and existing.get("status") == "done" and not payload.force:
        return {
            "cached": True,
            "cache_key": cache_key,
            "snapshot": _public_wechat_chat_book_snapshot(existing),
            "task": None,
        }
    active_run = _find_wechat_chat_book_run(cache_key, user_id=int(current_user.id), active_only=True)
    if active_run is not None:
        return {
            "cached": False,
            "cache_key": cache_key,
            "snapshot": _public_wechat_chat_book_snapshot(existing),
            "task": _serialize_wechat_chat_book_local_run(active_run),
        }
    if payload.force:
        snapshot_path(int(current_user.id), cache_key).unlink(missing_ok=True)
        existing = None

    runtime = resolve_ai_app_runtime_config(
        session=session,
        current_user=current_user,
        app_id=AI_APP_WECHAT_CHAT_BOOK,
    )
    user_id = int(current_user.id)
    editor_name = current_user.username
    username = str(chat.get("username") or payload.chat_username)
    chat_name = str(chat.get("name") or username)
    title = payload.title.strip() or (
        "未来社微信分部群志"
        if chat_name == "未来社微信分部"
        else f"{chat_name}群志"
    )
    device_id = payload.device_id
    bookshelf_id = payload.bookshelf_id
    start_time = payload.start_time
    end_time = payload.end_time

    del runtime  # Preflight only; the detached worker resolves credentials at execution time.
    local_run, _created = submit_local_job_once(
        job_type="library.wechat-chat-book",
        user_id=user_id,
        payload={
            "user_id": user_id,
            "cache_key": cache_key,
            "chat_username": username,
            "chat_name": chat_name,
            "editor_name": editor_name,
            "title": title,
            "device_id": device_id,
            "bookshelf_id": bookshelf_id,
            "start_time": start_time,
            "end_time": end_time,
        },
        dedup_key=f"wechat-chat-book:{cache_key}",
    )
    return {
        "cached": False,
        "cache_key": cache_key,
        "snapshot": _public_wechat_chat_book_snapshot(existing),
        "task": _serialize_wechat_chat_book_local_run(local_run),
    }


@router.get("/db-message-types")
def list_wechat_db_message_types(
    device_id: Annotated[str | None, Query(max_length=200)] = None,
    chat_username: Annotated[str | None, Query(max_length=200)] = None,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    remote = _resolve_remote_wechat_device(device_id, session, current_user)
    if remote:
        return _remote_wechat_json(
            remote,
            "/wechat-archive/db-message-types",
            params={"chat_username": chat_username},
        )
    storage = _open_wechat_db_storage(device_id)
    try:
        return {"items": storage.message_types(chat_username=chat_username)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"微信数据库消息类型读取失败：{exc}") from exc


@router.get("/db-media/{kind}/{file_name}")
def get_wechat_db_media_file(
    kind: Literal["image", "video", "file"],
    file_name: str,
    device_id: Annotated[str | None, Query(max_length=200)] = None,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    remote = _resolve_remote_wechat_device(device_id, session, current_user)
    if remote:
        return _remote_wechat_stream(remote, f"/wechat-archive/db-media/{kind}/{file_name}")
    for root_candidate in _local_wechat_media_roots(device_id, kind):
        root = root_candidate.resolve()
        path = (root / file_name).resolve()
        if str(path).startswith(str(root)) and path.exists():
            return FileResponse(path, filename=file_name)
    raise HTTPException(status_code=404, detail="资源文件不存在或尚未导出")


@router.get("/db-tables")
def list_wechat_db_tables(
    database: Annotated[str, Query(min_length=1, max_length=40)],
    device_id: Annotated[str | None, Query(max_length=200)] = None,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    remote = _resolve_remote_wechat_device(device_id, session, current_user)
    if remote:
        return _remote_wechat_json(remote, "/wechat-archive/db-tables", params={"database": database})
    storage = _open_wechat_db_storage(device_id)
    try:
        return {"items": storage.list_tables(database)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"微信数据库表读取失败：{exc}") from exc


@router.get("/db-table-rows")
def list_wechat_db_table_rows(
    database: Annotated[str, Query(min_length=1, max_length=40)],
    table: Annotated[str, Query(min_length=1, max_length=120)],
    device_id: Annotated[str | None, Query(max_length=200)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0)] = 0,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    remote = _resolve_remote_wechat_device(device_id, session, current_user)
    if remote:
        return _remote_wechat_json(
            remote,
            "/wechat-archive/db-table-rows",
            params={"database": database, "table": table, "q": q, "limit": limit, "offset": offset},
            timeout=30,
        )
    storage = _open_wechat_db_storage(device_id)
    try:
        return storage.browse_table(database=database, table=table, q=q, limit=limit, offset=offset)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"微信数据库表数据读取失败：{exc}") from exc


@router.get("/chats")
def list_wechat_archive_chats():
    db_path = _settings_archive_db_path()
    if not db_path.exists():
        return {"items": [], "db_path": os.fspath(db_path)}
    _ensure_archive_schema_if_exists()

    conn = _connect_archive(readonly=True)
    try:
        rows = conn.execute(
            """
            SELECT
                c.id,
                c.name,
                c.chat_type,
                c.remark,
                c.group_member_count,
                c.status,
                c.last_error,
                cfg.enabled AS sync_enabled,
                cfg.priority AS sync_priority,
                cfg.sync_latest,
                cfg.backfill_history,
                ss.loaded_count,
                ss.scroll_count,
                ss.reached_top,
                ss.last_incremental_at,
                ss.last_history_at,
                ss.last_success_at,
                ss.consecutive_failures,
                ss.next_due_at,
                ss.updated_at AS sync_updated_at,
                COUNT(m.id) AS message_count,
                MAX(m.collected_at) AS latest_collected_at,
                MIN(m.normalized_time) AS first_message_time,
                MAX(m.normalized_time) AS last_message_time
            FROM chats c
            LEFT JOIN messages m ON m.chat_id = c.id
            LEFT JOIN sync_state ss ON ss.chat_id = c.id
            LEFT JOIN chat_sync_config cfg ON cfg.chat_id = c.id
            GROUP BY c.id
            ORDER BY latest_collected_at DESC, c.updated_at DESC, c.id DESC
            """
        ).fetchall()
        return {"items": [_row_to_dict(row) for row in rows], "db_path": os.fspath(db_path)}
    finally:
        conn.close()


@router.get("/messages")
def list_wechat_archive_messages(
    chat_id: Annotated[int | None, Query(ge=1)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    direction: Annotated[str | None, Query(max_length=20)] = None,
    message_type: Annotated[str | None, Query(max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    db_path = _settings_archive_db_path()
    if not db_path.exists():
        return {"total": 0, "items": [], "db_path": os.fspath(db_path)}

    clauses = []
    params: list[Any] = []
    if chat_id:
        clauses.append("m.chat_id = ?")
        params.append(chat_id)
    if q:
        clauses.append("(m.content LIKE ? OR m.sender LIKE ? OR m.sender_remark LIKE ?)")
        needle = "%{}%".format(q.strip())
        params.extend([needle, needle, needle])
    if direction:
        clauses.append("m.direction = ?")
        params.append(direction)
    if message_type:
        clauses.append("m.message_type = ?")
        params.append(message_type)

    where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
    conn = _connect_archive(readonly=True)
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM messages m{}".format(where_sql),
            params,
        ).fetchone()[0]
        rows = conn.execute(
            """
            SELECT
                m.id,
                m.chat_id,
                c.name AS chat_name,
                m.direction,
                m.sender,
                m.sender_remark,
                m.message_type,
                m.content,
                m.media_path,
                m.normalized_time,
                m.raw_time_label,
                m.raw_id,
                m.raw_json,
                m.fingerprint,
                m.collected_at
            FROM messages m
            JOIN chats c ON c.id = m.chat_id
            {where_sql}
            ORDER BY
                COALESCE(m.normalized_time, '') DESC,
                m.id DESC
            LIMIT ? OFFSET ?
            """.format(where_sql=where_sql),
            [*params, limit, offset],
        ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["raw"] = _parse_json(item.pop("raw_json", None))
            items.append(item)
        return {"total": total, "items": items, "db_path": os.fspath(db_path)}
    finally:
        conn.close()


@router.get("/message-types")
def list_wechat_archive_message_types(chat_id: Annotated[int | None, Query(ge=1)] = None):
    db_path = _settings_archive_db_path()
    if not db_path.exists():
        return {"items": []}

    params: list[Any] = []
    where_sql = ""
    if chat_id:
        where_sql = " WHERE chat_id = ?"
        params.append(chat_id)

    conn = _connect_archive(readonly=True)
    try:
        rows = conn.execute(
            "SELECT message_type, COUNT(*) AS count FROM messages{} GROUP BY message_type ORDER BY count DESC".format(
                where_sql
            ),
            params,
        ).fetchall()
        return {"items": [_row_to_dict(row) for row in rows]}
    finally:
        conn.close()


@router.get("/sync-plan")
def get_wechat_archive_sync_plan(
    max_chats: Annotated[int, Query(ge=1, le=50)] = 12,
    chat_name: Annotated[str | None, Query(max_length=120)] = None,
    kind: Annotated[Literal["incremental", "history"], Query()] = "incremental",
):
    db_path = _settings_archive_db_path()
    if not db_path.exists():
        return {"items": [], "db_path": os.fspath(db_path)}

    try:
        from pyxllib.autogui.wechat_archive import WeChatArchive

        archive = WeChatArchive(db_path)
        if kind == "history":
            items = archive.plan_history_chats(
                manual_chat_names=[chat_name] if chat_name else None,
                limit=max_chats,
            )
        else:
            items = archive.plan_sync_chats(
                manual_chat_names=[chat_name] if chat_name else None,
                limit=max_chats,
            )
        return {"items": items, "db_path": os.fspath(db_path)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail="微信归档同步计划生成失败：{}".format(exc)) from exc


@router.get("/sync-status")
def get_wechat_archive_sync_status():
    queue = _wechat_sync_queue_projection()
    latest_queue_run = _latest_wechat_sync_queue_run(queue)
    return {
        "active": _queue_has_wechat_sync_task(),
        "queue": queue,
        "latest_queue_run": latest_queue_run,
        "latest_result": (latest_queue_run or {}).get("result") or _WECHAT_ARCHIVE_LAST_SYNC_RESULT,
        "status": _archive_status_payload(),
    }


@router.post("/sync/start")
def start_wechat_archive_sync(payload: WeChatArchiveSyncStartRequest):
    if payload.mode in {"history", "history_clearance", "full"}:
        raise HTTPException(status_code=410, detail="旧版微信 GUI 采集同步已停用，请使用纯数据库同步。")
    chat_names = _chat_names_from_payload(payload)
    if payload.mode == "latest" and payload.chat_name and not chat_names:
        raise HTTPException(status_code=400, detail="会话名不能为空")

    task_payload = payload.model_dump()
    task_payload["chat_names"] = chat_names
    task_id = _enqueue_wechat_db_live_sync({
        "mode": "db_storage_live",
        "requested_mode": payload.mode,
        "chat_names": chat_names,
        "save_media": payload.save_media,
    })
    return {
        "queued": True,
        "queue_task_id": task_id,
        "task_name": WECHAT_ARCHIVE_SYNC_TASK_NAME,
        "sync_status": get_wechat_archive_sync_status(),
    }


@router.post("/import")
def import_wechat_archive(payload: WeChatArchiveImportRequest):
    raise HTTPException(status_code=410, detail="旧版微信 GUI 导入已停用，请使用纯数据库同步。")
