"""Resolve short-lived Bilibili CDN URLs; video bytes go directly to the client.

Use the existing logged-in browser for metadata only. Never export cookies or
persist signed URLs. HTML5 MP4 includes audio, so native video seeking works.
"""
import threading
import time
from urllib.parse import parse_qs, urlparse

from backend.core.video_study import study_directory

_lock = threading.Lock()
_cache: dict[str, dict] = {}


def validate_stream(payload: dict) -> dict:
    data = payload.get('data') or {}
    streams = data.get('durl') or []
    if payload.get('code') != 0 or len(streams) != 1:
        raise ValueError('B 站暂未提供可直接播放的完整 MP4 视频流')
    url = str(streams[0].get('url') or '')
    parsed = urlparse(url)
    if parsed.scheme != 'https' or not (parsed.hostname or '').endswith('.bilivideo.com'):
        raise ValueError('B 站返回了不支持的视频地址')
    deadline = int(parse_qs(parsed.query).get('deadline', [int(time.time()) + 600])[0])
    if deadline <= time.time() + 60:
        raise ValueError('B 站视频地址即将过期，请重新连接')
    return {'url': url, 'quality': data.get('quality'), 'expires_at': deadline,
            'provider': 'bilibili', 'duration': float(data.get('timelength') or 0) / 1000}


def resolve_bilibili_stream(video_id: str, *, refresh: bool = False) -> dict:
    """Return a validated, bounded CDN link using the normal browser session."""
    study_directory(video_id)  # Validate before interpolation into browser JavaScript.
    with _lock:
        cached = _cache.get(video_id)
        if not refresh and cached and cached['expires_at'] > time.time() + 900:
            return dict(cached)
        from backend.core.dp_browser import connect_codeyun_dp_browser
        browser = connect_codeyun_dp_browser()
        tab = next((t for t in browser.get_tabs() if t.url.startswith('https://www.bilibili.com/')), None)
        owned = tab is None
        if owned:
            tab = browser.new_tab(f'https://www.bilibili.com/video/{video_id}/', background=True)
        try:
            payload = tab.run_js('''const id=arguments[0];return (async()=>{
                const view=await fetch('https://api.bilibili.com/x/web-interface/view?bvid='+id,{credentials:'include'}).then(r=>r.json());
                if(view.code!==0)return {code:view.code};
                return await fetch('https://api.bilibili.com/x/player/playurl?bvid='+id+'&cid='+view.data.cid+'&qn=64&fnval=0&platform=html5',{credentials:'include'}).then(r=>r.json());
            })()''', video_id, timeout=25)
            result = validate_stream(payload)
            _cache[video_id] = result
            return dict(result)
        finally:
            if owned:
                tab.close()
