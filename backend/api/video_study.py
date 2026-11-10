"""Authenticated study metadata and bounded, video-scoped streaming tickets."""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from jose import JWTError, jwt

from backend.core.access.auth import (
    ALGORITHM, SECRET_KEY, create_access_token, get_current_user_from_token,
)
from backend.core.video_study import load_study, study_media_path

router = APIRouter()


@router.get("/{video_id}/online")
def online(video_id: str, refresh: bool = False, user=Depends(get_current_user_from_token)):
    from backend.core.bilibili_stream import resolve_bilibili_stream
    try:
        return resolve_bilibili_stream(video_id, refresh=refresh)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except Exception:
        # Browser exceptions can contain signed URLs; never echo them to clients.
        raise HTTPException(503, "连接 B 站失败，请重新连接或切换本地视频")


@router.get("/{video_id}")
def get_study(video_id: str, user=Depends(get_current_user_from_token)):
    try:
        study = load_study(video_id)
        study_media_path(video_id)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "视频尚未导入")
    ticket = create_access_token({"scope": "video-study", "video_id": video_id}, timedelta(hours=6))
    study["media_url"] = f"/api/video-study/{video_id}/media?ticket={ticket}"
    return study


@router.get("/{video_id}/media")
def media(video_id: str, ticket: str = Query(...)):
    try:
        claims = jwt.decode(ticket, SECRET_KEY, algorithms=[ALGORITHM])
        if claims.get("scope") != "video-study" or claims.get("video_id") != video_id:
            raise ValueError("Invalid ticket")
    except (JWTError, ValueError):
        raise HTTPException(401, "播放授权已过期，请刷新页面")
    try:
        path = study_media_path(video_id)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "视频不存在")
    # Starlette FileResponse handles byte ranges, essential for seeking before full download.
    return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "private, no-store"})


@router.get("/{video_id}/subtitles.vtt")
def subtitles(video_id: str, user=Depends(get_current_user_from_token)):
    try:
        study = load_study(video_id)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "字幕不存在")
    def stamp(seconds):
        ms = round(seconds * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"
    cues = [f"{stamp(s['start'])} --> {stamp(s['end'])}\n{s['text']}\n" for s in study["segments"]]
    return Response("WEBVTT\n\n" + "\n".join(cues), media_type="text/vtt",
                    headers={"Content-Disposition": f'attachment; filename="{video_id}.vtt"'})
