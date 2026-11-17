from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, WebSocket, WebSocketDisconnect
from sqlmodel import Session

from backend.core.runtime.websocket_connections import manager as ws_manager
from backend.core.access.auth import (
    get_current_active_user,
    get_optional_current_user_from_token,
    get_user_from_token_value,
)
from backend.core.access.feature_access import (
    build_feature_access_subject_context,
    get_feature_access_revision,
)
from backend.core.access.feature_access_events import FEATURE_ACCESS_REVISION_ROOM
from backend.db import get_session
from backend.models import User


router = APIRouter(tags=["access"])


@router.get("/context")
def get_access_context(
    response: Response,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    payload = build_feature_access_subject_context(
        session,
        current_user=current_user,
    )
    payload['navigation_revision'] = get_feature_access_revision(session)
    response.headers['Cache-Control'] = 'private, no-store'
    return payload


@router.get("/context/revision")
def get_access_context_revision(
    response: Response,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    response.headers['Cache-Control'] = 'private, no-store'
    return {
        'revision': get_feature_access_revision(session),
        'user_id': current_user.id,
    }


@router.websocket("/context/events")
async def access_context_events(
    websocket: WebSocket,
    session: Session = Depends(get_session),
):
    token = (websocket.headers.get('sec-websocket-protocol') or '').split(',')[0].strip()
    try:
        current_user = get_user_from_token_value(token, session) if token else None
    except HTTPException:
        current_user = None
    if current_user is None:
        await websocket.close(code=4401, reason='Invalid credentials')
        return
    if not current_user.is_active:
        await websocket.close(code=4403, reason='Inactive user')
        return

    await ws_manager.connect(websocket, FEATURE_ACCESS_REVISION_ROOM)
    try:
        await websocket.send_json({
            'type': 'access-context-revision',
            'revision': get_feature_access_revision(session),
        })
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        ws_manager.disconnect(websocket, FEATURE_ACCESS_REVISION_ROOM)
