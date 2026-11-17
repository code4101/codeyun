"""Compatibility exports; the host connection registry lives in core.runtime."""
from backend.core.runtime.websocket_connections import ConnectionManager, manager

__all__ = ["ConnectionManager", "manager"]
