"""Owner-only local control API for Phantom Blade Zero health regeneration."""

from __future__ import annotations

from typing import NoReturn

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.core.access.auth import get_current_user_from_token
from backend.models import User

from .memory import GameNotRunningError, MemoryAccessError
from .service import service

router = APIRouter()


def require_owner(user: User = Depends(get_current_user_from_token)) -> User:
    if not user.is_superuser:
        raise HTTPException(403, "影之刃零本地控制仅对管理员开放")
    return user


class TargetPayload(BaseModel):
    address: str | int


class RegenPayload(BaseModel):
    enabled: bool
    address: str | int | None = None
    percent: float | None = None
    interval_ms: int | None = None


def _raise_http(error: Exception) -> NoReturn:
    if isinstance(error, ValueError):
        raise HTTPException(400, str(error)) from None
    if isinstance(error, GameNotRunningError):
        raise HTTPException(409, str(error)) from None
    if isinstance(error, MemoryAccessError):
        raise HTTPException(503, str(error)) from None
    raise HTTPException(500, f"影之刃零本地控制失败：{error}") from None


@router.get("/status")
def get_status(_: User = Depends(require_owner)):
    return service.status()


@router.post("/launch")
def launch(_: User = Depends(require_owner)):
    try:
        return service.launch()
    except (GameNotRunningError, MemoryAccessError, ValueError) as error:
        _raise_http(error)


@router.post("/scan")
def scan(_: User = Depends(require_owner)):
    try:
        return service.scan()
    except (GameNotRunningError, MemoryAccessError, ValueError) as error:
        _raise_http(error)


@router.post("/target")
def select_target(payload: TargetPayload, _: User = Depends(require_owner)):
    try:
        return service.select_target(payload.address)
    except (GameNotRunningError, MemoryAccessError, ValueError) as error:
        _raise_http(error)


@router.post("/regen")
def set_regen(payload: RegenPayload, _: User = Depends(require_owner)):
    try:
        return service.set_regen(
            bool(payload.enabled),
            address=payload.address,
            percent=payload.percent,
            interval_ms=payload.interval_ms,
        )
    except (GameNotRunningError, MemoryAccessError, ValueError) as error:
        _raise_http(error)
