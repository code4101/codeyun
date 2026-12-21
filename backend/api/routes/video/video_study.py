"""Authenticated study metadata and bounded, video-scoped streaming tickets."""
from datetime import timedelta
from hashlib import sha256
import time
from typing import Literal

import requests
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from jose import JWTError, jwt
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from backend.core.access.auth import (
    ALGORITHM, SECRET_KEY, create_access_token, get_current_user_from_token,
)
from backend.core.services.gateway_files import gateway_file_response
from backend.core.services.gateway_snapshots import accepts_local_gateway_snapshot, uses_safe_json_numbers
from backend.core.video import study as study_assets
from backend.core.video.study import is_local_study, list_studies, load_study, study_media_path
from backend.core.video.bilibili_catalog import BATCH_JOB, BilibiliImportScope

router = APIRouter()
VTT_SNAPSHOT_MEDIA_TYPE = "application/vnd.codeyun.video-vtt-snapshot+json"
VTT_SNAPSHOT_MAX_BYTES = 4 * 1024 * 1024
# Keep the multiplication and rounding within the exact millisecond integer range.
VTT_SAFE_SECONDS = (2**53 - 1) // 1000
VIDEO_FILE_MEDIA_TYPE = "application/vnd.codeyun.video-study-file+json"
VIDEO_GROUP_MEDIA_TYPE = "application/vnd.codeyun.video-group-snapshot+json"
VIDEO_GROUP_MAX_BYTES = 4 * 1024 * 1024
PERSONAL_SUBTITLE_MEDIA_TYPE = "application/vnd.codeyun.personal-subtitle-snapshot+json"
PERSONAL_SUBTITLE_MAX_BYTES = 8 * 1024 * 1024


@router.get("")
def resources(user=Depends(get_current_user_from_token)):
    return {"items": [{key: value for key, value in item.items() if key != 'parent'} for item in list_studies()]}


class UploaderSubscription(BaseModel):
    enabled: bool = True


@router.get('/subscriptions')
def list_subscriptions(user=Depends(get_current_user_from_token)):
    from backend.core.video.subscriptions import subscriptions
    return {'items': subscriptions()}


@router.put('/subscriptions/{mid}')
def follow_uploader(mid: int, body: UploaderSubscription, user=Depends(get_current_user_from_token)):
    from backend.core.video.subscriptions import subscriptions, enqueue_subscription_check
    try:
        items = subscriptions(mid=mid, enabled=body.enabled)
        run_id = enqueue_subscription_check() if body.enabled else ''
        return {'items': items, 'run_id': run_id}
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.delete('/subscriptions/{mid}')
def unfollow_uploader(mid: int, user=Depends(get_current_user_from_token)):
    from backend.core.video.subscriptions import subscriptions
    return {'items': subscriptions(mid=mid, remove=True)}


@router.get('/groups/chan/transcription-progress')
def chan_progress(user=Depends(get_current_user_from_token)):
    from backend.core.video.chan_transcription import chan_transcription_progress
    result = chan_transcription_progress()
    result.pop('queue', None)
    result.pop('items', None)
    return result


@router.get('/groups/{group}/ocr-progress')
def ocr_progress(group: str, user=Depends(get_current_user_from_token)):
    from backend.core.video.ocr_jobs import ocr_progress as read_ocr_progress
    try:
        return read_ocr_progress(group, include_stages=True)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class SubtitleEdits(BaseModel):
    revision: int = Field(ge=0)
    texts: list[str] = Field(max_length=20000)


class SubtitleCommand(BaseModel):
    action: Literal['set_block_text', 'set_cue_text', 'split_block', 'join_blocks',
                    'move_block', 'set_block_kind', 'reset_blocks',
                    'insert_markdown', 'set_markdown', 'delete_markdown']
    block_id: str = Field('', max_length=80)
    cue_id: str = Field('', max_length=80)
    target_block_id: str = Field('', max_length=80)
    before_block_id: str | None = Field(None, max_length=80)
    kind: Literal['paragraph', 'heading'] = 'paragraph'
    text: str | None = Field(None, max_length=50000)


class SubtitleCommandEdit(BaseModel):
    revision: int = Field(ge=0)
    command: SubtitleCommand


class KeyframeEdit(BaseModel):
    action: Literal['create', 'update', 'delete']
    frame_id: str = ''
    time: float = Field(0, ge=0, allow_inf_nan=False)
    image: str = Field('', max_length=3_000_000)
    note: str = Field('', max_length=2000)


def frame_catalog(video_id, owner_id, **kwargs):
    from backend.core.video.keyframes import keyframe_library
    try:
        items = keyframe_library(video_id, owner_id, **kwargs)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(422, str(exc))
    token = create_access_token({'scope': 'video-keyframes', 'video_id': video_id, 'owner_id': owner_id}, timedelta(minutes=30))
    return {'items': [dict(x, image_url=f'/api/video-study/{video_id}/keyframes/{x["id"]}/image?ticket={token}') for x in items]}


@router.get('/{video_id}/keyframes')
def get_keyframes(video_id: str, user=Depends(get_current_user_from_token)):
    return frame_catalog(video_id, user.id)


@router.post('/{video_id}/keyframes')
def edit_keyframes(video_id: str, body: KeyframeEdit, user=Depends(get_current_user_from_token)):
    return frame_catalog(video_id, user.id, **body.model_dump())


@router.get('/{video_id}/keyframes/{frame_id}/image')
def keyframe_file(video_id: str, frame_id: str, ticket: str, *, request: Request = None):
    from backend.core.video.keyframes import keyframe_image
    try:
        claims = jwt.decode(ticket, SECRET_KEY, algorithms=[ALGORITHM])
        if claims.get('scope') != 'video-keyframes' or claims.get('video_id') != video_id:
            raise ValueError('无效的画面凭证')
        path = keyframe_image(video_id, int(claims['owner_id']), frame_id)
        if not path.is_file():
            raise HTTPException(404, '关键画面不存在')
        return gateway_file_response(request, path, study_assets.study_directory(video_id).parent,
                                     VIDEO_FILE_MEDIA_TYPE, content_type='image/jpeg', cache_control='private, max-age=1200')
    except (JWTError, ValueError, KeyError):
        raise HTTPException(403, '画面凭证无效或已过期')


class LibraryEdit(BaseModel):
    action: Literal['create', 'rename', 'delete', 'move', 'set-series']
    item_id: str = ''
    name: str = Field('', max_length=120)
    parent: str | None = None


@router.get('/groups/{group}')
def group_resources(group: str, user=Depends(get_current_user_from_token), *, request: Request = None):
    from backend.core.video import library
    try:
        reader = getattr(library, 'read_library_group_inputs', None)
        if reader is None or request is None or not accepts_local_gateway_snapshot(request, VIDEO_GROUP_MEDIA_TYPE):
            return library.library_group(group)
        source, videos, state = reader(group)
        series = state.get('manual_series', {})
        if all(isinstance(name, str) for name in series.values()):
            # Entry arrays preserve catalog insertion order even for numeric collection IDs.
            payload = {
                'group': group, 'title': library.GROUPS[group],
                'source': {key: value for key, value in source.items() if key != 'items'},
                'videos': list(videos.values()),
                'folders': [[key, value] for key, value in state.get('folders', {}).items()],
                'parents': [[key, value] for key, value in state.get('parents', {}).items()],
                'collections': [[key, value] for key, value in state.get('collections', {}).items()],
                'manual_series': [[key, value] for key, value in series.items()],
            }
            if uses_safe_json_numbers(payload):
                snapshot = JSONResponse(payload, media_type=VIDEO_GROUP_MEDIA_TYPE)
                if len(snapshot.body) <= VIDEO_GROUP_MAX_BYTES:
                    return snapshot
        return library.render_library_group(group, source, videos, state)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/groups/{group}')
def edit_group(group: str, body: LibraryEdit, user=Depends(get_current_user_from_token)):
    from backend.core.video.library import library_group
    try:
        return library_group(group, **body.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/{video_id}/collection/refresh')
def refresh_collection(video_id: str, user=Depends(get_current_user_from_token)):
    from backend.core.video.bilibili_import import refresh_bilibili_collection
    try:
        return {'collection': refresh_bilibili_collection(video_id)}
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class VideoImport(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    parent: str | None = None


@router.post('/imports')
def import_video(body: VideoImport, user=Depends(get_current_user_from_token)):
    from backend.core.jobs.local_runtime import submit_local_job_once, serialize_local_job_run
    from backend.core.media_download import parse_bvid
    from backend.core.video.library import library_group
    try:
        video_id = parse_bvid(body.url)
        group = library_group('bilibili')
        if body.parent and body.parent not in {f['id'] for f in group['folders']}:
            raise ValueError('目标目录不存在')
        run, _ = submit_local_job_once(job_type='video_study_import',
                                       payload={'video_id': video_id, 'parent': body.parent},
                                       user_id=user.id, dedup_key='video-study:' + video_id)
        return serialize_local_job_run(run)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get('/imports/{run_id}')
def import_status(run_id: str, user=Depends(get_current_user_from_token)):
    from backend.core.jobs.local_runtime import get_local_job_run, serialize_local_job_run
    run = get_local_job_run(run_id)
    if not run or run.user_id != user.id or run.job_type not in {'video_study_import', BATCH_JOB}:
        raise HTTPException(404, '导入任务不存在')
    return serialize_local_job_run(run)


@router.post('/batch-imports')
def batch_import_videos(body: BilibiliImportScope, user=Depends(get_current_user_from_token)):
    from backend.core.jobs.local_runtime import submit_local_job_once, serialize_local_job_run
    from backend.core.video.library import library_group

    if body.parent is not None and body.parent not in {f['id'] for f in library_group('bilibili')['folders']}:
        raise HTTPException(422, '目标目录不存在')
    digest = sha256(body.model_dump_json(exclude={'collection_seed'}).encode()).hexdigest()
    key = f'video-study-batch:{user.id}:{digest}'
    run, _ = submit_local_job_once(job_type=BATCH_JOB, payload=body.model_dump(), user_id=user.id,
                                   resource_key=key, dedup_key=key)
    return serialize_local_job_run(run)


@router.post('/{video_id}/cache')
def download_video_cache(video_id: str, user=Depends(get_current_user_from_token)):
    from backend.core.jobs.local_runtime import submit_local_job_once
    from backend.core.video.cache import require_cacheable_video, video_cache_root
    try:
        if video_id.startswith('titan-'):
            from backend.core.video.local_series import PREPARE_JOB, prepared_video_path
            try:
                source = study_media_path(video_id)
            except FileNotFoundError as exc:
                raise HTTPException(404, '本地视频不存在或已改变') from exc
            if source.suffix.lower() != '.mkv' or prepared_video_path(video_id, source).is_file():
                return {'available': True}
            run, _ = submit_local_job_once(job_type=PREPARE_JOB, user_id=user.id,
                                           payload={'video_id': video_id, 'owner_id': user.id},
                                           dedup_key=f'{PREPARE_JOB}:{user.id}:{video_id}')
            return {'run_id': run.id}
        require_cacheable_video(video_id)
        try:
            study_media_path(video_id)
            return {'available': True}
        except FileNotFoundError:
            pass
        video_cache_root()
        run, _ = submit_local_job_once(job_type='video_study_cache', user_id=user.id,
                                       payload={'video_id': video_id, 'owner_id': user.id},
                                       dedup_key=f'video-study-cache:{user.id}:{video_id}')
        return {'run_id': run.id}
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get('/cache-runs/{run_id}')
def video_cache_status(run_id: str, user=Depends(get_current_user_from_token)):
    from backend.core.jobs.local_runtime import get_local_job_run
    from backend.core.video.local_series import PREPARE_JOB
    run = get_local_job_run(run_id)
    if not run or run.user_id != user.id or run.job_type not in {'video_study_cache', PREPARE_JOB}:
        raise HTTPException(404, '下载任务不存在')
    return {'status': run.status}


@router.get('/{video_id}/danmaku')
def danmaku(video_id: str, user=Depends(get_current_user_from_token)):
    if is_local_study(video_id):
        load_study(video_id)
        return {'items': [], 'source': 'local'}
    from backend.core.video.tools import get_video_danmaku
    try:
        return get_video_danmaku(video_id)
    except Exception:
        raise HTTPException(503, 'B 站弹幕暂时无法加载，请重试')


@router.get('/{video_id}/comments')
def comments(video_id: str, page: int = Query(1, ge=1), sort: str = Query('hot', pattern='^(hot|new)$'),
             root: int | None = Query(None, ge=1), user=Depends(get_current_user_from_token)):
    if is_local_study(video_id):
        load_study(video_id)
        return {'items': [], 'page': page, 'total': 0}
    from backend.core.video.tools import get_video_comments
    try:
        return get_video_comments(video_id, page, sort, root)
    except Exception:
        raise HTTPException(503, '评论加载失败，请稍后重试')


@router.post('/{video_id}/my-subtitles/commands')
def command_my_subtitles(video_id: str, body: SubtitleCommandEdit,
                         user=Depends(get_current_user_from_token)):
    from backend.core.video.tools import edit_personal_subtitles
    try:
        return edit_personal_subtitles(video_id, user.id, revision=body.revision,
                                       command=body.command.model_dump())
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    except FileNotFoundError:
        raise HTTPException(404, '字幕不存在')


@router.get('/{video_id}/my-subtitles')
def my_subtitles(video_id: str, user=Depends(get_current_user_from_token), *, request: Request = None):
    from backend.core.video import tools
    from backend.core.video.subtitle_document import public_payload
    try:
        reader = getattr(tools, 'read_personal_subtitle_document', None)
        if reader is None or request is None or not accepts_local_gateway_snapshot(request, PERSONAL_SUBTITLE_MEDIA_TYPE):
            return tools.personal_subtitles(video_id, user.id)
        revision, document = reader(video_id, user.id)
        cues = []
        for cue in document['cues']:
            facts, fragments, source_text = cue.get('facts') or {}, cue.get('fragments'), cue.get('sourceText')
            if not (isinstance(facts, dict) and isinstance(fragments, list) and isinstance(source_text, str)):
                break
            cues.append({'id': cue['id'], 'start': cue['start'], 'end': cue['end'], 'text': cue['text'],
                         'sourceText': source_text, 'fragments': fragments, 'facts': facts})
        else:
            snapshot = {'revision': revision, 'schema': document['schema'], 'sourceDigest': document['sourceDigest'],
                        'cues': cues, 'blocks': document['blocks']}
            if uses_safe_json_numbers(snapshot):
                response = JSONResponse(snapshot, media_type=PERSONAL_SUBTITLE_MEDIA_TYPE)
                if len(response.body) <= PERSONAL_SUBTITLE_MAX_BYTES:
                    return response
        return public_payload(document, revision)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, '字幕不存在')


@router.put('/{video_id}/my-subtitles')
def save_my_subtitles(video_id: str, body: SubtitleEdits, user=Depends(get_current_user_from_token)):
    from backend.core.video.tools import personal_subtitles
    try:
        return personal_subtitles(video_id, user.id, texts=body.texts, revision=body.revision)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    except FileNotFoundError:
        raise HTTPException(404, '字幕不存在')


@router.get("/{video_id}/online")
def online(video_id: str, refresh: bool = False, quality: int = Query(64, ge=1, le=127),
           relay: bool = False, user=Depends(get_current_user_from_token)):
    if is_local_study(video_id):
        raise HTTPException(422, '本地课程使用本地视频源')
    from backend.core.video.bilibili_stream import relay_dash_manifest, resolve_bilibili_stream
    try:
        result = resolve_bilibili_stream(video_id, refresh=refresh, quality=quality)
        if not result.get('manifest') or (not relay and result.get('direct') is not False):
            return result

        def track_path(relay_id, kind):
            token = create_access_token({'scope': 'video-study-dash', 'video_id': video_id,
                                         'relay_id': relay_id, 'track': kind},
                                        timedelta(seconds=min(3600, int(result['expires_at'] - time.time()))))
            return f'/api/video-study/{video_id}/online-track/{kind}?ticket={token}'

        return {**result, 'direct': False, 'manifest': relay_dash_manifest(result, track_path)}
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except Exception:
        # Browser exceptions can contain signed URLs; never echo them to clients.
        raise HTTPException(503, "连接 B 站失败，请重新连接或切换本地视频")


@router.get('/{video_id}/online-track/{kind}')
def online_track(video_id: str, kind: Literal['audio', 'video'], ticket: str, request: Request):
    from backend.core.video.bilibili_stream import open_dash_range

    try:
        claims = jwt.decode(ticket, SECRET_KEY, algorithms=[ALGORITHM])
        if (claims.get('scope'), claims.get('video_id'), claims.get('track')) != ('video-study-dash', video_id, kind):
            raise ValueError('Invalid track ticket')
    except (JWTError, ValueError):
        raise HTTPException(401, '视频分段授权无效或已过期') from None
    try:
        upstream, headers = open_dash_range(claims['relay_id'], kind, request.headers.get('Range', ''))
    except ValueError as exc:
        raise HTTPException(416, str(exc)) from None
    except LookupError as exc:
        raise HTTPException(410, str(exc)) from None
    except (requests.RequestException, OSError):
        raise HTTPException(502, 'B 站暂未返回该视频分段') from None

    def body():
        try:
            yield from upstream.iter_content(64 * 1024)
        finally:
            upstream.close()

    return StreamingResponse(body(), status_code=206, headers=headers, media_type=f'{kind}/mp4',
                             background=BackgroundTask(upstream.close))


@router.get("/{video_id}")
def get_study(video_id: str, playing: bool | None = None,
              position: float | None = Query(None, ge=0), user=Depends(get_current_user_from_token)):
    from backend.core.video.ocr_jobs import subtitle_processing_stage
    from backend.core.video.activity import touch_video_activity
    try:
        study = load_study(video_id)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "视频尚未导入")
    touch_video_activity(video_id, playing=playing, position=position)
    if study.get('subtitle_status') == 'catalog':
        from backend.core.video.bilibili_import import import_bilibili_study
        import_bilibili_study(video_id)
        study['subtitle_status'] = 'pending'
    study['subtitle_stage'] = subtitle_processing_stage(video_id)
    study['media_url'] = ''
    try:
        source = study_media_path(video_id)
    except FileNotFoundError:
        if is_local_study(video_id):
            raise HTTPException(404, '本地视频不存在或已改变')
    else:
        if video_id.startswith('titan-') and source.suffix.lower() == '.mkv':
            from backend.core.video.local_series import prepared_video_path
            if not prepared_video_path(video_id, source).is_file():
                return dict(study, playback_needs_preparation=True)
        ticket = create_access_token({"scope": "video-study", "video_id": video_id}, timedelta(hours=6))
        study["media_url"] = f"/api/video-study/{video_id}/media?ticket={ticket}"
    return study


@router.get('/{video_id}/subtitle-stage')
def get_subtitle_stage(video_id: str, playing: bool | None = None,
                       position: float | None = Query(None, ge=0), user=Depends(get_current_user_from_token)):
    from backend.core.video.ocr_jobs import subtitle_processing_stage
    from backend.core.video.study import study_directory
    from backend.core.video.activity import touch_video_activity

    try:
        if not (study_directory(video_id) / 'media.json').is_file():
            raise FileNotFoundError
        stage = subtitle_processing_stage(video_id)
        touch_video_activity(video_id, playing=playing, position=position)
        return {'subtitle_stage': stage}
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(404, '视频尚未导入') from exc


@router.get("/{video_id}/media")
def media(video_id: str, ticket: str = Query(...), *, request: Request = None):
    try:
        claims = jwt.decode(ticket, SECRET_KEY, algorithms=[ALGORITHM])
        if claims.get("scope") != "video-study" or claims.get("video_id") != video_id:
            raise ValueError("Invalid ticket")
    except (JWTError, ValueError):
        raise HTTPException(401, "播放授权已过期，请刷新页面")
    try:
        path = study_media_path(video_id)
        if video_id.startswith('titan-') and path.suffix.lower() == '.mkv':
            from backend.core.video.local_series import prepared_video_path
            path = prepared_video_path(video_id, path)
            if not path.is_file():
                raise FileNotFoundError
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "视频不存在")
    return gateway_file_response(request, path, study_assets.study_directory(video_id).parent,
                                 VIDEO_FILE_MEDIA_TYPE, content_type='video/mp4', cache_control='private, no-store')


@router.get("/{video_id}/subtitles.vtt")
def subtitles(video_id: str, user=Depends(get_current_user_from_token), *, request: Request = None):
    try:
        study = load_study(video_id)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "字幕不存在")
    headers = {"Content-Disposition": f'attachment; filename="{video_id}.vtt"'}
    segments = study["segments"]
    if request is not None and accepts_local_gateway_snapshot(request, VTT_SNAPSHOT_MEDIA_TYPE):
        cues = []
        for segment in segments:
            start, end, label = segment["start"], segment["end"], segment["text"]
            if not (type(start) in (int, float) and abs(start) <= VTT_SAFE_SECONDS
                    and type(end) in (int, float) and abs(end) <= VTT_SAFE_SECONDS and isinstance(label, str)):
                break
            cues.append((start, end, label))
        else:
            snapshot = JSONResponse(cues, media_type=VTT_SNAPSHOT_MEDIA_TYPE, headers=headers)
            if len(snapshot.body) <= VTT_SNAPSHOT_MAX_BYTES:
                return snapshot

    def stamp(seconds):
        ms = round(seconds * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"
    cues = [f"{stamp(s['start'])} --> {stamp(s['end'])}\n{s['text']}\n" for s in segments]
    return Response("WEBVTT\n\n" + "\n".join(cues), media_type="text/vtt", headers=headers)
