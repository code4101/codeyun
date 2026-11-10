"""Video groups are independent resource trees; folders organize references only.

Original media and transcripts stay in the study store. One locked catalog owns
parentage, name uniqueness and cycle checks, including concurrent browser edits.
"""
import json
import uuid
from filelock import FileLock
from backend.core.settings import get_settings
from backend.core.video_study import list_studies

GROUPS = {'bilibili': 'B 站', 'chan': '禅课'}


def study_group(video_id: str) -> str:
    return 'chan' if video_id.startswith('local-') else 'bilibili'


def library_group(group: str, *, action: str = '', item_id: str = '', name: str = '', parent: str | None = None) -> dict:
    """Read a group or create/rename/delete/move an item within that group.

    Folder deletion requires an empty folder. This API never deletes video assets.
    """
    if group not in GROUPS:
        raise ValueError('分组不存在')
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
