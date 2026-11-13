from __future__ import annotations

from backend.api.websocket_manager import manager

FEATURE_ACCESS_REVISION_ROOM = 'feature-access'


async def broadcast_feature_access_revision(revision: str) -> None:
    """Wake online clients after the durable access revision changes."""
    await manager.broadcast(FEATURE_ACCESS_REVISION_ROOM, {
        'type': 'access-context-changed',
        'revision': revision,
    })
