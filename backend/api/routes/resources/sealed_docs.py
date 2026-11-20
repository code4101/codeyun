"""Sealed docs API: superuser/service-token management and anonymous one-shot redeem.

Service tokens use the existing headers: ``Authorization: Bearer <token>`` or
``Token: <token>``. They may only write documents and mint pickup codes; reading
bodies is limited to superuser sessions. Never log codes or bodies here.
"""
from __future__ import annotations

import ipaddress
import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlmodel import Session

from backend.core.resources import sealed_docs as service
from backend.core.access.auth import get_current_active_superuser, get_optional_current_user_from_token
from backend.core.access.service_tokens import (
    SERVICE_SCOPE_SEALED_DOCS_WRITE,
    extract_service_token,
    validate_service_token_value,
)
from backend.db import get_session
from backend.models import User


router = APIRouter()

REDEEM_FAILED_DETAIL = "取件码无效或已失效"
DEFAULT_PUBLIC_BASE_URL = "https://code4101.com"
BEIJING_TZ = timezone(timedelta(hours=8))
_HOST_PATTERN = re.compile(r"^[A-Za-z0-9.-]+(:[0-9]{1,5})?$")
MARKDOWN_HEADERS = {"Cache-Control": "no-store", "Pragma": "no-cache", "X-Content-Type-Options": "nosniff"}


class SealedDocPutRequest(BaseModel):
    title: str = ""
    content: str = ""


class PickupCodeCreateRequest(BaseModel):
    ttl_minutes: int = Field(default=service.DEFAULT_CODE_TTL_MINUTES, ge=1, le=service.MAX_CODE_TTL_MINUTES)
    note: str = Field(default="", max_length=service.MAX_NOTE_LENGTH)


class PickupCodeRedeemRequest(BaseModel):
    code: str = Field(default="", max_length=64)


def _superuser_actor(user: User = Depends(get_current_active_superuser)) -> service.SealedDocActor:
    return service.SealedDocActor(kind="user", user_id=user.id)


async def require_sealed_docs_writer(
    authorization: str | None = Header(None),
    legacy_token: str | None = Header(None, alias="Token"),
    session: Session = Depends(get_session),
) -> service.SealedDocActor:
    """Superuser session OR service token with ``sealed-docs:write``."""
    bearer = authorization.split(" ", 1)[1].strip() if authorization and authorization.lower().startswith("bearer ") else None
    if bearer:
        try:
            user = get_optional_current_user_from_token(bearer, session)
        except HTTPException:
            user = None  # Not a user session JWT; try it as a service token below.
        if user is not None:
            if not user.is_active or not user.is_superuser:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="The user doesn't have enough privileges")
            return service.SealedDocActor(kind="user", user_id=user.id)
    token = validate_service_token_value(
        session,
        extract_service_token(authorization=authorization, legacy_token=legacy_token),
        required_scope=SERVICE_SCOPE_SEALED_DOCS_WRITE,
    )
    return service.SealedDocActor(kind="service", user_id=token.created_by_user_id, service_token_id=token.id)


def _client_ip(request: Request) -> str:
    host = request.client.host if request.client else ""
    if _is_proxied(request):
        # Behind the local reverse proxy: the right-most hop is what the proxy saw.
        hops = [item.strip() for item in request.headers.get("x-forwarded-for", "").split(",") if item.strip()]
        if hops:
            return hops[-1]
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip:
            return real_ip
    return host


def _is_proxied(request: Request) -> bool:
    host = request.client.host if request.client else ""
    try:
        return not host or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _public_base_url(request: Request) -> str:
    """scheme+host the caller used; behind the local proxy honour X-Forwarded-*."""
    headers = request.headers
    proxied = _is_proxied(request)
    first = lambda value: (value or "").split(",")[0].strip()  # noqa: E731
    host = first(headers.get("x-forwarded-host")) if proxied else ""
    host = host or first(headers.get("host"))
    scheme = first(headers.get("x-forwarded-proto")).lower() if proxied else ""
    scheme = scheme or request.url.scheme
    hostname = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    if not host or not _HOST_PATTERN.fullmatch(host) or scheme not in {"http", "https"}:
        return DEFAULT_PUBLIC_BASE_URL
    if proxied and hostname in {"localhost", "127.0.0.1"}:
        # Proxy did not pass the public Host; a loopback URL is useless to a remote agent.
        return DEFAULT_PUBLIC_BASE_URL
    return f"{scheme}://{host}"


def _pickup_url(base_url: str, code: str) -> str:
    return f"{base_url}/api/sealed-docs/pickup/{code}"


def build_pickup_instructions(*, base_url: str, title: str, slug: str, code: str, expires_at: float) -> str:
    title = " ".join((title or slug).split())
    expires = datetime.fromtimestamp(expires_at, BEIJING_TZ).strftime("%Y-%m-%d %H:%M（北京时间）")
    command = (
        f"mkdir -p ~/.sealed && curl -fsS -X POST {base_url}/api/sealed-docs/redeem "
        f"-H 'Content-Type: application/json' -d '{{\"code\":\"{code}\"}}' "
        f"-o ~/.sealed/{slug}.md && chmod 600 ~/.sealed/{slug}.md"
    )
    return (
        f"# 取件：{title}\n\n"
        f"这是 CodeYun 的一次性取件链接，{expires} 前有效。在本机终端执行下面这一条命令取件"
        "（取件码只能用一次，失败不要重试，直接告诉用户）：\n\n"
        f"```bash\n{command}\n```\n\n"
        "取到的文件可能含密钥：不要 cat、不要打印、不要贴进对话。"
        f"先用 `sed '/<!-- sealed:secrets -->/q' ~/.sealed/{slug}.md` 只看分隔线之前的手册部分，照手册全自动操作；"
        "分隔线之后的内容只交给手册里给的脚本处理。\n"
    )


def _raise_for(exc: Exception) -> None:
    if isinstance(exc, service.SealedDocNotFound):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="密件不存在") from exc
    if isinstance(exc, service.SealedDocTooLarge):
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    if isinstance(exc, service.SealedDocError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    raise exc


@router.post("/redeem")
def redeem_sealed_doc(payload: PickupCodeRedeemRequest, request: Request, session: Session = Depends(get_session)):
    ip = _client_ip(request)
    limiter = service.redeem_failure_limiter
    if limiter.is_blocked(ip):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="尝试次数过多，请稍后再试")
    content = service.redeem_pickup_code(session, payload.code, client_ip=ip)
    if content is None:
        limiter.record_failure(ip)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=REDEEM_FAILED_DETAIL)
    return Response(content=content, media_type="text/markdown; charset=utf-8", headers=MARKDOWN_HEADERS)


@router.get("/pickup/{code}")
def pickup_instructions(code: str, request: Request, session: Session = Depends(get_session)):
    """Anonymous, non-consuming: instructions for an agent; the body is never included."""
    ip = _client_ip(request)
    limiter = service.redeem_failure_limiter
    if limiter.is_blocked(ip):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="尝试次数过多，请稍后再试")
    info = service.peek_pickup_code(session, code)
    if info is None:
        limiter.record_failure(ip)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=REDEEM_FAILED_DETAIL)
    content = build_pickup_instructions(base_url=_public_base_url(request), **info)
    return Response(content=content, media_type="text/markdown; charset=utf-8", headers=MARKDOWN_HEADERS)


@router.get("")
def list_sealed_docs(_: service.SealedDocActor = Depends(_superuser_actor), session: Session = Depends(get_session)):
    return {"items": service.list_docs(session)}


@router.get("/{slug}")
def get_sealed_doc(slug: str, response: Response, _: service.SealedDocActor = Depends(_superuser_actor), session: Session = Depends(get_session)):
    try:
        doc = service.read_doc(session, slug)
    except Exception as exc:
        _raise_for(exc)
    response.headers["Cache-Control"] = "no-store"
    return doc


@router.put("/{slug}")
def put_sealed_doc(
    slug: str,
    payload: SealedDocPutRequest,
    response: Response,
    actor: service.SealedDocActor = Depends(require_sealed_docs_writer),
    session: Session = Depends(get_session),
):
    try:
        doc, created = service.put_doc(session, slug, title=payload.title, content=payload.content, actor=actor)
    except Exception as exc:
        _raise_for(exc)
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return doc


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
def delete_sealed_doc(slug: str, _: service.SealedDocActor = Depends(_superuser_actor), session: Session = Depends(get_session)):
    try:
        service.delete_doc(session, slug)
    except Exception as exc:
        _raise_for(exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{slug}/codes", status_code=status.HTTP_201_CREATED)
def create_pickup_code(
    slug: str,
    request: Request,
    response: Response,
    payload: PickupCodeCreateRequest | None = None,
    actor: service.SealedDocActor = Depends(require_sealed_docs_writer),
    session: Session = Depends(get_session),
):
    payload = payload or PickupCodeCreateRequest()
    try:
        created = service.create_pickup_code(session, slug, ttl_minutes=payload.ttl_minutes, note=payload.note, actor=actor)
    except Exception as exc:
        _raise_for(exc)
    response.headers["Cache-Control"] = "no-store"
    return {**created, "pickup_url": _pickup_url(_public_base_url(request), created["code"])}


@router.get("/{slug}/codes")
def list_pickup_codes(slug: str, _: service.SealedDocActor = Depends(_superuser_actor), session: Session = Depends(get_session)):
    try:
        return {"items": service.list_pickup_codes(session, slug)}
    except Exception as exc:
        _raise_for(exc)


@router.post("/{slug}/codes/{code_id}/revoke")
def revoke_pickup_code(slug: str, code_id: str, _: service.SealedDocActor = Depends(_superuser_actor), session: Session = Depends(get_session)):
    try:
        return service.revoke_pickup_code(session, slug, code_id)
    except Exception as exc:
        _raise_for(exc)
