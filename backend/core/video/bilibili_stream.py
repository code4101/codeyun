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

# Known Bilibili video CDN hostname suffixes.  Extend here when B站 adds new CDN domains.
_BILI_CDN_HOSTS = ('.bilivideo.com', '.bilivideo.cn', '.bilivideo.net', '.hdslb.com', '.solseed.cn')


def _media_expiry(url: str) -> int:
    if not url:
        raise ValueError('B 站返回了不支持的视频地址')
    try:
        parsed = urlparse(url)
        allowed = parsed.scheme == 'https' and (parsed.hostname or '').endswith(_BILI_CDN_HOSTS)
        has_credentials = parsed.username is not None or parsed.password is not None
    except ValueError as exc:
        raise ValueError('B 站返回了不支持的视频地址') from exc
    if not allowed or has_credentials:
        raise ValueError('B 站返回了不支持的视频地址')
    try:
        deadline = int(parse_qs(parsed.query).get('deadline', [int(time.time()) + 600])[0])
    except ValueError as exc:
        raise ValueError('B 站视频地址的有效期无效') from exc
    if deadline <= time.time() + 60:
        raise ValueError('B 站视频地址即将过期，请重新连接')
    return deadline


def _track_url(stream: dict) -> tuple[str, int]:
    """Try the provider's primary and each backup independently for this track."""
    urls = [stream.get('baseUrl') or stream.get('base_url'), *(stream.get('backupUrl') or stream.get('backup_url') or [])]
    first_error = None
    for url in urls:
        if not isinstance(url, str) or not url:
            continue
        try:
            return url, _media_expiry(url)
        except ValueError as exc:
            if first_error is None:
                first_error = exc
    raise first_error or ValueError('B 站返回了不支持的视频地址')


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
        url, expires_at = _track_url(stream)
        deadlines.append(expires_at)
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
    deadline = _media_expiry(url)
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
            payload = tab.run_js('''const [id,qn,hosts]=arguments; const allowedHosts=hosts.split(','); return (async()=>{
                const view=await fetch('https://api.bilibili.com/x/web-interface/view?bvid='+id,{credentials:'include'}).then(r=>r.json());
                if(view.code!==0)return {code:view.code};
                // The HTML5 variant may expose only a regional endpoint. The standard DASH
                // response includes CDN alternatives, but their audio and video availability differs.
                const request='https://api.bilibili.com/x/player/playurl?bvid='+id+'&cid='+view.data.cid+'&qn='+qn+'&fnval=4048&fourk=1&high_quality=1';
                async function probe(track, url) {
                    const parsed=new URL(url);
                    if (parsed.protocol!=='https:' || parsed.username || parsed.password ||
                        !allowedHosts.some(suffix=>parsed.hostname.endsWith(suffix))) throw Error('CDN');
                    const ranges=track.SegmentBase || track.segment_base;
                    const end=Number((ranges?.indexRange || ranges?.index_range || '').split('-')[1]);
                    if (!Number.isInteger(end) || end<1 || end>65535) throw Error('range');
                    const response=await fetch(url,{headers:{Range:'bytes=0-'+end},referrerPolicy:'no-referrer',
                        credentials:'omit', signal:AbortSignal.timeout(3800)});
                    if (response.status!==206) { void response.body?.cancel(); throw Error('range'); }
                    if ((await response.arrayBuffer()).byteLength!==end+1) throw Error('range');
                    return {...track,baseUrl:url};
                }
                function firstReachable(tracks) {
                    return Promise.any(tracks.flatMap(track=>[
                        track.baseUrl || track.base_url, ...(track.backupUrl || track.backup_url || [])
                    ].filter(Boolean).map(url=>probe(track,url)))).catch(()=>null);
                }
                let result;
                for(let attempt=0;attempt<2;attempt++){
                    result=await fetch(request,{credentials:'include'}).then(r=>r.json());
                    const data=result.data, dash=data?.dash;
                    if(result.code!==0 || !dash) return result;
                    const video=(dash.video||[]).filter(v=>v.id===data.quality && v.codecs?.startsWith('avc'));
                    const audio=(dash.audio||[]).filter(a=>a.codecs?.startsWith('mp4a'));
                    if(!video.length || !audio.length) return result;
                    const [videoTrack,audioTrack]=await Promise.all([firstReachable(video),firstReachable(audio)]);
                    if(videoTrack) dash.video=[videoTrack,...dash.video];
                    if(audioTrack) dash.audio=[audioTrack,...dash.audio];
                    if(videoTrack && audioTrack) return result;
                }
                return result;
            })()''', video_id, quality, ','.join(_BILI_CDN_HOSTS), timeout=27)
            result = validate_dash(payload)
            _cache[(video_id, quality)] = result
            return dict(result)
        finally:
            if owned:
                tab.close()
