"""本机灵网节点身份、对端名录和面向对端的 HTTP 客户端。

节点目录由灵网自己维护：`node.json` 保存本机身份与接待设置，`peers.json`
保存已配对设备。宿主只读取其中的连接信息（地址和令牌），不复制、不改写。
灵网改用原生工作区后，目录快照写在 `lingnet2/host-peers.json`；这里优先读它。
"""
from __future__ import annotations

import json
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

#: 节点目录里没写时使用的基础值；只列宿主实际读取的字段。
NODE_DEFAULTS: dict[str, Any] = {
    'enabled': False,
    'display_name': '',
    'public_url': '',
    'role': 'steward',
    'role_notes': '',
    'device_role': '',
    'local_context': '',
    'responsibilities': '',
    'runtime': 'claude-code',
    'model': '',
    'permission_mode': 'bypassPermissions',
    'cwd': str(Path.home()),
    'timeout_seconds': 900,
    'notify': True,
    'inbox_dir': str(Path.home() / 'Downloads' / 'LingNet'),
    'share_files': True,
    'remote_control': False,
    'chat_retry_max': 3,
    'project_roots': [],
    'chat_retry_delay_seconds': 60,
    'port': 8790,
}

TERMINAL_STATUSES = ('completed', 'failed')
#: 网关约一分钟断开一个请求，长等待每次挂 40 秒，结束即回，接着再挂。
LONG_POLL_SECONDS = 40
#: 等待中对端持续连不上多久才放弃；对端在跑的轮次不受影响，之后可接着查。
UNREACHABLE_SECONDS = 1800
#: 断连、网关错误、对端重启中可重试；4xx 是确定的失败。
TRANSIENT_STATUSES = (502, 503, 504)
#: 对端直连，不走本机系统代理。
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class LingnetError(RuntimeError):
    """灵网侧的确定性拒绝；调用方按消息提示用户，不重试。"""


class PeerError(LingnetError):
    """对端返回确定失败或持续连不上；status 为 None 表示连不上。"""

    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


def snapshot() -> Path | None:
    """原生工作区交给宿主的节点快照；没有快照时返回 None。"""
    from backend.core.settings import get_settings

    path = get_settings().data_dir / 'lingnet2' / 'host-peers.json'
    return path if path.is_file() else None


def config_dir() -> Path:
    """旧节点目录；没有原生快照时，它就是当前生效的配置来源。"""
    from backend.core.settings import get_settings

    return get_settings().data_dir / 'lingnet'


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return default


def node(directory: Path | None = None) -> dict[str, Any]:
    """本机节点身份与接待设置；缺少身份字段时返回空值，不生成新身份。"""
    if directory is None and (path := snapshot()) is not None:
        value = _read(path, {})
        stored = value.get('node') if isinstance(value, dict) else None
    else:
        stored = _read((directory or config_dir()) / 'node.json', {})
    stored = stored if isinstance(stored, dict) else {}
    config = {**NODE_DEFAULTS, **{key: value for key, value in stored.items() if key in NODE_DEFAULTS}}
    config['node_id'], config['token'] = stored.get('node_id') or '', stored.get('token') or ''
    return config


def peers(directory: Path | None = None) -> list[dict[str, Any]]:
    if directory is None and (path := snapshot()) is not None:
        value = _read(path, {})
        value = value.get('peers') if isinstance(value, dict) else None
    else:
        value = _read((directory or config_dir()) / 'peers.json', [])
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def peer(key: str, directory: Path | None = None) -> dict[str, Any]:
    """按 id、节点 id 或名称（不区分大小写）查找对端；名称也接受唯一前缀。"""
    lowered = (key or '').strip().lower()
    entries = peers(directory)
    for entry in entries:
        if lowered in (str(entry.get('id') or '').lower(), str(entry.get('node_id') or '').lower(),
                       str(entry.get('name') or '').lower()):
            return entry
    matches = [entry for entry in entries if lowered and str(entry.get('name') or '').lower().startswith(lowered)]
    if len(matches) == 1:
        return matches[0]
    raise LookupError(f'未连接的设备：{key}')


def transient(exc: PeerError) -> bool:
    """连接失败和网关错误可以重试；4xx 是确定的失败。"""
    return exc.status is None or exc.status in TRANSIENT_STATUSES


class PeerClient:
    """对端 HTTP 客户端。

    retry_seconds：临时错误的重试总时长（默认 30 秒，跨设备任务用 300），
    退避 1、2、4…最多 30 秒一次。只读请求和带 request_id 的新建轮次会重试；
    新建轮次重发时对端按 request_id 返回已建的那一轮，不会重复执行。
    """

    def __init__(self, url: str, token: str, *, timeout: float = 30, retry_seconds: float = 30):
        self.url = url.rstrip('/')
        self.token = token
        self.timeout = timeout
        self.retry_seconds = retry_seconds

    def _send(self, method: str, path: str, data: bytes | None, content_type: str,
              params: dict[str, Any] | None, timeout: float | None) -> bytes:
        url = f'{self.url}{path}'
        if params:
            url += '?' + urllib.parse.urlencode(params)
        # 两个头都带：灵网认 Bearer，旧实现认 X-Device-Token。
        headers = {'Authorization': f'Bearer {self.token}', 'X-Device-Token': self.token,
                   'Content-Type': content_type, 'Accept': 'application/json, application/octet-stream'}
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with DIRECT.open(request, timeout=timeout or self.timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode('utf-8', 'replace')
            try:
                detail = json.loads(detail).get('detail', detail)
            except (json.JSONDecodeError, AttributeError):
                pass
            raise PeerError(f'HTTP {exc.code}：{str(detail)[:300]}', status=exc.code) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise PeerError(f'无法连接 {self.url}：{getattr(exc, "reason", exc)}') from exc

    def request(self, method: str, path: str, body: Any = None, params: dict[str, Any] | None = None,
                timeout: float | None = None, retry: bool | None = None) -> Any:
        """retry 默认只对 GET 打开；非幂等的写请求要调用方确认可以重发（如带 request_id）才传 True。"""
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        deadline = time.monotonic() + (self.retry_seconds if (method == 'GET' if retry is None else retry) else 0)
        delay = 1.0
        while True:
            try:
                return json.loads(self._send(method, path, data, 'application/json', params, timeout) or b'null')
            except PeerError as exc:
                if exc.status is not None and exc.status not in TRANSIENT_STATUSES:
                    raise
                if time.monotonic() + delay > deadline:
                    raise
            time.sleep(delay)
            delay = min(delay * 2, 30)

    def raw(self, method: str, path: str, data: bytes | None = None, params: dict[str, Any] | None = None,
            timeout: float | None = None) -> bytes:
        """二进制传输；只有幂等的 GET 会重试临时网络错误。"""
        deadline = time.monotonic() + (self.retry_seconds if method == 'GET' else 0)
        delay = 1.0
        while True:
            try:
                return self._send(method, path, data, 'application/octet-stream', params, timeout)
            except PeerError as exc:
                if method != 'GET' or (exc.status is not None and exc.status not in TRANSIENT_STATUSES):
                    raise
                if time.monotonic() + delay > deadline:
                    raise
            time.sleep(delay)
            delay = min(delay * 2, 30)

    def manifest(self) -> dict[str, Any]:
        return self.request('GET', '/manifest')

    def wait_packed_file(self, path: str, *, timeout: float = 3600, interval: float = 30) -> dict[str, Any]:
        """等待对端目录导出完成：只认带结束记录的稳定 ZIP，不传文件内容。"""
        deadline = time.monotonic() + timeout
        while True:
            info = self.request('GET', '/files/stat', params={'path': path})
            if info['is_dir']:
                raise PeerError('导出路径必须是 ZIP 文件', status=400)
            size = info['size']
            if size >= 22:
                try:
                    tail = self.raw('GET', '/files/read', params={
                        'path': info['path'], 'offset': max(0, size - 65557), 'length': min(size, 65557)})
                except PeerError as exc:
                    if exc.status is not None and exc.status not in TRANSIENT_STATUSES:
                        raise
                    tail = b''  # 页脚读取抖动不能放弃仍在进行的导出
                end = tail.rfind(b'PK\x05\x06')
                if end >= 0 and len(tail) - end >= 22:
                    comment = struct.unpack_from('<H', tail, end + 20)[0]
                    if end + 22 + comment == len(tail):
                        return info
            if time.monotonic() >= deadline:
                raise PeerError('等待目录导出完成超时；保留源文件，稍后可继续')
            time.sleep(min(interval, max(0, deadline - time.monotonic())))

    def list_sessions(self, limit: int = 30) -> list[dict[str, Any]]:
        return self.request('GET', '/sessions', params={'limit': limit}).get('items', [])

    def get_session(self, session_id: str) -> dict[str, Any]:
        return self.request('GET', f'/sessions/{session_id}')

    def get_turn(self, turn_id: str, wait: float = 0) -> dict[str, Any]:
        """wait>0：对端挂到轮次结束或 wait 秒再回（旧对端忽略该参数、立即返回）。"""
        if wait <= 0:
            return self.request('GET', f'/turns/{turn_id}')
        return self.request('GET', f'/turns/{turn_id}', params={'wait': int(wait)}, timeout=wait + 30)

    def cancel_turn(self, turn_id: str) -> dict[str, Any]:
        return self.request('POST', f'/turns/{turn_id}/cancel')

    def send(self, body: dict[str, Any], session_id: str | None = None) -> dict[str, Any]:
        """新建会话或在已有会话追加一轮，返回这一轮。"""
        if any(body.get(key) is not None for key in ('runtime', 'model')):
            if 'runtime_selection' not in self.manifest().get('capabilities', []):
                raise PeerError('对端尚不支持单次运行时/模型选择，请先升级；未发送任务，不会退回默认运行时')
        body = {**body, 'context': {'request_id': uuid.uuid4().hex, **(body.get('context') or {})}}
        if session_id:
            return self.request('POST', f'/sessions/{session_id}/turns', body, retry=True)
        return self.request('POST', '/sessions', body, retry=True)['turns'][0]

    def wait(self, turn: dict[str, Any], *, timeout: float | None = None, interval: float = 3) -> dict[str, Any]:
        """等到这一轮结束：一次次长等待接起来；对端重启后自动续跑。"""
        deadline = None if timeout is None else time.monotonic() + timeout
        reached = time.monotonic()
        while turn.get('status') not in TERMINAL_STATUSES and (deadline is None or time.monotonic() < deadline):
            started = time.monotonic()
            hold = LONG_POLL_SECONDS if deadline is None else min(LONG_POLL_SECONDS, max(1, deadline - started))
            try:
                turn = self.get_turn(turn['id'], wait=hold)
                reached = time.monotonic()
            except PeerError as exc:
                if (exc.status is not None and exc.status not in TRANSIENT_STATUSES) or \
                        time.monotonic() - reached > UNREACHABLE_SECONDS:
                    raise
            if turn.get('status') not in TERMINAL_STATUSES and time.monotonic() - started < interval:
                time.sleep(interval)
        return turn
