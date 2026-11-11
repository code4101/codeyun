"""Video study tools: remote comments and owner-scoped subtitle corrections."""
import json
from xml.etree import ElementTree
from urllib.parse import urlencode
from filelock import FileLock
from backend.core.video_study import study_directory, load_study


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
    from backend.core.dp_browser import connect_codeyun_dp_browser
    browser = connect_codeyun_dp_browser()
    tab = browser.new_tab('https://www.bilibili.com/', background=True)
    try:
        xml = tab.run_js("return fetch(arguments[0],{credentials:'include'}).then(r=>{if(!r.ok)throw Error(r.status);return r.text()})",
                         f"https://api.bilibili.com/x/v1/dm/list.so?oid={int(view['cid'])}", timeout=30)
        return {'items': parse_danmaku(xml), 'source': 'bilibili-current-pool'}
    finally:
        tab.close()


def read_bilibili_api(path: str, params: dict) -> dict:
    from backend.core.dp_browser import connect_codeyun_dp_browser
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


def personal_subtitles(video_id: str, owner_id: int, *, texts: list[str] | None = None, revision: int = 0) -> dict:
    """Keep source timestamps; revision prevents two tabs from overwriting corrections."""
    directory = study_directory(video_id)
    source = load_study(video_id)['segments']
    path = directory / f'my-subtitles-{int(owner_id)}.json'
    with FileLock(str(path) + '.lock', timeout=10):
        saved = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'revision': 0, 'segments': source}
        if texts is None:
            return saved if saved['revision'] else {'revision': 0, 'segments': source}
        if revision != saved['revision']:
            raise ValueError('字幕已在另一个窗口更新，请刷新后重新编辑')
        if len(texts) != len(source) or any(len(t) > 5000 for t in texts):
            raise ValueError('字幕数量或文本长度不合法')
        saved = {'revision': revision + 1, 'segments': [{**s, 'text': text} for s, text in zip(source, texts)]}
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
        tmp.replace(path)
        return saved
