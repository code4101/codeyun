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

GROUPS = {'bilibili': 'B 站', 'chan': '禅课'}


def chan_resource_tree() -> dict:
    """Project the shared real filesystem listing; never persist a second Chan tree.

    Empty folders and original filenames are retained. Missing files disappear on
    refresh. New MP4s acquire study metadata and join the existing idle ASR queue.
    Symlinks outside the configured root are excluded and cycles are not followed.
    """
    from backend.core.resources.filesystem_directory import list_directory_items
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
                except (ValueError, OSError):
                    continue
                items.append({'id': video_id, 'title': entry['name'], 'parent': parent, 'path': str(path)})
    folders.sort(key=lambda f: f['path'].casefold())
    items.sort(key=lambda f: f['path'].casefold())
    return {'group': 'chan', 'title': '禅课', 'source': 'filesystem', 'root_path': str(root),
            'folders': folders, 'items': items}


def study_group(video_id: str) -> str:
    return 'chan' if video_id.startswith('local-') else 'bilibili'


def library_group(group: str, *, action: str = '', item_id: str = '', name: str = '', parent: str | None = None) -> dict:
    """Read a group or create/rename/delete/move an item within that group.

    Folder deletion requires an empty folder. This API never deletes video assets.
    """
    if group not in GROUPS:
        raise ValueError('分组不存在')
    if group == 'chan':
        if action:
            raise ValueError('禅课目录由真实文件系统管理，请在共享文件浏览器中操作')
        return chan_resource_tree()
    path = get_settings().data_dir / 'video-study' / 'library.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + '.lock', timeout=10):
        catalog = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        state = catalog.setdefault(group, {'folders': {}, 'parents': {}})
        folders, parents = state['folders'], state['parents']
        videos = {v['id']: v for v in list_studies() if study_group(v['id']) == group}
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
                folders[item_id] = {'name': name, 'parent': parent}
            elif action == 'rename' and item_id in folders:
                folders[item_id]['name'] = name
            elif action == 'delete' and item_id in folders:
                if any(f['parent'] == item_id for f in folders.values()) or any(parents.get(v) == item_id for v in videos):
                    raise ValueError('请先移出目录中的资源')
                del folders[item_id]
            elif action == 'move' and item_id in (folders.keys() | videos.keys()):
                ancestor = parent
                while ancestor:
                    if ancestor == item_id:
                        raise ValueError('目录不能移到自身或子目录')
                    ancestor = folders[ancestor]['parent']
                if item_id in folders:
                    if any(fid != item_id and f['parent'] == parent and f['name'] == folders[item_id]['name'] for fid, f in folders.items()):
                        raise ValueError('目标目录下已有同名目录')
                    folders[item_id]['parent'] = parent
                else:
                    parents[item_id] = parent
            else:
                raise ValueError('资源不存在或操作不支持')
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps(catalog, ensure_ascii=False), encoding='utf-8')
            temporary.replace(path)
        return {'group': group, 'title': GROUPS[group], 'folders': [dict(id=fid, **f) for fid, f in folders.items()],
                'items': [dict(v, parent=parents.get(v['id'])) for v in videos.values()]}
