"""公开岗位情报插件；导入无副作用，``register`` 仅挂载受 superuser 保护的路由。"""
from __future__ import annotations

from fastapi import FastAPI


def register(app: FastAPI) -> None:
    from .api import router

    app.include_router(router, prefix="/api/job-intel", tags=["job-intel"])
