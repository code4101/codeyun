"""Publish sheet mutation notifications through the shared WebSocket connection manager."""
from __future__ import annotations

import anyio
import time
from backend.core.notes.sheet_access import _require_sheet_numeric_id
from backend.core.runtime.websocket_connections import manager as ws_manager
from backend.models import SheetDocument


def _sheet_resource_update_room(sheet_id: int) -> str:
    return f"resource:sheet:{sheet_id}"


def _broadcast_sheet_resource_update(
    document: SheetDocument,
    *,
    mutation_id: str | None = None,
    client_instance_id: str | None = None,
    source_kind: str = "system",
) -> None:
    message = {
        "type": "resource-updated",
        "resource_type": "sheet",
        "resource_id": str(_require_sheet_numeric_id(document)),
        "version": int(document.version or 1),
        "updated_at": float(document.updated_at or time.time()),
        "updated_by_user_id": document.updated_by_user_id,
        "mutation_id": mutation_id,
        "client_instance_id": client_instance_id,
        "source_kind": source_kind,
    }
    try:
        anyio.from_thread.run(ws_manager.broadcast, _sheet_resource_update_room(_require_sheet_numeric_id(document)), message)
    except RuntimeError:
        # No active AnyIO worker context, which can happen in unit tests or direct script calls.
        pass
