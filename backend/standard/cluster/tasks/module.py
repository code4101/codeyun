from __future__ import annotations

from fastapi import FastAPI

from backend.api.routes.runtime.task_manager import router as task_router


def register(app: FastAPI) -> None:
    app.include_router(task_router, prefix="/api/task", tags=["task"])
