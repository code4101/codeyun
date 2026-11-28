"""Video study tools: remote comments and owner-scoped subtitle corrections."""
import json
from pathlib import Path
from xml.etree import ElementTree
from urllib.parse import urlencode
from filelock import FileLock
from backend.core.video.study import study_directory, load_study


def parse_danmaku(xml: str) -> list[dict]:
    """B 站普通弹幕池 -> 播放器通用时间/位置/颜色/文本；特殊弹幕不误当普通文字。"""
    items = []
    for row in ElementTree.fromstring(xml).findall('d'):
        fields = row.get('p', '').split(',')
        if len(fields) < 4 or fields[1] not in ('1', '2', '3', '4', '5'):
            continue
        try:
            items.append({'time': max(0, float(fields[0])), 'type': {'4': 2, '5': 1}.get(fields[1], 0),
                          'color': int(fields[3]), 'author': '', 'text': row.text or ''})
        except ValueError:
            continue
    return sorted(items, key=lambda x: x['time'])


def get_video_danmaku(video_id: str) -> dict:
    """读取 B 站当前普通弹幕池（非全部历史弹幕），不包含发送能力。"""
    study_directory(video_id)
    view = read_bilibili_api('/x/web-interface/view', {'bvid': video_id})
    from backend.core.devices.dp_browser import connect_codeyun_dp_browser
    browser = connect_codeyun_dp_browser()
    tab = browser.new_tab('https://www.bilibili.com/', background=True)
    try:
        xml = tab.run_js("return fetch(arguments[0],{credentials:'include'}).then(r=>{if(!r.ok)throw Error(r.status);return r.text()})",
                         f"https://api.bilibili.com/x/v1/dm/list.so?oid={int(view['cid'])}", timeout=30)
        return {'items': parse_danmaku(xml), 'source': 'bilibili-current-pool'}
    finally:
        tab.close()


def read_bilibili_api(path: str, params: dict) -> dict:
    from backend.core.devices.dp_browser import connect_codeyun_dp_browser
    browser = connect_codeyun_dp_browser()
    tab = next((t for t in browser.get_tabs() if t.url.startswith('https://www.bilibili.com/')), None)
    owned = tab is None
    if owned:
        tab = browser.new_tab('https://www.bilibili.com/', background=True)
    try:
        result = tab.run_js("return fetch(arguments[0],{credentials:'include'}).then(r=>r.json())",
                            'https://api.bilibili.com' + path + '?' + urlencode(params), timeout=25)
        if result.get('code') != 0:
            raise ValueError('B 站暂时未返回评论，请稍后重试')
        return result['data']
    finally:
        if owned:
            tab.close()


def comment_row(row: dict) -> dict:
    member = row.get('member') or {}
    return {'id': str(row.get('rpid_str') or row['rpid']), 'author': member.get('uname', ''),
            'text': (row.get('content') or {}).get('message', ''), 'likes': row.get('like', 0),
            'time': row.get('ctime', 0), 'reply_count': row.get('rcount', 0),
            'replies': [comment_row(r) for r in row.get('replies') or []]}


def get_video_comments(video_id: str, page: int, sort: str, root: int | None = None) -> dict:
    study_directory(video_id)
    view = read_bilibili_api('/x/web-interface/view', {'bvid': video_id})
    params = {'oid': view['aid'], 'type': 1, 'pn': page, 'ps': 20}
    if root:
        params['root'] = root
        data = read_bilibili_api('/x/v2/reply/reply', params)
    else:
        params['sort'] = 2 if sort == 'hot' else 0
        data = read_bilibili_api('/x/v2/reply', params)
    return {'page': page, 'total': (data.get('page') or {}).get('count', 0),
            'items': [comment_row(r) for r in data.get('replies') or []]}


def _subtitle_state(directory, owner_id: int, source: list[dict]) -> tuple[Path, int, dict]:
    from backend.core.video.subtitle_document import load_saved
    path = directory / f'my-subtitles-{int(owner_id)}.json'
    saved = json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
    revision, document = load_saved(saved, source)
    return path, revision, document


def _write_subtitle_state(path: Path, revision: int, document: dict) -> None:
    saved = {**document, 'revision': int(revision)}
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(saved, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    tmp.replace(path)


def read_personal_subtitle_document(video_id: str, owner_id: int) -> tuple[int, dict]:
    """Read a single owner revision and rebind its document to the current source facts."""
    directory = study_directory(video_id)
    source = load_study(video_id)['segments']
    path = directory / f'my-subtitles-{int(owner_id)}.json'
    with FileLock(str(path) + '.lock', timeout=10):
        _, revision, document = _subtitle_state(directory, owner_id, source)
    return revision, document


def personal_subtitles(video_id: str, owner_id: int, *, texts: list[str] | None = None, revision: int = 0) -> dict:
    """Compatibility API plus the structured document used by the visual editor.

    Legacy callers may still submit the complete ``texts`` array. New callers use
    :func:`edit_personal_subtitles`, whose finite commands preserve stable cue IDs.
    """
    from backend.core.video.subtitle_document import apply_texts, public_payload
    if texts is None:
        current_revision, document = read_personal_subtitle_document(video_id, owner_id)
        return public_payload(document, current_revision)
    directory = study_directory(video_id)
    source = load_study(video_id)['segments']
    path = directory / f'my-subtitles-{int(owner_id)}.json'
    with FileLock(str(path) + '.lock', timeout=10):
        path, current_revision, document = _subtitle_state(directory, owner_id, source)
        if revision != current_revision:
            raise ValueError('字幕已在另一个窗口更新，请刷新后重新编辑')
        document = apply_texts(document, texts)
        next_revision = current_revision + 1
        _write_subtitle_state(path, next_revision, document)
        return public_payload(document, next_revision)


def edit_personal_subtitles(video_id: str, owner_id: int, *, revision: int, command: dict) -> dict:
    """Apply one validated structural command under an optimistic revision lock."""
    from backend.core.video.subtitle_document import apply_command, public_payload
    directory = study_directory(video_id)
    source = load_study(video_id)['segments']
    path = directory / f'my-subtitles-{int(owner_id)}.json'
    with FileLock(str(path) + '.lock', timeout=10):
        path, current_revision, document = _subtitle_state(directory, owner_id, source)
        if revision != current_revision:
            raise ValueError('字幕已在另一个窗口更新，请刷新后重新编辑')
        document = apply_command(document, command)
        next_revision = current_revision + 1
        _write_subtitle_state(path, next_revision, document)
        return public_payload(document, next_revision)
