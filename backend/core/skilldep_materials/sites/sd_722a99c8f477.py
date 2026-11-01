"""巨量广告规则中心续采（sd-722a99c8f477）：补 362 篇内嵌飞书文档正文。

首轮 ``dl_sd-722a99c8f477.py`` 已取目录树和 481 篇 ``knowledge/detail`` 接口 JSON；
``contentType=OT`` 的 95 篇正文可直接从 delta JSON 还原，另 24 篇飞书文档的 ``content``
也已有 delta（合计 119 篇可直接取正文）。其余 362 篇 ``feishu_docx_new`` /
``feishu_docx_new_import`` 的 ``content`` 为空，正文由页面内嵌飞书文档组件渲染。

无头浏览器只出导航，是因为站点给的 ``feishuDocxComponent.url`` 是内容页地址，飞书
``h5-jssdk/signature/verify`` 只接受 ``https://support.oceanengine.com/``（带结尾斜杠）。
本适配器对每篇文档：

1. 重新取 ``knowledge/detail`` 拿当前签名（首轮 JSON 里的签名已过期）；
2. 用 ``url=https://support.oceanengine.com/`` 调飞书 signature/verify 换 ``jssdk_session``；
3. 取飞书文档平台公钥，按页面 SDK 的格式（RSA-OAEP-SHA256 + keyMeta 信封）加密 session；
4. 直接打开飞书文档 iframe 地址，按 ``data-block-id`` 逐块收集（文档是虚拟列表，
   滚动时挂载/卸载，必须边滚边收块），按块号拼成全文后落盘。

请求间隔沿用首轮 15–25 秒；试跑环境变量下只发预算内请求、写试跑目录、不登记。
403/412/429 或限流文案立即 ``site_guard.trip`` 并停；验证码停且不绕过；登录/付费页
以非零退出。单素材 20GB 上限，超出时登记 partial 并在 scope.note 写余量。

``uv run python -m backend.core.skilldep_materials.sites.sd_722a99c8f477 [--max-bytes N]``
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import html as html_lib
import json
import os
import random
import re
import struct
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from ..acquire import register_and_verify
from ..codehub import CodeHubSkillDep
from ..page_set import CAPTCHA_TEXTS
from ..progress import bytes_on_disk, report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-722a99c8f477'
SOURCE_URL = 'https://support.oceanengine.com/support/content/6503488514?graphId=514&mappingType=1&spaceId=171'
OUT = Path(r'F:/data/m2610skilldep/市场营销/跨二级通用/巨量广告规则中心_sd-722a99c8f477/originals/sd-722a99c8f477')
API = 'https://support.oceanengine.com/support/backend'
GRAPH_ID = 514
SPACE_ID = 171
GAP = (15.0, 25.0)
TRIAL_GAP = (1.0, 2.0)
MAX_BYTES = 20 * 1024 ** 3
# 飞书 h5-jssdk 只接受站点 origin（带结尾斜杠），不接受内容页完整地址。
JSSDK_URL = 'https://support.oceanengine.com/'
VERIFY_URL = 'https://open.feishu.cn/open-apis/h5-jssdk/signature/verify'
PUBKEY_URL = 'https://internal-api-space.feishu.cn/space/api/platform/asymmetric_encryption/public_key'
DOCX_URL = 'https://bytedance.larkoffice.com/docx/'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')
RATE_TEXTS = ('访问过于频繁', '请求过于频繁', '操作过于频繁', '限制访问', '请求频率过高')
LOGIN_TEXTS = ('文档权限校验失败', '请先登录', '登录后查看', '立即登录', '付费阅读', '购买后查看')
UI_NOISE = ('检测到当前浏览器关闭了本地网络访问权限', '查看开启教程', '当前内容暂时无法查看',
            '画板加载失败', '空白画板')
SMALL_BODY = 200

def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def log(*args: Any) -> None:
    print(datetime.now().strftime('%m-%d %H:%M:%S'), *args, flush=True)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.part')
    tmp.write_bytes(data)
    os.replace(tmp, path)


def load_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


class StopRun(RuntimeError):
    def __init__(self, message: str, code: int = 1, throttle: bool = False):
        super().__init__(message)
        self.code = code
        self.throttle = throttle


class DocError(RuntimeError):
    """One document could not be fetched; keep going with the rest."""


class TrialLimit(RuntimeError):
    pass


class Budget:
    def __init__(self, limit: int | None):
        self.limit = limit
        self.used = 0

    def take(self, what: str) -> None:
        if self.limit is not None and self.used >= self.limit:
            raise TrialLimit(f'试跑请求上限 {self.limit} 已用尽（{what}）')
        self.used += 1


class Client:
    """Serial HTTP client: per-request gap, request budget, throttle trip, breaker check."""

    def __init__(self, hub, gap: tuple[float, float], budget: Budget, trial: bool):
        self.hub = hub
        self.gap = gap
        self.budget = budget
        self.trial = trial
        self.last = 0.0
        self.s = requests.Session()
        self.s.trust_env = False
        self.s.headers.update({'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9',
                               'Referer': SOURCE_URL, 'Accept': 'application/json, text/plain, */*'})

    def wait_gap(self) -> None:
        if self.last:
            delay = random.uniform(*self.gap) - (time.monotonic() - self.last)
            if delay > 0:
                time.sleep(delay)
        self.last = time.monotonic()

    def _check(self, url: str, response: requests.Response, *, expect_body: bool = False) -> bytes:
        body = response.content
        reason = throttle_reason(response.status_code, body[:65536], expect_body=expect_body)
        ctype = (response.headers.get('Content-Type') or '').lower()
        if reason and reason.startswith('正文含') and (len(body) > 20000 or 'json' in ctype or 'markdown' in ctype):
            # A rules document (or its detail JSON) may quote “限制访问/请求过于频繁”;
            # only a short throttle page is a real block (same rule as the first round).
            log('throttle text in long body ignored', reason, len(body), url)
            reason = None
        if reason:
            if self.hub is not None:
                res = trip(self.hub, url, reason)
                log('TRIP', reason, url, res)
            raise StopRun(f'限流（{reason}）：{url}', 2, throttle=True)
        if response.status_code in (401, 402, 407):
            raise StopRun(f'需要登录/付费（HTTP {response.status_code}）：{url}', 3)
        if response.status_code >= 500:
            raise DocError(f'HTTP {response.status_code}：{url}')
        if response.status_code >= 400:
            raise DocError(f'HTTP {response.status_code}：{url}')
        return body

    def get(self, url: str, *, headers: dict[str, str] | None = None, params: dict[str, Any] | None = None,
            expect_body: bool = False) -> requests.Response:
        if self.hub is not None:
            assert_open(self.hub, url)
        self.wait_gap()
        self.budget.take(f'GET {url[:120]}')
        try:
            response = self.s.get(url, headers=headers, params=params, timeout=60)
        except requests.RequestException as exc:
            raise DocError(f'{type(exc).__name__}: {exc}'[:300]) from exc
        self._check(url, response, expect_body=expect_body)
        return response

    def post(self, url: str, payload: dict[str, Any], *, headers: dict[str, str] | None = None,
             expect_body: bool = False) -> requests.Response:
        if self.hub is not None:
            assert_open(self.hub, url)
        self.wait_gap()
        self.budget.take(f'POST {url[:120]}')
        try:
            response = self.s.post(url, json=payload, headers=headers, timeout=60)
        except requests.RequestException as exc:
            raise DocError(f'{type(exc).__name__}: {exc}'[:300]) from exc
        self._check(url, response, expect_body=expect_body)
        return response


# -- delta / detail ---------------------------------------------------------

def _collect_inserts(obj: Any, parts: list[str]) -> None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key == 'insert' and isinstance(value, str):
                parts.append(value)
            else:
                _collect_inserts(value, parts)
    elif isinstance(obj, list):
        for value in obj:
            _collect_inserts(value, parts)


def delta_text(content: str | None) -> str:
    """Plain text from an OT/Feishu delta JSON string (falls back to tag stripping)."""
    if not content:
        return ''
    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        return re.sub(r'<[^>]+>', ' ', str(content))
    parts: list[str] = []
    _collect_inserts(data, parts)
    text = ''.join(parts)
    if not text.strip():
        text = re.sub(r'<[^>]+>', ' ', str(content))
    return text


def clean_text(text: str) -> str:
    text = text.replace('\u200b', '').replace('\xa0', ' ')
    text = re.sub(r'\r\n?', '\n', text)
    drop = {'回到源文档', '复制版本链接'}
    lines: list[str] = []
    blank = 0
    previous = ''
    for raw in text.split('\n'):
        line = raw.rstrip()
        stripped = line.strip()
        if stripped in drop or any(noise in stripped for noise in UI_NOISE):
            continue
        # Feishu tables sometimes render each cell twice (hidden + visible copy);
        # collapse adjacent identical non-empty lines.
        if stripped and stripped == previous:
            continue
        if stripped:
            previous = stripped
        if stripped:
            lines.append(line)
            blank = 0
        elif blank < 1:
            lines.append('')
            blank += 1
    return '\n'.join(lines).strip()


def detail_url(kid: str) -> str:
    return API + '/content/knowledge/detail?' + urlencode(
        {'knowledgeId': kid, 'graphId': GRAPH_ID, 'spaceId': SPACE_ID})


def article_url(kid: str) -> str:
    return f'https://support.oceanengine.com/support/content/{kid}?graphId={GRAPH_ID}&mappingType=2&spaceId={SPACE_ID}'


def load_detail(out: Path, kid: str) -> dict[str, Any] | None:
    raw = load_json(out / 'files' / 'docs' / f'{kid}.json')
    if not isinstance(raw, dict):
        return None
    data = raw.get('data')
    return data if isinstance(data, dict) else None


def detail_text(detail: dict[str, Any] | None) -> str:
    if not detail:
        return ''
    return clean_text(delta_text(detail.get('content') or detail.get('larkContent') or ''))


def has_rendered(out: Path, manifest: dict[str, Any], kid: str) -> bool:
    for key in (f'feishu:{kid}', f'render:{kid}'):
        entry = manifest.get('files', {}).get(key)
        if not entry:
            continue
        # The first round's render entries are 56-char navigation snippets with no
        # feishu: entry; only our own structured entry may be a short document.
        threshold = 20 if key.startswith('feishu:') else SMALL_BODY
        if int(entry.get('body_chars') or 0) < threshold:
            continue
        path = out / entry['path']
        if path.is_file() and path.stat().st_size == int(entry.get('size_bytes', -1)):
            return True
    return False


def manifest_save(out: Path, manifest: dict[str, Any]) -> None:
    files = manifest.get('files', {})
    manifest.update(file_count=len(files),
                    payload_bytes=sum(int(e.get('size_bytes') or 0) + int(e.get('text_bytes') or 0)
                                      for e in files.values()),
                    updated_at=now())
    path = out / 'manifest.json'
    write_atomic(path, json.dumps(manifest, ensure_ascii=False, indent=1).encode('utf-8'))


# -- signature / RSA --------------------------------------------------------

def make_session(client: Client, detail: dict[str, Any]) -> str:
    component = detail.get('feishuDocxComponent') or {}
    if not component.get('signature'):
        raise DocError('detail 中没有 feishuDocxComponent.signature')
    payload = {
        'open_id': '',
        'signature': component.get('signature'),
        'app_id': component.get('appId'),
        'timestamp': str(component.get('timestamp') or ''),
        'nonce_str': component.get('nonceStr'),
        # The backend signs whatever URL it returns here; it rotates between the
        # content page and the origin, so never substitute a different one.
        'url': component.get('url') or JSSDK_URL,
        'js_api_list': ['DocsComponent'],
        'tenant_key': '',
    }
    response = client.post(VERIFY_URL, payload, expect_body=True)
    try:
        body = response.json()
    except ValueError as exc:
        raise DocError(f'飞书验签返回非 JSON：{response.text[:120]}') from exc
    if body.get('code') != 0:
        raise DocError(f'飞书验签失败：code={body.get("code")} {body.get("msg")}')
    data = body.get('data') or {}
    session = data.get('jssdk_session')
    if not session:
        raise DocError('飞书验签未返回 jssdk_session')
    return str(session)


def get_public_key(client: Client, session: str, cache: dict[str, str]) -> tuple[str, str]:
    if cache.get('public_key') and cache.get('key_meta'):
        return cache['public_key'], cache['key_meta']
    response = client.get(PUBKEY_URL, params={'biz_type': 'creation_open_doc'},
                          headers={'JsSDK-Session': session}, expect_body=True)
    try:
        body = response.json()
    except ValueError as exc:
        raise DocError(f'飞书公钥返回非 JSON：{response.text[:120]}') from exc
    data = body.get('data') or {}
    if body.get('code') != 0 or not data.get('public_key') or not data.get('key_meta'):
        raise DocError(f'飞书公钥不可用：code={body.get("code")} {body.get("msg")}')
    cache['public_key'] = data['public_key']
    cache['key_meta'] = data['key_meta']
    return cache['public_key'], cache['key_meta']


def encrypt_session(session: str, public_key_b64: str, key_meta_b64: str) -> str:
    public_key = serialization.load_der_public_key(base64.b64decode(public_key_b64))
    key_meta = base64.b64decode(key_meta_b64)
    text = json.dumps({'session': session, 'timestamp': int(time.time())}, separators=(',', ':')).encode('utf-8')
    encrypted = public_key.encrypt(text, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                                      algorithm=hashes.SHA256(), label=None))
    envelope = bytes([0]) + bytes([len(key_meta)]) + key_meta + struct.pack('>I', len(encrypted)) + encrypted
    return base64.b64encode(envelope).decode('ascii')


def public_docx_url(detail: dict[str, Any]) -> str:
    """Credential-free document URL for logs and manifests (no jssdk session)."""
    token = detail.get('feishuDocxToken')
    version = detail.get('feishuDocxVersion')
    if not token:
        return ''
    return DOCX_URL + str(token) + (f'?edition_id={version}' if version else '')


def build_docx_url(detail: dict[str, Any], session: str, public_key: str, key_meta: str) -> str:
    component = detail.get('feishuDocxComponent') or {}
    token = detail.get('feishuDocxToken')
    version = detail.get('feishuDocxVersion')
    if not token or not version or not component.get('appId'):
        raise DocError('detail 缺少 feishuDocxToken/feishuDocxVersion/feishuDocxComponent.appId')
    query = {
        'edition_id': version,
        'opendoc': '1',
        'opendocVersion': '0.0.3',
        'hideTemplate': 'true',
        'onboarding': '0',
        'theme': 'light',
        'shwm': 'true',
        'lang': 'zh',
        'feature_config': json.dumps({'CONTENT': {'readonly': True, 'titleVisible': False}},
                                     separators=(',', ':')),
        'auth_config': json.dumps({'appId': component['appId']}, separators=(',', ':')),
        'mount_start_time': str(int(time.time() * 1000)),
        'encrypt_jssdk_session': encrypt_session(session, public_key, key_meta),
    }
    return DOCX_URL + token + '?' + urlencode(query)


# -- browser / blocks -------------------------------------------------------

BLOCK_JS = r"""
const root = document.querySelector('.docx-page-block[data-block-id]') || document.querySelector('[data-block-id="1"]');
const container = document.querySelector('.bear-web-x-container');
if (!root) return JSON.stringify({ok: false, blocks: [], top: 0, height: 0, client: 0});
const out = [];
for (const el of root.querySelectorAll('[data-block-id]')) {
  let p = el.parentElement, top = false;
  while (p) { if (p === root) { top = true; break; } p = p.parentElement; }
  if (!top) continue;
  out.push([el.getAttribute('data-block-id'), el.innerText || '']);
}
return JSON.stringify({
  ok: true,
  blocks: out,
  top: container ? container.scrollTop : 0,
  height: container ? container.scrollHeight : 0,
  client: container ? container.clientHeight : 0,
});
"""


def _new_page():
    from DrissionPage import ChromiumOptions, ChromiumPage
    options = ChromiumOptions().headless(True).auto_port(True)
    options.set_argument('--no-sandbox')
    options.set_argument('--window-size=1280,960')
    options.set_argument('--lang=zh-CN')
    return ChromiumPage(options)


def _page_text(page) -> str:
    try:
        return page.run_js('return (document.body && document.body.innerText) || ""') or ''
    except Exception:  # noqa: BLE001
        return ''


def render_docx(client: Client, page, docx_url: str, public_url: str, label: str, *, trial: bool) -> tuple[str, int]:
    if client.hub is not None:
        assert_open(client.hub, public_url or docx_url)
    client.wait_gap()
    client.budget.take(f'GET 飞书文档 {label}')
    try:
        page.get(docx_url, timeout=90)
    except Exception as exc:  # noqa: BLE001
        message = f'{type(exc).__name__}: {exc}'.replace(docx_url, public_url or '<docx-url>')
        raise DocError(f'飞书文档页打开失败：{message}'[:300]) from None

    # The auth/redirect is observable in the final URL.
    try:
        final_url = page.url or ''
    except Exception:  # noqa: BLE001
        final_url = ''
    if 'accounts.feishu.cn' in final_url or '/login' in final_url:
        raise StopRun(f'飞书文档要求登录：{label}', 3)

    def has_root() -> bool:
        try:
            return bool(page.run_js(
                'return !!document.querySelector(".docx-page-block[data-block-id], [data-block-id=\\"1\\"]")'
            ))
        except Exception:  # noqa: BLE001
            return False

    body = ''
    root_ready = False
    for _ in range(14):
        time.sleep(1.2)
        body = _page_text(page)
        if has_root():
            root_ready = True
            break
    low = body.lower()
    if not root_ready:
        if any(t.lower() in low for t in CAPTCHA_TEXTS):
            raise StopRun('飞书文档页出现验证码，停止且不绕过', 3)
        if any(t in body for t in RATE_TEXTS):
            if client.hub is not None:
                log('TRIP', '限流文案', label,
                    trip(client.hub, public_url or DOCX_URL, '正文含限流文案'))
            raise StopRun(f'飞书文档页限流：{label}', 2, throttle=True)
        if any(t in body for t in LOGIN_TEXTS):
            raise StopRun(f'飞书文档页需要登录/权限：{label}', 3)
        raise DocError(f'飞书文档页未出现正文块（正文 {len(body)} 字）')

    blocks: dict[str, str] = {}
    stable = 0
    for step in range(320):
        try:
            data = json.loads(page.run_js(BLOCK_JS) or '{}')
        except Exception as exc:  # noqa: BLE001
            raise DocError(f'读取飞书文档块失败：{type(exc).__name__}: {exc}'[:300]) from exc
        if not data.get('ok'):
            # Give the viewer more time on the first few polls.
            if step < 10:
                time.sleep(0.8)
                continue
            raise DocError('飞书文档页未出现正文块')
        for bid, text in data.get('blocks') or []:
            bid = str(bid)
            text = text or ''
            if not text.strip():
                continue
            if len(text) > len(blocks.get(bid, '')):
                blocks[bid] = text
        at_bottom = data['top'] >= data['height'] - data['client'] - 5
        if at_bottom:
            stable += 1
            if stable >= 5:
                break
        else:
            stable = 0
        try:
            page.run_js(
                'const e=document.querySelector(".bear-web-x-container");'
                'if(e) e.scrollTop=Math.min(e.scrollHeight,e.scrollTop+Math.max(240,Math.floor(e.clientHeight*0.7)));'
            )
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.22 if not trial else 0.16)

    if not blocks:
        raise DocError(f'飞书文档没有可读块（正文 {len(body)} 字）')
    keys = sorted(blocks, key=lambda x: (0, int(x)) if x.isdigit() else (1, x))
    text = clean_text('\n'.join(blocks[k] for k in keys))
    if len(text) < 20:
        raise DocError(f'飞书文档正文过短（{len(text)} 字）：{text[:80]!r}')
    return text, len(blocks)


# -- output / registration --------------------------------------------------

def write_doc(assets: Path, prefix: str, manifest: dict[str, Any], kid: str, title: str, text: str,
              detail: dict[str, Any], *, rendered: bool, blocks: int = 0) -> None:
    files = manifest.setdefault('files', {})
    txt_local = f'feishu/{kid}.txt'
    json_local = f'feishu/{kid}.json'
    html_local = f'rendered/{kid}.html'
    txt_rel = prefix + txt_local
    json_rel = prefix + json_local
    html_rel = prefix + html_local
    public_url = public_docx_url(detail) or article_url(kid)
    article = article_url(kid)
    txt = f'标题：{title}\n原文：{article}\n文档：{public_url}\n\n{text}\n'.encode('utf-8')
    record = {
        'material_id': MATERIAL_ID,
        'knowledge_id': kid,
        'title': title,
        'source_url': SOURCE_URL,
        'article_url': article,
        'docx_url': public_url,
        'content_type': detail.get('contentType'),
        'feishu_docx_token': detail.get('feishuDocxToken'),
        'feishu_docx_version': detail.get('feishuDocxVersion'),
        'rendered': rendered,
        'body_chars': len(text),
        'blocks': blocks,
        'fetched_at': now(),
        'text': text,
    }
    payload = json.dumps(record, ensure_ascii=False, indent=1).encode('utf-8')
    lines = ''.join(f'<p>{html_lib.escape(line)}</p>\n' for line in text.splitlines() if line.strip())
    html = ('<!DOCTYPE html><html><head><meta charset="utf-8">'
            f'<title>{html_lib.escape(title)}</title></head><body>'
            f'<h1>{html_lib.escape(title)}</h1>\n{lines}</body></html>').encode('utf-8')
    write_atomic(assets / txt_local, txt)
    write_atomic(assets / json_local, payload)
    write_atomic(assets / html_local, html)
    files[f'feishu:{kid}'] = {
        'path': json_rel, 'source_url': article, 'docx_url': public_url, 'size_bytes': len(payload),
        'sha256': sha256_bytes(payload), 'content_type': 'application/json', 'fetched_at': now(),
        'title': title, 'body_chars': len(text), 'blocks': blocks, 'rendered': rendered,
        'text_path': txt_rel, 'text_bytes': len(txt), 'html_path': html_rel,
    }
    files[f'render:{kid}'] = {
        'path': html_rel, 'source_url': article, 'docx_url': public_url, 'size_bytes': len(html),
        'sha256': sha256_bytes(html), 'content_type': 'text/html', 'fetched_at': now(),
        'title': title, 'body_chars': len(text), 'rendered': True, 'text_path': txt_rel,
    }


def tree_names(out: Path) -> dict[str, str]:
    raw = load_json(out / 'files' / 'tree.json')
    names: dict[str, str] = {}

    def walk(nodes: Any) -> None:
        if isinstance(nodes, dict):
            nodes = [nodes]
        if not isinstance(nodes, list):
            return
        for node in nodes:
            if not isinstance(node, dict):
                continue
            name = node.get('mappingName') or node.get('title') or ''
            if str(node.get('mappingType')) == '2' and node.get('mappingId') is not None:
                names[str(node['mappingId'])] = str(name)
            walk(node.get('subTreeNodes') or node.get('children') or [])

    if isinstance(raw, dict):
        walk(raw.get('data'))
    return names


def fetch_detail(client: Client, out: Path, manifest: dict[str, Any], kid: str, *,
                 save_missing: bool = True) -> dict[str, Any]:
    url = detail_url(kid)
    response = client.get(url, expect_body=True)
    try:
        body = response.json()
    except ValueError as exc:
        raise DocError(f'详情接口非 JSON：{response.text[:120]}') from exc
    if body.get('code') not in (0, 1, None):
        msg = f"{body.get('code')} {body.get('msg') or body.get('message')}"
        if any(t in str(msg) for t in ('登录', '权限', '验证码', '限制', '频率')):
            raise StopRun(f'详情接口拒绝：{msg}', 3)
        raise DocError(f'详情接口失败：{msg}')
    data = body.get('data')
    if not isinstance(data, dict):
        raise DocError('详情接口没有 data')
    if not (out / 'files' / 'docs' / f'{kid}.json').is_file() and save_missing:
        raw = response.content
        rel = f'files/docs/{kid}.json'
        write_atomic(out / rel, raw)
        manifest.setdefault('files', {})[url] = {
            'path': rel, 'source_url': url, 'size_bytes': len(raw), 'sha256': sha256_bytes(raw),
            'content_type': response.headers.get('Content-Type', ''), 'fetched_at': now(),
        }
    return data


def note_scope(total: int, done: int, missing: list[str], size: int, max_bytes: int, extra: str = '') -> str:
    note = (f'规则中心 {total} 篇；首轮可直接取正文 119 篇，本轮续采内嵌飞书文档正文；'
            f'当前有正文 {done}/{total} 篇')
    if missing:
        note += f'；仍缺 {len(missing)} 篇：' + '、'.join(missing[:30])
        if len(missing) > 30:
            note += f' 等（明细见本地 manifest/state）'
    note += f'；本地已取 {size} 字节；单素材 20GB 上限余量 {max(0, max_bytes - size)} 字节'
    if extra:
        note += f'；{extra}'
    return note[:2000]


def register(hub, out: Path, manifest: dict[str, Any], done: int, total: int, missing: list[str],
             max_bytes: int, extra: str = '', *, partial: bool = False) -> dict[str, Any]:
    manifest_save(out, manifest)
    size = bytes_on_disk(out)
    note = note_scope(total, done, missing, size, max_bytes, extra)
    status = 'partial' if missing or partial else 'downloaded'
    rec = {
        'device_id': hub.device_id, 'device_name': hub.device_name,
        'status': status, 'availability': 'windows_local', 'source_url': SOURCE_URL,
        'path': out.as_posix(), 'size_bytes': size,
        'manifest_path': (out / 'manifest.json').as_posix(),
        'manifest_sha256': sha256_bytes((out / 'manifest.json').read_bytes()),
        'finished_at': now(),
        'scope': {'items': done, 'note': note},
    }
    res = register_and_verify(hub, MATERIAL_ID, rec)
    log('REGISTER', MATERIAL_ID, status, res.get('registered'), res.get('register_error'))
    return res


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.sd_722a99c8f477')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES)
    parser.add_argument('--out', type=Path, default=None, help='覆盖正式输出目录（调试用）')
    args = parser.parse_args(argv)

    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial_n = os.environ.get('SKILLDEP_RESUME_TRIAL')
    trial = bool(trial_dir)
    budget_limit: int | None = None
    if trial:
        try:
            budget_limit = int(trial_n) if trial_n is not None else 20
        except ValueError:
            budget_limit = 20
        out = Path(trial_dir)
        gap = TRIAL_GAP
    else:
        out = Path(args.out) if args.out else OUT
        gap = GAP
    out.mkdir(parents=True, exist_ok=True)
    # The trial directory is scanned recursively by the queue; keep its files directly
    # under it. The formal layout keeps the first round's ``files/`` subdirectory.
    assets = out if trial else out / 'files'
    prefix = '' if trial else 'files/'

    source = load_json(out / 'manifest.json', None) if not trial else load_json(OUT / 'manifest.json', None)
    if not isinstance(source, dict):
        source = {'material_id': MATERIAL_ID, 'files': {}, 'docs': {}}
    if trial:
        manifest = {'material_id': MATERIAL_ID, 'files': {}, 'docs': source.get('docs') or {}, 'trial': True}
    else:
        manifest = source
        manifest.setdefault('files', {})
    docs = manifest.get('docs') or {}
    if not docs:
        print('目录树 docs 为空，无法续采', file=sys.stderr)
        return 1
    names = tree_names(OUT)

    budget = Budget(budget_limit)
    hub = None
    if not trial:
        hub = CodeHubSkillDep()
        try:
            assert_open(hub, SOURCE_URL)
        except SiteBlocked as exc:
            log('REFUSED', exc)
            return 2
        try:
            report_downloading(hub, MATERIAL_ID, OUT, bytes_on_disk(OUT), source_url=SOURCE_URL)
        except Exception as exc:  # noqa: BLE001
            log('progress report failed', exc)

    client = Client(hub, gap, budget, trial)
    max_bytes = int(args.max_bytes)
    total = len(docs)
    rendered_now = 0
    attempted = 0
    gaps: list[str] = []
    page = None
    pubkey_cache: dict[str, str] = {}
    stopped = ''
    code = 0

    def done_count() -> int:
        count = 0
        for kid in docs:
            if detail_text(load_detail(OUT, kid)):
                count += 1
            elif has_rendered(out, manifest, kid):
                count += 1
        return count

    plan: list[str] = []
    for kid in docs:
        if has_rendered(out, manifest, kid):
            continue
        detail = load_detail(OUT, kid)
        if detail_text(detail):
            continue
        plan.append(kid)
    log('resume plan', len(plan), 'of', total, 'docs; trial', trial, 'budget', budget_limit)

    try:
        for index, kid in enumerate(plan, 1):
            if bytes_on_disk(out) >= max_bytes:
                stopped = f'达到单素材上限 {max_bytes} 字节'
                code = 0
                break
            attempted += 1
            title = names.get(kid) or (docs.get(kid) or '').split('/')[-1] or kid
            try:
                detail = load_detail(OUT, kid)
                text = detail_text(detail)
                if not text:
                    detail = fetch_detail(client, out, manifest, kid, save_missing=(not trial))
                    title = str(detail.get('name') or title)
                    text = detail_text(detail)
                if text and (len(text) >= SMALL_BODY or not detail.get('feishuDocxToken')):
                    write_doc(assets, prefix, manifest, kid, title, text, detail, rendered=False)
                    manifest_save(out, manifest)
                    log(f'[{index}/{len(plan)}] {kid} text from delta {len(text)} chars')
                    continue
                # Feishu doc: fresh signature -> session -> public key -> iframe -> blocks.
                session = ''
                last_exc: Exception | None = None
                for attempt in range(2):
                    try:
                        session = make_session(client, detail)
                        break
                    except DocError as exc:
                        last_exc = exc
                        log('session retry', kid, exc)
                        detail = fetch_detail(client, out, manifest, kid, save_missing=(not trial))
                        title = str(detail.get('name') or title)
                        text = detail_text(detail)
                        if text and (len(text) >= SMALL_BODY or not detail.get('feishuDocxToken')):
                            break
                if text and (len(text) >= SMALL_BODY or not detail.get('feishuDocxToken')):
                    write_doc(assets, prefix, manifest, kid, title, text, detail, rendered=False)
                    manifest_save(out, manifest)
                    log(f'[{index}/{len(plan)}] {kid} text from delta {len(text)} chars')
                    continue
                if not session:
                    raise last_exc or DocError('无法获取飞书会话')
                public_key, key_meta = get_public_key(client, session, pubkey_cache)
                docx_url = build_docx_url(detail, session, public_key, key_meta)
                public_url = public_docx_url(detail)
                if page is None:
                    page = _new_page()
                try:
                    body, blocks = render_docx(client, page, docx_url, public_url, kid, trial=trial)
                except DocError:
                    # A crashed renderer is restartable; retry the same document once.
                    try:
                        page.quit()
                    except Exception:  # noqa: BLE001
                        pass
                    page = _new_page()
                    body, blocks = render_docx(client, page, docx_url, public_url, kid, trial=trial)
                if title and not body.lstrip().startswith(title):
                    body = title + '\n' + body
                write_doc(assets, prefix, manifest, kid, title, body, detail,
                          rendered=True, blocks=blocks)
                manifest_save(out, manifest)
                rendered_now += 1
                log(f'[{index}/{len(plan)}] {kid} {title} blocks={blocks} text={len(body)}')
            except TrialLimit as exc:
                stopped = str(exc)
                log('TRIAL LIMIT', exc)
                break
            except StopRun:
                raise
            except Exception as exc:  # noqa: BLE001
                gaps.append(f'{kid} {title}（{type(exc).__name__}: {exc}）')
                log(f'GAP {kid} {title}: {type(exc).__name__}: {exc}')
                if os.environ.get('SKILLDEP_RESUME_DEBUG'):
                    traceback.print_exc()
                continue
            if index % 20 == 0:
                manifest_save(out, manifest)
                if not trial:
                    try:
                        report_downloading(hub, MATERIAL_ID, OUT, bytes_on_disk(OUT), source_url=SOURCE_URL)
                    except Exception:  # noqa: BLE001
                        pass
    except StopRun as exc:
        stopped = str(exc)
        code = exc.code or (2 if exc.throttle else 3)
        log('STOP', exc)
    except SiteBlocked as exc:
        stopped = str(exc)
        code = 2
        log('REFUSED', exc)
    except Exception as exc:  # noqa: BLE001
        stopped = f'{type(exc).__name__}: {exc}'
        code = 1
        log('FAILED', exc)
        if os.environ.get('SKILLDEP_RESUME_DEBUG'):
            traceback.print_exc()
    finally:
        if page is not None:
            try:
                page.quit()
            except Exception:  # noqa: BLE001
                pass
        manifest_save(out, manifest)

    done = done_count()
    missing = [f'{kid} {names.get(kid) or (docs.get(kid) or "").split("/")[-1]}'
               for kid in docs if not detail_text(load_detail(OUT, kid)) and not has_rendered(out, manifest, kid)]
    extra = ''
    if stopped:
        extra = f'本轮停止：{stopped}'
    log('summary', 'done', done, 'total', total, 'missing', len(missing), 'rendered_now', rendered_now,
        'attempted', attempted, 'gaps', len(gaps))

    if trial:
        summary = {
            'trial': True,
            'requests': budget.used,
            'budget': budget_limit,
            'rendered': rendered_now,
            'attempted': attempted,
            'missing': len(missing),
            'stopped': stopped,
            'gaps': gaps[:50],
            'out': str(out),
        }
        write_atomic(out / 'trial-summary.json', json.dumps(summary, ensure_ascii=False, indent=1).encode('utf-8'))
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if (rendered_now or (out / 'feishu').exists()) else 1

    manifest['gaps'] = gaps[:100]
    manifest['resume'] = {'at': now(), 'rendered_now': rendered_now, 'attempted': attempted,
                          'gaps': gaps[:100], 'missing': missing[:200], 'stopped': stopped}
    note_extra = '；'.join([x for x in (extra, f'本轮补正文 {rendered_now} 篇' if rendered_now else '') if x])
    if gaps:
        note_extra = (note_extra + '；' if note_extra else '') + f'本轮失败 {len(gaps)} 篇：' + '；'.join(gaps[:20])
    partial = bool(stopped or gaps)
    res = register(hub, out, manifest, done, total, missing, max_bytes, note_extra, partial=partial)
    print(json.dumps({'material_id': MATERIAL_ID, 'status': 'partial' if (missing or partial) else 'downloaded',
                      'done': done, 'total': total, 'missing': len(missing), 'rendered_now': rendered_now,
                      'requests': budget.used, 'registered': res.get('registered'),
                      'register_error': res.get('register_error'), 'stopped': stopped}, ensure_ascii=False, indent=2))
    if not res.get('registered'):
        return 1
    return code


if __name__ == '__main__':
    raise SystemExit(main())
