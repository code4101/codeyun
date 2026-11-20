from __future__ import annotations

from fastapi import FastAPI

from backend.api.routes.resources.sealed_docs import router as sealed_docs_router


def register(app: FastAPI) -> None:
    app.include_router(sealed_docs_router, prefix="/api/sealed-docs", tags=["sealed-docs"])
