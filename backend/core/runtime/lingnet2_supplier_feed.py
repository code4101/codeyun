"""Resolve an allowlisted LingNet resource directly from CodeYun for each native turn."""
from __future__ import annotations

import datetime as dt
import hmac
import json
import re
import secrets
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from backend.core.notes.lingnet_source import LingnetSourceError
from backend.core.runtime.lingnet2_quota import same_codex_account
from backend.core.runtime.lingnet2_supplier_profiles import LABELS, legacy_supplier_id

_PROFILE = re.compile(r'LINGNET2_(CODEX|CLAUDE|DSH)(?:_SUPPLIER_[A-Z][A-Z0-9_]{0,31})?_LEGACY_RESOURCE')
_MODEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}')
_HARNESS = {'CODEX': 'codex', 'CLAUDE': 'claude-code', 'DSH': 'dsh'}
_PRICE_COUNTS = {'input', 'output', 'cached_input', 'cache_write_input', 'cache_write_long_input'}


def _message_prices(rows):
    from backend.core.ai.providers.message_pricing import estimate_token_cost
    from backend.core.ai.providers.deepseek_pricing import deepseek_phase
    from backend.core.reference_data.china_calendar import CHINA_TZ

    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError('会话估价批次无效')
    prices = []
    for row in rows:
        if not isinstance(row, dict) or set(row) not in ({'model', 'tokens'}, {'model', 'tokens', 'at'}):
            raise ValueError('会话估价参数无效')
        model, tokens = row['model'], row['tokens']
        at = row.get('at')
        if 'at' in row and (type(at) is not int or not 0 <= at < 2**53):
            raise ValueError('会话估价时间无效')
        if (not isinstance(model, str) or not _MODEL.fullmatch(model) or not isinstance(tokens, dict) or
                not set(tokens) <= _PRICE_COUNTS | {'scope'} or tokens.get('scope') not in (None, 'main-loop') or
                any(type(count) is not int or not 0 <= count < 2**53 for key, count in tokens.items() if key != 'scope')):
            raise ValueError('会话估价参数无效')
        phase = None
        if model.startswith('deepseek'):
            moment = dt.datetime.fromtimestamp((at if at is not None else time.time() * 1000) / 1000, tz=CHINA_TZ)
            phase = deepseek_phase(moment).phase
        prices.append(estimate_token_cost(model, tokens, research=False, phase=phase, at=at))
    return prices


def _allowlist(settings: dict[str, str]) -> set[tuple[str, str, str]]:
    allowed = set()
    for name, source in settings.items():
        match = _PROFILE.fullmatch(name)
        if not match:
            continue
        prefix = name.removesuffix('_LEGACY_RESOURCE')
        declared = ','.join(settings.get(prefix + suffix, '') for suffix in ('_MODEL', '_MODELS'))
        models = {model.strip() for model in declared.split(',') if model.strip()}
        if not source or len(source) > 160 or source != source.strip() or any(ord(c) < 32 or ord(c) == 127 for c in source):
            raise ValueError('旧版供应资源 ID 无效')
        if not models or len(models) > 100 or not all(_MODEL.fullmatch(model) for model in models):
            raise ValueError('旧版供应须绑定明确的模型目录')
        allowed.update((_HARNESS[match[1]], source, model) for model in models)
    return allowed


def _resolved(harness, resource, requested, channel):
    from lingnet.runtime.codex import codex_provider_id

    wire_model = channel.get('model')
    if (channel.get('resource') != resource or type(channel.get('account')) is not bool or
            not isinstance(wire_model, str) or not _MODEL.fullmatch(wire_model)):
        raise ValueError('宿主供应解析结果不符')
    result = {'harness': harness, 'resource': resource, 'model': requested, 'wireModel': wire_model,
              'provider': channel['provider'], 'account': channel['account']}
    if channel['account']:
        if harness == 'dsh' or resource != 'account:' + harness:
            raise ValueError('宿主供应账号与运行器不符')
        return result
    expected = 'anthropic' if harness == 'claude-code' else 'openai'
    if channel.get('protocol') != expected or not channel.get('key'):
        raise ValueError('宿主供应暂不可用')
    result.update(baseUrl=channel['base_url'], key=channel['key'])
    if harness == 'codex':
        result['codexProviderId'] = codex_provider_id(channel)
    return result


def verify_legacy_supplier_pairs(settings: dict[str, str], resolve) -> int:
    """Check the exact launch configuration without sending a model request."""
    pairs = _allowlist(settings)
    for harness, resource, model in sorted(pairs):
        try:
            _resolved(harness, resource, model, resolve(harness, model, resource))
        except Exception:
            raise ValueError(f'{harness} 的原供应不能解析所选模型 {model}') from None
    return len(pairs)


@contextmanager
def shared_legacy_suppliers(settings: dict[str, str], resolve=None, policies=None, quota=None):
    allowed = _allowlist(settings)
    managed = settings.get('LINGNET2_MANAGED_SUPPLIERS') == '1'
    home = settings.get('LINGNET2_MANAGED_SUPPLIER_HOME') if managed else None
    profile_home = Path(home) if home else None
    managed_quota = profile_home is not None and not settings.get('LINGNET2_QUOTA_URL')
    original_home = settings.get('LINGNET2_SHARED_AGENT_HOME')
    agent_home = Path(original_home) if original_home else None
    runtime_owner = settings.get('LINGNET2_LEGACY_WEB_OWNER')
    lingnet_mcp = agent_home is not None and (bool(runtime_owner) or (
        settings.get('LINGNET2_HOST_TOOL_APPROVALS') == '1' and settings.get('LINGNET2_CLAUDE_APPROVALS') == '1'))
    if agent_home is not None and not agent_home.is_absolute():
        raise ValueError('原运行器共享目录无效')
    if not allowed and agent_home is None:
        yield {}
        return
    if profile_home is not None and (not profile_home.is_absolute() or profile_home.resolve() != profile_home):
        raise ValueError('宿主供应目录无效')
    if (allowed and resolve is None) or (managed and policies is None) or (managed_quota and quota is None):
        from lingnet import Lingnet
        from backend.plugins.modules.lingnet import CodeYunHost

        host = CodeYunHost()
        if (allowed and resolve is None) or (managed and policies is None):
            node = Lingnet(host).node
            combos = node.combos
            if resolve is None:
                resolve = combos.runtime_channel
            if policies is None:
                policies = combos.runtime_combination_policies
        if quota is None:
            quota = host.resource_quota
    harnesses = {harness for harness, _, _ in allowed}
    bindings = {(harness, resource) for harness, resource, _ in allowed}
    current: set[tuple[str, str, str]] = set()
    quota_resources: set[str] = set()
    policy_lock = threading.Lock()
    token = secrets.token_urlsafe(32)
    credential = f'Bearer {token}'.encode('ascii')

    def read_policy():
        snapshot = policies(harnesses, include_suppliers=True) if profile_home is not None else policies(harnesses)
        routes = snapshot['policies'] if profile_home is not None else snapshot
        suppliers = snapshot['suppliers'] if profile_home is not None else {}
        pairs = {(harness, resource, model) for harness, entry in routes.items() if harness in harnesses
                 for model, resources in entry['routes'].items() if _MODEL.fullmatch(model) for resource in resources
                 if (harness, resource) in bindings or
                 (not resource.startswith(('account:', 'builtin:')) and resource in suppliers.get(harness, {}))}
        if profile_home is not None:
            for harness, entries in suppliers.items():
                if harness not in harnesses:
                    continue
                for resource, row in entries.items():
                    if resource.startswith(('account:', 'builtin:')):
                        continue
                    folder = profile_home / LABELS[harness].lower() / legacy_supplier_id(resource)
                    if folder.is_dir() and folder.resolve() == folder:
                        pairs.update((harness, resource, model) for model in row['models'] if _MODEL.fullmatch(model))
        eligible = {resource for _, resource, _ in pairs if not resource.startswith('account:')}
        eligible.update(resource for harness, resource in bindings if resource in suppliers.get(harness, {}))
        return snapshot, pairs, eligible

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *_args):
            pass

        def do_POST(self):
            if not hmac.compare_digest(self.headers.get('Authorization', '').encode('latin-1'), credential):
                self.send_error(403)
                return
            if self.path != '/message-prices' or agent_home is None:
                self.send_error(404)
                return
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 65536:
                    raise ValueError('会话估价请求超限')
                prices = _message_prices(json.loads(self.rfile.read(size)))
            except (ValueError, UnicodeError):
                self.send_error(400)
                return
            self.send_json(prices, 256 * 1024)

        def do_GET(self):
            if not hmac.compare_digest(self.headers.get('Authorization', '').encode('latin-1'), credential):
                self.send_error(403)
                return
            url = urlsplit(self.path)
            if managed and url.path == '/policies' and not url.query:
                try:
                    snapshot, active, eligible = read_policy()
                    with policy_lock:
                        current.clear()
                        current.update(active)
                        quota_resources.clear()
                        quota_resources.update(eligible)
                    self.send_json(snapshot, 4 * 1024**2)
                except Exception:
                    self.send_error(503)
                return
            if managed_quota and url.path.startswith('/quota/') and not url.query:
                self.read_quota(unquote(url.path.removeprefix('/quota/')))
                return
            if agent_home is not None and url.path in ('/agent-settings/codex', '/agent-settings/claude') and not url.query:
                self.read_agent_settings(url.path.rsplit('/', 1)[-1])
                return
            if lingnet_mcp and url.path == '/claude-mcp':
                try:
                    query = parse_qs(url.query, max_num_fields=1)
                    ref = query.get('local_ref', [''])[0] if query else ''
                    if set(query) - {'local_ref'} or len(query.get('local_ref', [])) > 1 or len(ref) > 120:
                        raise ValueError('本机会话编号无效')
                    self.send_json(self.read_host('/api/host/mcp', {'local_ref': ref} if ref else {}), 16 * 1024)
                except ValueError:
                    self.send_error(422)
                except Exception:
                    self.send_error(503)
                return
            if runtime_owner and url.path == '/native-owner' and not url.query:
                try:
                    self.read_host('/api/host/native-owner', {'id': runtime_owner})
                    self.send_json({'id': runtime_owner}, 1024)
                except LingnetSourceError as error:
                    self.send_error(403 if error.status in (401, 403) else 503)
                except Exception:
                    self.send_error(503)
                return
            if url.path != '/supplier':
                self.send_error(404)
                return
            try:
                query = parse_qs(url.query, max_num_fields=3)
                if set(query) != {'harness', 'resource', 'model'} or not all(len(values) == 1 for values in query.values()):
                    raise ValueError('invalid query')
                harness, resource, model = (query[key][0] for key in ('harness', 'resource', 'model'))
            except ValueError:
                self.send_error(400)
                return
            with policy_lock:
                permitted = (harness, resource, model) in allowed or (harness, resource, model) in current
            if not permitted:
                self.send_error(403)
                return
            try:
                self.send_json(_resolved(harness, resource, model, resolve(harness, model, resource)), 16384)
            except Exception:
                self.send_error(503)

        def read_quota(self, resource):
            if resource == 'account:codex' and ('codex', resource) in bindings:
                permitted = same_codex_account(settings, Path.home() / '.codex')
            else:
                with policy_lock:
                    permitted = resource in quota_resources
            if not permitted:
                self.send_error(410)
                return
            try:
                snapshot = quota(resource)
                if not isinstance(snapshot, dict) or snapshot.get('resource') != resource:
                    self.send_error(410)
                    return
                self.send_json(snapshot, 128 * 1024)
            except Exception:
                self.send_error(503)

        def read_host(self, path, params=None):
            from backend.core.notes import lingnet_source

            return lingnet_source.get_json(path, params or {})

        def read_agent_settings(self, agent):
            try:
                self.send_json(self.read_host(f'/api/host/agent-settings/{agent}'), 128 * 1024)
            except Exception:
                self.send_error(503)

        def send_json(self, value, limit):
            payload = json.dumps(value).encode('utf-8')
            if len(payload) > limit:
                raise ValueError('oversized provider response')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True, name='lingnet2-legacy-suppliers')
        thread.start()
        try:
            origin = f'http://127.0.0.1:{server.server_port}'
            values = {'LINGNET2_LEGACY_SUPPLIER_URL': origin + '/supplier', 'LINGNET2_LEGACY_SUPPLIER_TOKEN': token}
            if managed_quota:
                values.update(LINGNET2_MANAGED_QUOTA='1', LINGNET2_QUOTA_URL=origin + '/quota/{resource}',
                              LINGNET2_QUOTA_TOKEN=token, LINGNET2_QUOTA_MAPPING='{}')
            yield values
        finally:
            server.shutdown()
            thread.join()
