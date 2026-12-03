from __future__ import annotations

# Compatibility names share the core archive provider; no second resolver state.
from backend.core.messaging.wechat_archive_storage import (
    REMOTE_WECHAT_DEVICE_PREFIX,
    _choose_wechat_storage_for_device,
    _device_id_for_root,
    _extra_wechat_device_roots,
    _is_current_device_root,
    _is_tim_account_root,
    _open_wechat_db_storage,
    _resolve_wechat_device_root,
    _settings_tim_legacy_storage_path,
    _settings_tim_legacy_storage_path_for_device,
    _settings_wechat_db_storage_path,
    _settings_wechat_db_storage_path_for_device,
    _settings_wechat_legacy_storage_path,
    _settings_wechat_legacy_storage_path_for_device,
    _tim_official_device_roots,
    _wechat_default_current_device_root,
    _wechat_device_roots,
    _wechat_fallback_device_roots,
    _wechat_live_process_device_roots,
    _wechat_official_device_roots,
)

from backend.core.library import wechat_chat_book_service as chat_book_service
# Compatibility exports retain the same application owner.
from backend.core.library.wechat_chat_book_service import (
    WeChatChatBookStartRequest,
    _wechat_chat_book_source,
    _public_wechat_chat_book_snapshot,
    _find_wechat_chat_book_run,
    _serialize_wechat_chat_book_local_run,
    run_wechat_chat_book_local_job_payload,
)

from dataclasses import dataclass
import hashlib
import inspect
import ipaddress
import os
from pathlib import Path
import sqlite3
import time
from urllib.parse import quote, unquote, urlparse
from typing import Annotated, Any, Literal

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


from backend.core.messaging import wechat_archive_sync as archive_sync
# Compatibility names delegate to the one application/storage owner.
from backend.core.messaging.wechat_archive_sync import (
    WECHAT_ARCHIVE_SYNC_TASK_NAME,
    WeChatArchiveSyncStartRequest,
    _chat_names_from_payload,
    _enqueue_wechat_archive_sync,
    _enqueue_wechat_db_live_sync,
    _is_wechat_sync_task,
    _latest_wechat_sync_queue_run,
    _queue_has_wechat_sync_task,
    _run_wechat_archive_sync_job,
    _run_wechat_db_live_sync_job,
    _wechat_local_run_as_queue_item,
    _wechat_sync_queue_projection,
)
from backend.core.messaging.wechat_archive_storage import (
    _archive_status_payload,
    _connect_archive,
    _ensure_archive_schema_if_exists,
    _settings_archive_db_path,
)


def __getattr__(name: str):
    """Read the legacy result from its owner instead of copying rebound state."""
    if name == "_WECHAT_ARCHIVE_LAST_SYNC_RESULT":
        return archive_sync._WECHAT_ARCHIVE_LAST_SYNC_RESULT
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


FEATURE_KEY = "notes.wechat"
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 500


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
    filename: str | None = Field(default=None, max_length=200,
                                 description="接收方看到的文件名；馆藏 PDF 省略时自动使用书名")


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

    Uses the same read-only contract as ``scripts/messaging/wechat_agent.py doctor``;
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

    from backend.core.resources.filesystem_directory import list_directory_items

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
def send_wechat_file(
    payload: WeChatSendFileRequest,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    """Pinned clipboard file delivery, verified against archived file content."""
    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
    ensure_attendance_engine_importable()
    import xlproject.loadenv  # noqa: F401
    from backend.core.messaging.wechat_media_delivery import send_file

    filename = payload.filename or _pdf_export_filename_for_path(session, payload.path, current_user)
    try:
        return send_file(payload.recipient, payload.path, sender_account_id=payload.sender_account_id,
                         filename=filename)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"文件送达未确认，请核对消息后再处理，勿盲目重发：{exc}") from exc


def _pdf_export_filename_for_path(session: Session, path: str, current_user: User | None) -> str | None:
    """Use the book display metadata when sending a hosted PDF by local path."""
    from backend.core.library.pdf_reading import _require_resource_access, pdf_export_filename
    from backend.core.library.pdf_storage import find_hosted_pdf_document
    from backend.core.library.resource_access import resolve_pdf_resource_access

    document = find_hosted_pdf_document(session, path)
    if document is None:
        return None
    try:
        _require_resource_access(resolve_pdf_resource_access(session, document, current_user), "viewer")
    except HTTPException:
        return None
    return pdf_export_filename(document)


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
    return chat_book_service.get_wechat_chat_book_status(chat_username=chat_username, device_id=device_id, current_user=current_user)


@router.get("/db-chat-book/tasks/{task_id}")
def get_wechat_chat_book_task(
    task_id: str,
    current_user: User = Depends(get_current_active_user),
):
    return chat_book_service.get_wechat_chat_book_task(task_id=task_id, current_user=current_user)


@router.post("/db-chat-book/start")
def start_wechat_chat_book(
    payload: WeChatChatBookStartRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    return chat_book_service.start_wechat_chat_book(payload=payload, session=session, current_user=current_user)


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
    return archive_sync.get_wechat_archive_sync_plan(max_chats=max_chats, chat_name=chat_name, kind=kind)


@router.get("/sync-status")
def get_wechat_archive_sync_status():
    return archive_sync.get_wechat_archive_sync_status()


@router.post("/sync/start")
def start_wechat_archive_sync(payload: WeChatArchiveSyncStartRequest):
    return archive_sync.start_wechat_archive_sync(payload=payload)


@router.post("/import")
def import_wechat_archive(payload: WeChatArchiveImportRequest):
    raise HTTPException(status_code=410, detail="旧版微信 GUI 导入已停用，请使用纯数据库同步。")
