"""Resolve short-lived Bilibili CDN URLs; video bytes go directly to the client.

Use the existing logged-in browser for metadata only. Never export cookies or
persist signed URLs. A DASH manifest lets the client stream and seek both tracks.
"""
import threading
import time
from urllib.parse import parse_qs, urlparse
from xml.etree.ElementTree import Element, SubElement, tostring

from backend.core.video.study import study_directory

_lock = threading.Lock()
_cache: dict[tuple[str, int], dict] = {}


def validate_dash(payload: dict) -> dict:
    """Create a standard static MPD; dash.js fetches both tracks directly from B站 CDN."""
    data = payload.get('data') or {}
    dash = data.get('dash') or {}
    videos = [v for v in dash.get('video', []) if v.get('codecs', '').startswith('avc')]
    audio = next((a for a in dash.get('audio', []) if a.get('codecs', '').startswith('mp4a')), None)
    selected = next((v for v in videos if v['id'] == data.get('quality')), None)
    if payload.get('code') != 0 or not selected or not audio:
        raise ValueError('当前清晰度没有可播放的视频和音轨')
    duration = float(data.get('timelength') or 0) / 1000
    root = Element('MPD', xmlns='urn:mpeg:dash:schema:mpd:2011', type='static',
                   profiles='urn:mpeg:dash:profile:isoff-on-demand:2011',
                   mediaPresentationDuration=f'PT{duration}S', minBufferTime='PT1.5S')
    period = SubElement(root, 'Period', start='PT0S')
    deadlines = []
    for kind, stream in [('video', selected), ('audio', audio)]:
        urls = [stream.get('baseUrl') or stream.get('base_url'), *(stream.get('backupUrl') or stream.get('backup_url') or [])]
        # Prefer the regular CDN over the edge/P2P hosts when B站 supplies backups.
        url = next((u for u in urls if u and (urlparse(u).hostname or '').endswith('.bilivideo.com')), urls[0])
        checked = validate_stream({'code': 0, 'data': {'durl': [{'url': url}]}})
        deadlines.append(checked['expires_at'])
        adaptation = SubElement(period, 'AdaptationSet', contentType=kind, mimeType=f'{kind}/mp4', segmentAlignment='true')
        rep = SubElement(adaptation, 'Representation', id=kind, bandwidth=str(stream['bandwidth']), codecs=stream['codecs'])
        if kind == 'video':
            rep.set('width', str(stream['width'])); rep.set('height', str(stream['height']))
        SubElement(rep, 'BaseURL').text = url
        ranges = stream.get('SegmentBase') or stream.get('segment_base') or {}
        base = SubElement(rep, 'SegmentBase', indexRange=ranges.get('indexRange') or ranges['index_range'])
        SubElement(base, 'Initialization', range=ranges.get('Initialization') or ranges['initialization'])
    labels = dict(zip(data.get('accept_quality', []), data.get('accept_description', [])))
    return {'manifest': tostring(root, encoding='unicode'), 'quality': selected['id'],
            'qualities': [{'id': q, 'label': labels.get(q, str(q))} for q in sorted({v['id'] for v in videos}, reverse=True)],
            'expires_at': min(deadlines), 'duration': duration, 'provider': 'bilibili'}


def validate_stream(payload: dict) -> dict:
    data = payload.get('data') or {}
    streams = data.get('durl') or []
    if payload.get('code') != 0 or len(streams) != 1:
        raise ValueError('B 站暂未提供可直接播放的完整 MP4 视频流')
    url = str(streams[0].get('url') or '')
    parsed = urlparse(url)
    if parsed.scheme != 'https' or not (parsed.hostname or '').endswith(('.bilivideo.com', '.bilivideo.cn')):
        raise ValueError('B 站返回了不支持的视频地址')
    deadline = int(parse_qs(parsed.query).get('deadline', [int(time.time()) + 600])[0])
    if deadline <= time.time() + 60:
        raise ValueError('B 站视频地址即将过期，请重新连接')
    return {'url': url, 'quality': data.get('quality'), 'expires_at': deadline,
            'provider': 'bilibili', 'duration': float(data.get('timelength') or 0) / 1000}


def resolve_bilibili_stream(video_id: str, *, refresh: bool = False, quality: int = 64) -> dict:
    """Return a validated, bounded CDN link using the normal browser session."""
    study_directory(video_id)  # Validate before interpolation into browser JavaScript.
    with _lock:
        cached = _cache.get((video_id, quality))
        if not refresh and cached and cached['expires_at'] > time.time() + 900:
            return dict(cached)
        from backend.core.devices.dp_browser import connect_codeyun_dp_browser
        browser = connect_codeyun_dp_browser()
        tab = next((t for t in browser.get_tabs() if t.url.startswith('https://www.bilibili.com/')), None)
        owned = tab is None
        if owned:
            tab = browser.new_tab(f'https://www.bilibili.com/video/{video_id}/', background=True)
        try:
            payload = tab.run_js('''const id=arguments[0],qn=arguments[1];return (async()=>{
                const view=await fetch('https://api.bilibili.com/x/web-interface/view?bvid='+id,{credentials:'include'}).then(r=>r.json());
                if(view.code!==0)return {code:view.code};
                return await fetch('https://api.bilibili.com/x/player/playurl?bvid='+id+'&cid='+view.data.cid+'&qn='+qn+'&fnval=4048&fourk=1&platform=html5&high_quality=1',{credentials:'include'}).then(r=>r.json());
            })()''', video_id, quality, timeout=25)
            result = validate_dash(payload)
            _cache[(video_id, quality)] = result
            return dict(result)
        finally:
            if owned:
                tab.close()
