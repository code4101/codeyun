from __future__ import annotations

from fastapi import FastAPI



def register(app: FastAPI) -> None:
    """Routes are assembled once by LOCAL_APIS."""
