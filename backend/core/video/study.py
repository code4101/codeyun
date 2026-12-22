"""Local video study assets. The transcript's seconds always refer to source media."""
from __future__ import annotations

import json
import hashlib
import re
from pathlib import Path

from backend.core.settings import get_settings

STUDY_ID = r"(?:BV[0-9A-Za-z]{10}|(?:local|titan)-[0-9a-f]{24})"
SUBTITLE_ASSET_FILES = (
    'subtitles.json', 'reviewed-subtitles.json', 'ocr-corrected-subtitles.json',
    'timing.json', 'punctuated-subtitles.json',
)


def is_local_study(video_id: str) -> bool:
    return video_id.startswith(('local-', 'titan-'))


def study_directory(video_id: str) -> Path:
    if not re.fullmatch(STUDY_ID, video_id):
        raise ValueError("无效的视频 ID")
    return get_settings().data_dir / "video-study" / video_id


def study_subtitle_revision(video_id: str) -> str:
    """Cheap revision used by clients to notice incremental subtitle updates."""
    directory = study_directory(video_id)
    parts = []
    for name in SUBTITLE_ASSET_FILES:
        try:
            stat = (directory / name).stat()
        except FileNotFoundError:
            continue
        parts.append(f'{name}:{stat.st_mtime_ns}:{stat.st_size}')
    return hashlib.sha256('|'.join(parts).encode('utf-8')).hexdigest()[:16]


def load_study(video_id: str, *, readable: bool = True) -> dict:
    directory = study_directory(video_id)
    media = json.loads((directory / "media.json").read_text(encoding="utf-8"))
    raw_path = directory / "subtitles.json"
    raw_transcript = (json.loads(raw_path.read_text(encoding="utf-8"))
                      if raw_path.exists() else {'source': 'pending', 'segments': []})
    if str(raw_transcript.get('source') or '').startswith('local-sensevoice'):
        from backend.core.video.segmentation import LOCAL_TRANSCRIPT_SOURCE, migrate_local_subtitle_segments
        if raw_transcript.get('source') != LOCAL_TRANSCRIPT_SOURCE:
            try:
                migrate_local_subtitle_segments(video_id)
                raw_transcript = json.loads(raw_path.read_text(encoding="utf-8"))
            except Exception:
                import logging
                logging.getLogger(__name__).exception('Unable to migrate subtitle segmentation for %s', video_id)
    raw_segments = raw_transcript.get('segments', [])
    transcript = raw_transcript
    reviewed = False
    corrected = False
    reviewed_path = directory / 'reviewed-subtitles.json'
    if reviewed_path.exists() and (directory / 'subtitles.json').exists():
        candidate = json.loads(reviewed_path.read_text(encoding='utf-8'))
        if candidate.get('base_sha256') == hashlib.sha256((directory / 'subtitles.json').read_bytes()).hexdigest():
            transcript = candidate
            reviewed = True
    corrected_path = directory / 'ocr-corrected-subtitles.json'
    if not reviewed and corrected_path.exists() and (directory / 'subtitles.json').exists():
        candidate = json.loads(corrected_path.read_text(encoding='utf-8'))
        if candidate.get('base_sha256') == hashlib.sha256((directory / 'subtitles.json').read_bytes()).hexdigest():
            transcript = candidate
            corrected = True
    timing_path = directory / 'timing.json'
    if timing_path.exists() and not reviewed:
        timing = json.loads(timing_path.read_text(encoding='utf-8')).get('segments', [])
        for original, aligned in zip(transcript['segments'], timing):
            if original['text'] == aligned['text']:
                original['fragments'] = aligned['fragments']
    if readable:
        from backend.core.video.punctuation import apply_punctuation, apply_punctuation_overlay
        if corrected:
            # The punctuation cache is bound to the raw draft. Re-project its
            # punctuation onto OCR-corrected glyphs while keeping unverified
            # suffix cues readable.
            punctuated_raw = apply_punctuation(directory, raw_segments)
            transcript = {**transcript,
                          'segments': apply_punctuation_overlay(transcript['segments'], punctuated_raw)}
        else:
            transcript = {**transcript, 'segments': apply_punctuation(directory, transcript['segments'])}
    return {"id": video_id, "title": media["title"], "duration": media["duration"],
            "source_type": "local" if is_local_study(video_id) else "bilibili",
            "source_url": "" if is_local_study(video_id) else f"https://www.bilibili.com/video/{video_id}/",
            "subtitle_source": transcript["source"], "segments": transcript["segments"],
            "subtitle_revision": study_subtitle_revision(video_id),
            "subtitle_status": ('ready' if transcript['source'] != 'pending' else
                json.loads((directory / 'subtitle-status.json').read_text(encoding='utf-8')).get('status', 'pending')
                if (directory / 'subtitle-status.json').exists() else
                'unavailable' if video_id.startswith('titan-') else 'pending')}


def list_studies() -> list[dict]:
    """List imported resources without loading every video's full transcript.

    Metadata alone makes a resource visible; transcripts are optional background assets.
    The resource catalog is derived from assets, rather than a second hardcoded list.
    """
    root = get_settings().data_dir / "video-study"
    result = []
    if not root.is_dir():
        return result
    for directory in sorted(root.iterdir()):
        if not directory.is_dir() or not re.fullmatch(STUDY_ID, directory.name):
            continue
        try:
            media_path = directory / "media.json"
            media = json.loads(media_path.read_text(encoding="utf-8"))
            published_at = media.get("published_at")
            result.append({
                "id": directory.name,
                "title": media["title"],
                "duration": media["duration"],
                "owner": media.get("owner"),
                "parent": media.get("parent"),
                "published_at": int(published_at) if type(published_at) in (int, float) and published_at > 0 else None,
                "created_at": int(media_path.stat().st_mtime),
            })
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result


def study_media_path(video_id: str) -> Path:
    directory = study_directory(video_id)
    media = json.loads((directory / "media.json").read_text(encoding="utf-8"))
    try:
        return resolve_primary_study_media(video_id, directory, media)
    except FileNotFoundError:
        if not is_local_study(video_id) and media.get('cache_video_path') and media.get('cache_media_root'):
            cached = Path(media['cache_video_path']).resolve()
            root = Path(media['cache_media_root']).resolve()
            if cached.is_relative_to(root) and cached.is_file():
                return cached
        raise


def resolve_primary_study_media(video_id: str, directory: Path, media: dict) -> Path:
    if not media.get('video_path'):
        raise FileNotFoundError('本资源使用 B 站直连')
    path = Path(media["video_path"]).resolve()
    root = directory.parent.resolve()
    # Only trusted importer metadata can register an external media root. No API
    # accepts filesystem paths. Keep resolved path containment for junctions too.
    local = is_local_study(video_id)
    if media.get("media_root") and not local:
        root = Path(media["media_root"]).resolve(strict=True)
    if local:
        root = Path(media["source_root"]).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise FileNotFoundError("视频文件不存在")
    if local:
        signature = media['signature']
        stat = path.stat()
        if (stat.st_size, stat.st_mtime_ns) != (signature['size'], signature['mtime_ns']):
            raise FileNotFoundError('原视频已改变，需要重新导入以匹配字幕')
    return path
