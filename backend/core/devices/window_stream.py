"""Owner-facing single-window WebRTC, backed by pinned webrtc-streamer v0.8.21.

The browser and native producer both use TURN over public TLS 443. The producer
only accepts plain TURN/TCP, so a verified TLS bridge adapts that transport.
No pixels pass through FastAPI. Signalling stays behind normal owner auth.
Install the release and relay settings in data_dir/runtime/window-stream/config.json.

On yun, codeyun-window-turn.service reads /etc/codeyun/window-stream-turn.conf.
Nginx /etc/nginx/stream-conf.d/codeyun-window-stream.conf multiplexes public
443: www.code4101.com without ALPN is TURN/TLS; HTTP ALPN and other names
continue to the existing HTTPS sites on loopback 8443, with PROXY real IPs.
The second loopback TLS listener reuses the existing www certificate, so normal
certificate renewal also covers TURN. Both endpoints must use this same relay:
the restricted public firewall exposes neither 3478 nor the UDP relay range.
"""
from __future__ import annotations

import atexit
import asyncio
import base64
import hashlib
import hmac
import json
import socket
import ssl
import subprocess
import threading
import time
import uuid
from pathlib import Path

import requests

from backend.core.devices import window_projection as projection
from backend.core.devices.window_capture_preview import get_capture_rect, get_extended_window_rect
from backend.core.settings import get_settings


async def connect_relay_tls(host: str, context: ssl.SSLContext, *, retry_delay: float = .4):
    """Hedge a stalled TCP/TLS handshake once, closing the unused connection.

    Public relay handshakes normally take ~100ms but packet loss can delay a
    fresh TCP connection for seconds. One staggered retry avoids serial TCP
    retransmission waits without doubling connections on the healthy path.
    Both attempts use the same verified certificate and relay endpoint.
    """
    async def attempt(delay):
        if delay:
            await asyncio.sleep(delay)
        return await asyncio.open_connection(host, 443, ssl=context, server_hostname=host)

    tasks = {asyncio.create_task(attempt(0)), asyncio.create_task(attempt(retry_delay))}
    winner = None
    try:
        async with asyncio.timeout(15):
            pending = tasks.copy()
            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    if not task.cancelled() and task.exception() is None:
                        winner = task
                        return task.result()
                if not pending:
                    next(iter(done)).result()  # Preserve the actual transport error.
    finally:
        for task in tasks:
            if task is not winner:
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for task in tasks:
            if task is not winner and not task.cancelled() and task.exception() is None:
                task.result()[1].close()

def stream_config_path() -> Path:
    return get_settings().data_dir / 'runtime' / 'window-stream' / 'config.json'


def turn_credentials(secret: str, *, lifetime: int = 3600) -> dict:
    """Coturn REST credentials expire; the shared signing secret never leaves mf."""
    username = str(int(time.time()) + lifetime)
    credential = base64.b64encode(hmac.new(secret.encode(), username.encode(), hashlib.sha1).digest()).decode()
    return {'username': username, 'credential': credential}


def capture_layouts(outer: tuple, client: tuple, extended: tuple, *, border_x: int,
                    border_y: int, border_top: int, resizable: bool) -> list[dict]:
    """Describe v0.8.21's Windows capture origins, including cropped-frame stride.

    Upstream removes resize borders but encodes stride/4 as image width. The
    cropped frame can retain the original window stride. Match actual video
    dimensions before cropping to the client area; never guess pointer offsets.
    """
    left, top, right, bottom = outer
    candidates = [(outer, right-left)]
    if resizable:
        cropped = (left+border_x, top+border_top, right-border_x, bottom-border_y)
        candidates.extend([(cropped, right-left), (cropped, cropped[2]-cropped[0])])
    candidates.append((extended, extended[2]-extended[0]))
    rows = []
    for rect, stride_width in candidates:
        x, y = client[0]-rect[0], client[1]-rect[1]
        width, height = client[2]-client[0], client[3]-client[1]
        # Chrome's custom title bar starts at the outer top edge. Upstream
        # removes that one-pixel border, leaving client y=-1. Canvas clips this
        # absent border into a one-pixel destination inset, preserving all
        # native coordinates instead of shifting the entire client image.
        if min(x, y) < -1 or x+width > stride_width+1 or y+height > rect[3]-rect[1]+1:
            continue
        row = dict(frame_width=stride_width, frame_height=rect[3]-rect[1], x=x, y=y, width=width, height=height)
        if row not in rows:
            rows.append(row)
    return rows


def window_metadata(window_id: str) -> dict:
    """Resolve identity and current client geometry without capturing or focusing."""
    import win32api
    import win32con
    import win32gui
    window = projection.selected_window(window_id)
    hwnd = window.hwnd
    if win32gui.IsIconic(hwnd):
        raise ValueError('窗口已最小化，请恢复窗口后重新连接实时画面')
    client = get_capture_rect(hwnd, 'client')
    width, height = client[2]-client[0], client[3]-client[1]
    if width <= 0 or height <= 0 or width*height > 16_000_000:
        raise ValueError('窗口尺寸不支持实时画面')
    layouts = capture_layouts(win32gui.GetWindowRect(hwnd), client, get_extended_window_rect(hwnd),
        border_x=win32api.GetSystemMetrics(win32con.SM_CXSIZEFRAME),
        border_y=win32api.GetSystemMetrics(win32con.SM_CYSIZEFRAME),
        border_top=win32api.GetSystemMetrics(win32con.SM_CYBORDER),
        resizable=bool(win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE) & (win32con.WS_THICKFRAME | 0x80)))
    return dict(window_id=window_id, title=window.title, width=width, height=height,
                input_token=projection.input_token(window_id, width, height), layouts=layouts)


class WindowStreamService:
    """Bounded sessions, unique upstream peer IDs, idle cleanup and child lifetime."""
    def __init__(self):
        self.lock = threading.RLock()
        self.sessions: dict[str, dict] = {}
        self.process = None
        self.job = None
        self.port = 0
        self.loop = None
        self.bridge = None
        self.thread = None
        self.started_at = 0.0
        self.idle_at = time.monotonic()
        self.reaper_started = False
        self.tls_context = None
        self.bridge_timings: list[dict] = []
        self.http = requests.Session()
        self.http.trust_env = False

    def config(self) -> dict:
        path = stream_config_path()
        if not path.is_file():
            raise ValueError('实时画面尚未安装，仍可使用截图模式')
        config = json.loads(path.read_text(encoding='utf-8'))
        if not Path(config['executable']).is_file() or not config.get('turn_secret'):
            raise ValueError('实时画面配置不完整')
        return config

    def available(self) -> bool:
        try:
            self.config()
            return True
        except (OSError, ValueError, KeyError):
            return False

    async def _bridge_client(self, reader, writer):
        """Only local producer connections may use this TURN/TLS adapter."""
        other = None
        tasks = []
        try:
            peer = writer.get_extra_info('peername')[0]
            if peer != self.bridge_host:
                return
            started = time.monotonic()
            upstream, other = await connect_relay_tls(self.turn_host, self.tls_context)
            self.bridge_timings.append({'connected_at':time.monotonic(),
                                        'tls_connect_ms':round((time.monotonic()-started)*1000, 1)})
            del self.bridge_timings[:-16]
            async def pump(source, destination):
                while data := await source.read(65536):
                    destination.write(data)
                    await destination.drain()
            tasks = [asyncio.create_task(pump(reader, other)), asyncio.create_task(pump(upstream, writer))]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except (OSError, TimeoutError, ssl.SSLError):
            pass
        finally:
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            writer.close()
            if other:
                other.close()

    def _start(self):
        if self.process and self.process.poll() is None:
            return
        if self.loop:
            self.stop()
        config = self.config()
        self.turn_host = config.get('turn_host', 'www.code4101.com')
        self.tls_context = ssl.create_default_context()
        # libwebrtc binds TURN sockets to the physical adapter: loopback targets
        # fail with WSAEADDRNOTAVAIL. Bind the adapter address and gate peers.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect((self.turn_host, 443))
            self.bridge_host = probe.getsockname()[0]
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, name='window-turn-tls', daemon=True)
        self.thread.start()
        self.bridge = asyncio.run_coroutine_threadsafe(
            asyncio.start_server(self._bridge_client, self.bridge_host, 0), self.loop).result(10)
        bridge_port = self.bridge.sockets[0].getsockname()[1]
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            self.port = listener.getsockname()[1]
        credentials = turn_credentials(config['turn_secret'], lifetime=86400)
        turn = f"{credentials['username']}:{credentials['credential']}@{self.bridge_host}:{bridge_port}?transport=tcp"
        from backend.core.services.launcher import popen_service
        self.process = popen_service([config['executable'], '-H', f'127.0.0.1:{self.port}',
            '--stun=', '-I', '1', '-t', turn, '-m', '8'], cwd=str(Path(config['executable']).parent))
        if __import__('os').name == 'nt':
            import win32api, win32job
            self.job = win32job.CreateJobObject(None, '')
            info = win32job.QueryInformationJobObject(self.job, win32job.JobObjectExtendedLimitInformation)
            info['BasicLimitInformation']['LimitFlags'] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(self.job, win32job.JobObjectExtendedLimitInformation, info)
            handle = win32api.OpenProcess(0x0100 | 0x0001, False, self.process.pid)
            try:
                win32job.AssignProcessToJobObject(self.job, handle)
            finally:
                handle.Close()
        for _ in range(40):
            if self.process.poll() is not None:
                raise RuntimeError('实时画面服务启动失败')
            try:
                self._request('get', 'help')
                break
            except requests.RequestException:
                time.sleep(.1)
        else:
            self.stop()
            raise RuntimeError('实时画面服务未就绪')
        self.started_at = time.monotonic()
        if not self.reaper_started:
            self.reaper_started = True
            threading.Thread(target=self._reap, name='window-stream-cleanup', daemon=True).start()

    def _request(self, method: str, action: str, *, peer: str | None = None, **kwargs):
        params = kwargs.pop('params', {})
        if peer:
            params['peerid'] = peer
        response = self.http.request(method, f'http://127.0.0.1:{self.port}/api/{action}',
                                     params=params, timeout=10, **kwargs)
        response.raise_for_status()
        return response.json()

    def create(self, window_id: str, owner: int) -> dict:
        started = time.monotonic()
        with self.lock:
            metadata = window_metadata(window_id)
            matches = [w for w in projection.list_projection_windows() if w['title'] == metadata['title']]
            if len(matches) != 1:
                raise ValueError('存在同名窗口，实时采集无法唯一定位；请使用截图模式')
            if len(self.sessions) >= 4:
                raise ValueError('实时连接已达上限，请关闭其他窗口页面后重试')
            try:
                if not self.sessions and self.started_at and time.monotonic()-self.started_at > 43200:
                    self.stop()
                self._start()
            except Exception:
                self.stop()
                raise
            ready = time.monotonic()
            peer = uuid.uuid4().hex  # Reusing a peer ID can crash upstream.
            try:
                offer = self._request('get', 'createOffer', peer=peer,
                                      params={'url': 'window://' + metadata['title']})
                if not offer.get('sdp'):
                    raise RuntimeError('窗口未返回实时视频')
            except Exception:
                self._close(peer)
                raise
            self.sessions[peer] = dict(owner=owner, window_id=window_id, seen=time.monotonic(), created=time.monotonic())
            config = self.config()
            ice = dict(urls=[f"turns:{self.turn_host}:443?transport=tcp"], **turn_credentials(config['turn_secret']))
            return dict(session_id=peer, offer=offer, ice_servers=[ice], metadata=metadata,
                        timings={'prepare_ms':round((ready-started)*1000, 1),
                                 'offer_ms':round((time.monotonic()-ready)*1000, 1)})

    def session(self, peer: str, owner: int) -> dict:
        row = self.sessions.get(peer)
        if not row or row['owner'] != owner:
            raise ValueError('实时连接已结束，请重新连接')
        if time.monotonic()-row['created'] > 3500:
            self._close(peer)
            raise ValueError('实时连接已到期，请重新连接')
        row['seen'] = time.monotonic()
        return row

    def signal(self, peer: str, owner: int, action: str, body=None):
        with self.lock:
            self.session(peer, owner)
            return self._request('post' if body is not None else 'get', action, peer=peer,
                                 **({'json': body} if body is not None else {}))

    def poll(self, peer: str, owner: int, *, wait_ms: int = 0, include_metadata: bool = True) -> dict:
        """Wait briefly for ICE without holding the signalling lock while sleeping.

        Startup uses a bounded long poll, so a candidate is delivered as soon as
        upstream publishes it, rather than waiting for the next one-second tick.
        Native geometry is refreshed at the normal connected cadence, not 20Hz.
        """
        deadline = time.monotonic() + max(0, min(1000, wait_ms))/1000
        while True:
            with self.lock:
                row = self.session(peer, owner)
                candidates = self._request('get', 'getIceCandidate', peer=peer)
                if candidates or time.monotonic() >= deadline:
                    result = {'candidates': candidates}
                    if not include_metadata:
                        result['timings'] = {
                            'candidate_wait_ms':round((time.monotonic()-row['created'])*1000, 1),
                            'relay_tls_ms':[item['tls_connect_ms'] for item in self.bridge_timings
                                            if item['connected_at'] >= row['created']],
                        }
                    if include_metadata:
                        result['metadata'] = window_metadata(row['window_id'])
                    return result
            time.sleep(min(.025, max(0, deadline-time.monotonic())))

    def close(self, peer: str, owner: int):
        with self.lock:
            row = self.sessions.get(peer)
            if row and row['owner'] == owner:
                self._close(peer)

    def _close(self, peer: str):
        self.sessions.pop(peer, None)
        self.idle_at = time.monotonic()
        try:
            self._request('get', 'hangup', peer=peer)
        except (requests.RequestException, ValueError):
            pass

    def _reap(self):
        while True:
            time.sleep(15)
            with self.lock:
                for peer, row in list(self.sessions.items()):
                    if time.monotonic()-row['seen'] > 90:
                        self._close(peer)
                if self.process and not self.sessions and time.monotonic()-self.idle_at > 120:
                    self.stop()

    def stop(self):
        with self.lock:
            self.sessions.clear()
            if self.process:
                if self.process.poll() is None:
                    self.process.terminate()
                    try:
                        self.process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                self.process = None
            if self.job:
                self.job.Close()
                self.job = None
            if self.loop:
                async def close_bridge():
                    self.bridge.close()
                    await self.bridge.wait_closed()
                    current = asyncio.current_task()
                    tasks = [t for t in asyncio.all_tasks() if t is not current]
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                asyncio.run_coroutine_threadsafe(close_bridge(), self.loop).result(5)
                self.loop.call_soon_threadsafe(self.loop.stop)
                self.thread.join(timeout=5)
                self.loop.close()
                self.loop = None


window_stream = WindowStreamService()
atexit.register(window_stream.stop)
