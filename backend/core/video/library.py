"""Video groups are independent resource trees; folders organize references only.

Original media and transcripts stay in the study store. One locked catalog owns
parentage, name uniqueness and cycle checks, including concurrent browser edits.
"""
import json
import uuid
import hashlib
from pathlib import Path
from filelock import FileLock
from backend.core.settings import get_settings
from backend.core.video.study import list_studies

GROUPS = {'bilibili': 'B 站', 'chan': '禅课', 'titan': '进击的巨人'}


def chan_resource_tree() -> dict:
    """Project the default Chan placement; catalog edits never move source files.

    Empty folders and original filenames are retained. Missing files disappear on
    refresh. New MP4s acquire study metadata and join the existing idle ASR queue.
    Symlinks outside the configured root are excluded and cycles are not followed.
    """
    from backend.core.resources.filesystem_directory import list_directory_items
    from backend.core.video.chan_dates import chan_timeline_date
    from backend.core.video.chan_transcription import CHAN_ROOT, reference_chan_video
    root = CHAN_ROOT.resolve(strict=True)
    folders, items, visited = [], [], set()
    stack = [(root, None)]
    while stack:
        directory, parent = stack.pop()
        real = directory.resolve(strict=True)
        if real in visited or not real.is_relative_to(root):
            continue
        visited.add(real)
        listing = list_directory_items(absolute_path=str(directory))
        for entry in listing['items']:
            path = Path(entry['path'])
            if entry['is_dir']:
                resolved = path.resolve(strict=True)
                if resolved in visited or not resolved.is_relative_to(root):
                    continue
                folder_id = 'fs-' + hashlib.sha256(str(path).casefold().encode()).hexdigest()[:24]
                folders.append({'id': folder_id, 'name': entry['name'], 'parent': parent, 'path': str(path)})
                stack.append((path, folder_id))
            elif path.suffix.lower() == '.mp4':
                try:
                    video_id = reference_chan_video(path, root=root)
                    timeline_at, date_source = chan_timeline_date(path)
                except (ValueError, OSError):
                    continue
                items.append({'id': video_id, 'title': entry['name'], 'parent': parent, 'path': str(path),
                              'timeline_at': timeline_at, 'date_source': date_source})
    folders.sort(key=lambda f: f['path'].casefold())
    items.sort(key=lambda f: f['path'].casefold())
    return {'group': 'chan', 'title': '禅课', 'source': 'filesystem', 'root_path': str(root),
            'folders': folders, 'items': items}


def study_group(video_id: str) -> str:
    if video_id.startswith('titan-'):
        return 'titan'
    return 'chan' if video_id.startswith('local-') else 'bilibili'


def library_catalog_path() -> Path:
    path = get_settings().data_dir / 'video-study' / 'library.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def save_library_catalog(path: Path, catalog: dict) -> None:
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(catalog, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def record_bilibili_collection(collection_id: str, name: str, members: set[str], *, complete: bool) -> None:
    """Store one source snapshot; all imported and future members share the same series."""
    path = library_catalog_path()
    with FileLock(str(path) + '.lock', timeout=10):
        catalog = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        state = catalog.setdefault('bilibili', {})
        collections = state.setdefault('collections', {})
        previous = collections.get(collection_id, {})
        if not complete:
            members = members.union(previous.get('members', []))
        record = {'name': name, 'members': sorted(members)}
        if record != previous:
            collections[collection_id] = record
            save_library_catalog(path, catalog)


def _group_sources(group: str) -> tuple[dict, dict]:
    if group not in GROUPS:
        raise ValueError('分组不存在')
    if group == 'titan':
        from backend.core.video.local_series import titan_resource_tree
        source = titan_resource_tree()
    else:
        source = chan_resource_tree() if group == 'chan' else {'folders': [], 'items': []}
    if group == 'titan':
        videos = {item['id']: item for item in source['items']}
    elif group == 'chan':
        studies = [video for video in list_studies() if study_group(video['id']) == group]
        durations = {video['id']: video.get('duration') for video in studies}
        videos = {item['id']: dict(item, duration=durations.get(item['id'])) for item in source['items']}
    else:
        videos = {video['id']: dict(video, timeline_at=video.get('published_at'))
                  for video in list_studies() if study_group(video['id']) == group}
    return source, videos


def read_library_group_inputs(group: str) -> tuple[dict, dict, dict]:
    """Read the existing sources and one committed catalog state in provider order."""
    source, videos = _group_sources(group)
    path = library_catalog_path()
    with FileLock(str(path) + '.lock', timeout=10):
        catalog = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        return source, videos, catalog.get(group, {})


def _group_placement(source: dict, videos: dict, folder_overrides: dict, parent_overrides: dict) -> tuple[dict, dict, dict]:
    source_folders = {folder['id']: {key: value for key, value in folder.items() if key != 'id'}
                      for folder in source['folders']}
    folders = dict(source_folders)
    for folder_id, folder in folder_overrides.items():
        if folder is None:
            folders.pop(folder_id, None)
        elif folder_id in source_folders or folder_id.startswith('folder-'):
            folders[folder_id] = {**source_folders.get(folder_id, {}), **folder}
    for folder_id, folder in folders.items():
        if folder['parent'] is not None and folder['parent'] not in folders:
            folders[folder_id] = dict(folder, parent=None)
    parents = {video_id: parent if parent in folders else None for video_id, video in videos.items()
               for parent in [parent_overrides.get(video_id, video.get('parent'))]}
    return source_folders, folders, parents


def _group_response(group: str, source: dict, videos: dict, state: dict, folders: dict, parents: dict) -> dict:
    manual_series = state.get('manual_series', {})
    series_by_video = {}
    for collection_id, collection in state.get('collections', {}).items():
        series = {'id': f'bilibili:{collection_id}', 'name': collection['name']}
        for video_id in collection['members']:
            if video_id in videos:
                series_by_video.setdefault(video_id, []).append(series)
    for video_id, name in manual_series.items():
        series_by_video.setdefault(video_id, []).append({'id': f'manual:{name}', 'name': name})
    return {**source, 'group': group, 'title': GROUPS[group], 'folders': [dict(id=fid, **f) for fid, f in folders.items()],
            'items': [dict(video, parent=parents.get(video_id), series=series_by_video.get(video_id, []),
                           manual_series=manual_series.get(video_id, '')) for video_id, video in videos.items()]}


def render_library_group(group: str, source: dict, videos: dict, state: dict) -> dict:
    _, folders, parents = _group_placement(source, videos, state.get('folders', {}), state.get('parents', {}))
    return _group_response(group, source, videos, state, folders, parents)


def library_group(group: str, *, action: str = '', item_id: str = '', name: str = '', parent: str | None = None) -> dict:
    """Read a group or edit its placement and series metadata under the catalog lock."""
    if not action and parent is None:
        return render_library_group(group, *read_library_group_inputs(group))
    source, videos = _group_sources(group)
    path = library_catalog_path()
    with FileLock(str(path) + '.lock', timeout=10):
        catalog = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        state = catalog.setdefault(group, {})
        folder_overrides, parent_overrides = state.setdefault('folders', {}), state.setdefault('parents', {})
        source_folders, folders, parents = _group_placement(source, videos, folder_overrides, parent_overrides)
        manual_series = state.setdefault('manual_series', {})
        if parent is not None and parent not in folders:
            raise ValueError('目标目录不存在')
        if action:
            if action in ('create', 'rename'):
                name = name.strip()
                if not name or len(name) > 120 or any(c in name for c in '/\\\x00'):
                    raise ValueError('目录名无效')
                target_parent = parent if action == 'create' else folders.get(item_id, {}).get('parent')
                if any(f['name'] == name and f['parent'] == target_parent and fid != item_id for fid, f in folders.items()):
                    raise ValueError('同一目录下已有同名目录')
            if action == 'create':
                item_id = 'folder-' + uuid.uuid4().hex
                folder_overrides[item_id] = folders[item_id] = {'name': name, 'parent': parent}
            elif action == 'rename' and item_id in folders:
                folders[item_id] = dict(folders[item_id], name=name)
                folder_overrides[item_id] = {**(folder_overrides.get(item_id) or {}), 'name': name}
            elif action == 'delete' and item_id in folders:
                if any(f['parent'] == item_id for f in folders.values()) or any(parents.get(v) == item_id for v in videos):
                    raise ValueError('请先移出目录中的资源')
                del folders[item_id]
                if item_id in source_folders:
                    folder_overrides[item_id] = None
                else:
                    folder_overrides.pop(item_id, None)
            elif action == 'set-series' and item_id in videos:
                name = name.strip()
                if len(name) > 120:
                    raise ValueError('系列名称过长')
                if name:
                    manual_series[item_id] = name
                else:
                    manual_series.pop(item_id, None)
            elif action == 'move' and item_id in (folders.keys() | videos.keys()):
                ancestor = parent
                while ancestor:
                    if ancestor == item_id:
                        raise ValueError('目录不能移到自身或子目录')
                    ancestor = folders[ancestor]['parent']
                if item_id in folders:
                    if any(fid != item_id and f['parent'] == parent and f['name'] == folders[item_id]['name'] for fid, f in folders.items()):
                        raise ValueError('目标目录下已有同名目录')
                    folders[item_id] = dict(folders[item_id], parent=parent)
                    folder_overrides[item_id] = {**(folder_overrides.get(item_id) or {}), 'parent': parent}
                else:
                    parent_overrides[item_id] = parents[item_id] = parent
            else:
                raise ValueError('资源不存在或操作不支持')
            save_library_catalog(path, catalog)
        return _group_response(group, source, videos, state, folders, parents)
