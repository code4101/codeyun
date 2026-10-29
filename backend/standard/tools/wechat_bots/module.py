from __future__ import annotations

from fastapi import FastAPI

from backend.api.wechat_bots import router as wechat_bots_router


def register(app: FastAPI) -> None:
    app.include_router(wechat_bots_router, prefix="/api/wechat-bots", tags=["wechat-bots"])
