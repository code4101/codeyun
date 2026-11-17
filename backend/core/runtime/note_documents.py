"""Host-owned document connections; HTTP replacements never recreate this router.

The existing websocket manager remains the single connection registry. Preserve
its current protocol and access behavior; no worker or scheduler starts here.
"""
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from backend.core.runtime.websocket_connections import manager as ws_manager

router = APIRouter()

def note_resource_room(note_ref: str) -> str:
    return f"resource:note:{note_ref}"


@router.websocket("/ws/resources/note/{note_ref}")
async def websocket_note_resource_updates(websocket: WebSocket, note_ref: str):
    room = note_resource_room(str(note_ref or "").strip())
    await ws_manager.connect(websocket, room)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket, room)
    except Exception:
        ws_manager.disconnect(websocket, room)

