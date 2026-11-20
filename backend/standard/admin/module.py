from __future__ import annotations

from fastapi import FastAPI

from backend.api.routes.admin.admin import device_control_router
from backend.api.routes.personal_data.author_resume import router as author_resume_router


def register(app: FastAPI) -> None:
    app.include_router(device_control_router, prefix="/api/admin", tags=["admin"])
    app.include_router(author_resume_router, prefix="/api/admin", tags=["admin"])
