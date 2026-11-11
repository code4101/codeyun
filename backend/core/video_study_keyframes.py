"""Owner-scoped frame bookmarks. Images and timestamps are independent of paragraph grouping."""
import base64
import io
import json
import math
import re
import uuid
from pathlib import Path
from filelock import FileLock
from PIL import Image
from backend.core.video_study import load_study, study_directory


def keyframe_image(video_id: str, owner_id: int, frame_id: str) -> Path:
    if not re.fullmatch(r'[0-9a-f]{32}', frame_id):
        raise ValueError('关键画面不存在')
    return study_directory(video_id) / 'keyframes' / str(int(owner_id)) / (frame_id + '.jpg')


def keyframe_library(video_id: str, owner_id: int, *, action: str = '', frame_id: str = '',
                     time: float = 0, image: str = '', note: str = '') -> list[dict]:
    """Atomic catalog CRUD, bounded image decoding, sentence association and per-video quota."""
    study = load_study(video_id)
    root = study_directory(video_id) / 'keyframes' / str(int(owner_id))
    root.mkdir(parents=True, exist_ok=True)
    path = root / 'index.json'
    with FileLock(str(path) + '.lock', timeout=10):
        items = json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
        if not action:
            return items
        if len(note) > 2000:
            raise ValueError('笔记最多 2000 字')
        if action == 'create':
            if len(items) >= 200:
                raise ValueError('每个视频最多保存 200 张关键画面')
            if not math.isfinite(time) or not 0 <= time <= study['duration']:
                raise ValueError('画面时间超出视频范围')
            if not image.startswith('data:image/jpeg;base64,') or len(image) > 3_000_000:
                raise ValueError('请上传有效的 JPEG 画面（不超过 2 MB）')
            try:
                raw = base64.b64decode(image.split(',', 1)[1], validate=True)
                if len(raw) > 2_000_000:
                    raise ValueError('画面文件过大')
                with Image.open(io.BytesIO(raw)) as source:
                    if source.format != 'JPEG' or source.width * source.height > 4_000_000:
                        raise ValueError('画面尺寸过大或格式不支持')
                    source.load()
                    source = source.convert('RGB')
                    source.thumbnail((1280, 1280))
                    output = io.BytesIO(); source.save(output, 'JPEG', quality=85)
            except Exception as exc:
                raise ValueError('画面文件无法读取') from exc
            frame_id = uuid.uuid4().hex
            from backend.core.video_study_tools import personal_subtitles
            segments = personal_subtitles(video_id, owner_id)['segments']
            segment = next((s for s in segments if s['start'] <= time < s['end']), None)
            item = {'id': frame_id, 'time': time, 'note': note,
                    'subtitle': segment['text'] if segment else '',
                    'sentence_start': segment['start'] if segment else None}
            keyframe_image(video_id, owner_id, frame_id).write_bytes(output.getvalue())
            items.append(item)
        elif action in ('update', 'delete'):
            item = next((x for x in items if x['id'] == frame_id), None)
            if item is None:
                raise ValueError('关键画面不存在')
            if action == 'update':
                item['note'] = note
            else:
                items.remove(item)
        else:
            raise ValueError('不支持的操作')
        temporary = root / (uuid.uuid4().hex + '.tmp')
        temporary.write_text(json.dumps(sorted(items, key=lambda x: x['time']), ensure_ascii=False), encoding='utf-8')
        temporary.replace(path)
        if action == 'delete':
            keyframe_image(video_id, owner_id, frame_id).unlink(missing_ok=True)
        return sorted(items, key=lambda x: x['time'])
