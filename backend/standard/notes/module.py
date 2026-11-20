from __future__ import annotations

from fastapi import FastAPI

from backend.core.runtime.note_documents import router as note_docs_connections
from backend.api.routes.notes.note_sheets import router as note_sheets_router
from backend.api.routes.stock.eastmoney import router as eastmoney_router
from backend.api.routes.finance.freebill import router as freebill_router
from backend.api.routes.development.github_projects import router as github_projects_router
from backend.api.routes.messaging.mobile_sms import router as mobile_sms_router
from backend.api.routes.messaging.wechat_archive import router as wechat_archive_router


def register(app: FastAPI) -> None:
    app.include_router(note_docs_connections, prefix="/api/note-docs", tags=["note-docs"])
    app.include_router(note_sheets_router, prefix="/api/note-sheets", tags=["note-sheets"])
    app.include_router(eastmoney_router, prefix="/api/eastmoney", tags=["eastmoney"])
    app.include_router(freebill_router, prefix="/api/freebill", tags=["freebill"])
    app.include_router(github_projects_router, prefix="/api/github-projects", tags=["github-projects"])
    app.include_router(mobile_sms_router, prefix="/api/mobile-sms", tags=["mobile-sms"])
    app.include_router(wechat_archive_router, prefix="/api/wechat-archive", tags=["wechat-archive"])
