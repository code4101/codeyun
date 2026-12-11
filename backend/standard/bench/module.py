from __future__ import annotations

from fastapi import FastAPI

from .router import router


def register(app: FastAPI) -> None:
    app.include_router(router, prefix="/api/bench", tags=["bench"])
