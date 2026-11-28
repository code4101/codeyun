"""Stage the original node identity and paired peers for a held LingNet2 candidate."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import httpx


NODE_HANDOFF_FILE = 'node-handoff.json'
PEER_DIRECTORY_FILE = 'node-peers.sqlite'
TASK_ARCHIVE_DIR = 'node-task-history'
_TASK_MANIFEST = 'legacy-peer-tasks.json'
_TASK_COUNTS = ('sessions', 'turns', 'needsReview', 'requestConflicts')
_FORMAT = 'codeyun-lingnet-node-handoff-v1'
_MAX_NODE = 256 * 1024
_MAX_ROSTER = 16 * 1024**2
_NODE_ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}')
_NODE_FIELDS = ('device_role', 'local_context', 'responsibilities')
_NATIVE_RUNTIMES = ('codex', 'claude-code', 'dsh')


def _json_from_legacy(client: httpx.Client, path: str, limit: int):
    with client.stream('GET', path) as reply:
        reply.raise_for_status()
        data = bytearray()
        for chunk in reply.iter_bytes(65536):
            data.extend(chunk)
            if len(data) > limit:
                raise ValueError('旧节点交接数据超出大小限制')
    return json.loads(data)


def _identity(value, expected: str) -> dict:
    if not isinstance(expected, str) or not _NODE_ID.fullmatch(expected) or not isinstance(value, dict) or value.get('nodeId') != expected:
        raise ValueError('旧节点身份与已核验来源不符')
    token, name, enabled = (value.get(key) for key in ('token', 'name', 'enabled'))
    if not isinstance(token, str) or not re.fullmatch(r'[\x21-\x7e]{32,512}', token):
        raise ValueError('旧节点令牌格式不支持直接接管')
    if not isinstance(name, str) or not (1 <= len(name) <= 120) or re.search(r'[\x00-\x1f\x7f]', name) or type(enabled) is not bool:
        raise ValueError('旧节点显示名称或启用状态无效')
    metadata = {key: value.get(key, '') for key in _NODE_FIELDS}
    if any(not isinstance(text, str) or len(text) > 8192 or '\0' in text for text in metadata.values()):
        raise ValueError('旧节点资料无效')
    endpoint = value.get('endpoint', '')
    if not isinstance(endpoint, str) or len(endpoint) > 4096:
        raise ValueError('旧节点对外地址无效')
    if endpoint:
        address = urlsplit(endpoint)
        if (not address.hostname or address.username or address.password or address.query or address.fragment or
                (address.scheme != 'https' and not (address.scheme == 'http' and address.hostname == '127.0.0.1'))):
            raise ValueError('旧节点对外地址无效')
    sharing = value.get('shareFiles', True)
    notify = value.get('notify', True)
    runtime, model = value.get('runtime', ''), value.get('model', '')
    if (type(sharing) is not bool or type(notify) is not bool or not isinstance(runtime, str) or not re.fullmatch(r'[A-Za-z0-9._-]{0,60}', runtime)
            or not isinstance(model, str) or len(model) > 160 or '\0' in model):
        raise ValueError('旧节点共享或接待配置无效')
    workdir, inbox_dir, idle = value.get('workdir', ''), value.get('inboxDir', ''), value.get('idleSeconds')
    role, role_notes = value.get('role', 'steward'), value.get('roleNotes', '')
    permission = value.get('permission', 'default')
    if (any(not isinstance(path, str) or len(path) > 4096 or '\0' in path for path in (workdir, inbox_dir))
            or (idle is not None and (type(idle) is not int or not 60 <= idle <= 7200))
            or role not in ('steward', 'secretary') or not isinstance(role_notes, str) or len(role_notes) > 8192 or '\0' in role_notes):
        raise ValueError('旧节点工作目录、超时或角色无效')
    if permission not in ('default', 'acceptEdits', 'plan', 'bypassPermissions'):
        raise ValueError('旧节点接待权限无效')
    if workdir:
        path = Path(workdir).expanduser()
        if not path.is_absolute():
            raise ValueError('旧节点接待工作目录须为绝对路径')
        workdir = str(path)
    if inbox_dir:
        path = Path(inbox_dir).expanduser()
        if not path.is_absolute():
            raise ValueError('旧节点收件目录须为绝对路径')
        inbox_dir = str(path.resolve())
    return {'nodeId': expected, 'name': name, 'token': token, 'enabled': enabled, 'endpoint': endpoint,
            'shareFiles': sharing, 'notify': notify, 'runtime': runtime, 'model': model,
            'workdir': workdir, 'inboxDir': inbox_dir, 'idleSeconds': idle, 'role': role, 'roleNotes': role_notes,
            'permission': permission, **metadata}


def _legacy_node_inputs(client: httpx.Client, expected: str):
    view = _json_from_legacy(client, '/api/lingnet/admin/node', _MAX_NODE)
    config = view.get('config') if isinstance(view, dict) else None
    if not isinstance(config, dict):
        raise ValueError('旧节点配置缺失')
    identity = _identity({'nodeId': config.get('node_id'), 'name': view.get('display_name'),
                          'token': config.get('token'), 'enabled': config.get('enabled'), 'endpoint': view.get('endpoint') or '',
                          'shareFiles': config.get('share_files', True), 'notify': config.get('notify', True),
                          'runtime': config.get('runtime', ''), 'model': config.get('model', ''),
                          'workdir': config.get('cwd', ''), 'inboxDir': config.get('inbox_dir', ''),
                          'idleSeconds': config.get('timeout_seconds'),
                          'role': config.get('role', 'steward'), 'roleNotes': config.get('role_notes', ''),
                          'permission': config.get('permission_mode', 'default'),
                          **{key: config.get(key, '') for key in _NODE_FIELDS}}, expected)
    raw = _json_from_legacy(client, '/api/lingnet/admin/peers', _MAX_ROSTER)
    if not isinstance(raw, list) or len(raw) > 4096 or any(not isinstance(row, dict) or not isinstance(row.get('id'), str) for row in raw):
        raise ValueError('旧配对通讯录格式无效')
    keys = ('id', 'node_id', 'name', 'url', 'token', 'notes')
    # Health checks may update status while proof is being collected.
    peers = [{key: row.get(key, '') for key in keys} for row in sorted(raw, key=lambda row: row['id'])]
    return identity, peers


def stage_node_handoff(directory: Path, legacy_origin: str, token: str, source_node: str, *, recovery, check_holds) -> dict:
    """Capture the held original credentials twice. The mirror deliberately redacts its token."""
    address = urlsplit(legacy_origin)
    if address.scheme != 'http' or not address.port or legacy_origin != f'http://127.0.0.1:{address.port}':
        raise ValueError('旧节点配置必须从已核验的回环服务读取')
    workspace = directory / 'workspace'
    roster = workspace / PEER_DIRECTORY_FILE
    handoff = directory / NODE_HANDOFF_FILE
    if os.path.lexists(roster) or os.path.lexists(handoff):
        raise FileExistsError('接管候选已经包含节点配置或通讯录')
    with httpx.Client(base_url=legacy_origin, headers={'Authorization': 'Bearer ' + token}, timeout=8,
                      trust_env=False) as client, TemporaryDirectory(dir=directory, prefix='node-handoff-') as scratch:
        check_holds()
        identity, peers = _legacy_node_inputs(client, source_node)
        check_holds()
        stage = Path(scratch)
        private_input = stage / 'peers.json'
        with os.fdopen(os.open(private_input, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w', encoding='utf-8') as file:
            json.dump(peers, file, ensure_ascii=False)
        imported = recovery('stage-legacy-peers', private_input, stage / 'store', source_node)
        if imported != {'peers': len(peers), 'withIdentity': sum(bool(row['node_id']) for row in peers)}:
            raise ValueError('节点通讯录迁移计数不一致')
        seed = stage / 'store' / PEER_DIRECTORY_FILE
        peer_digest = _file_digest(seed, _MAX_ROSTER * 2)
        if _legacy_node_inputs(client, source_node) != (identity, peers):
            raise RuntimeError('旧节点身份或配对记录在停派采集期间变化')
        check_holds()
        evidence = {'format': _FORMAT, 'identity': identity, **imported, 'peerDirectorySha256': peer_digest}
        descriptor = json.dumps(evidence, ensure_ascii=False, separators=(',', ':')).encode()
        stored = stage / NODE_HANDOFF_FILE
        with os.fdopen(os.open(stored, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as file:
            file.write(descriptor)
        seed.rename(roster)
        try:
            stored.rename(handoff)
        except OSError:
            roster.unlink(missing_ok=True)
            raise
        return {'sha256': sha256(descriptor).hexdigest(), **imported, 'enabled': identity['enabled']}


def _read_regular(path: Path, maximum: int) -> bytes:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > maximum:
        raise ValueError('节点交接文件缺失或超出大小限制')
    with path.open('rb') as file:
        data = file.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError('节点交接文件超出大小限制')
    return data


def _file_digest(path: Path, maximum: int) -> str:
    return sha256(_read_regular(path, maximum)).hexdigest()


def stage_node_task_archive(directory: Path, source_node: str, *, recovery) -> dict:
    archive = directory / TASK_ARCHIVE_DIR
    captured = recovery('stage-legacy-peer-tasks', source_node, archive)
    verified = recovery('verify-legacy-peer-tasks', archive)
    if verified.get('nodeId') != source_node or any(
            type(captured.get(key)) is not int or captured[key] < 0 or verified.get(key) != captured[key] for key in _TASK_COUNTS):
        raise ValueError('节点任务归档与验封统计不符')
    return {'sha256': _file_digest(archive / _TASK_MANIFEST, 4096), **{key: captured[key] for key in _TASK_COUNTS}}


def _task_archive_settings(directory: Path, prepared: dict, source_node: str) -> dict[str, str]:
    proof = prepared.get('nodeTaskArchive')
    archive = directory / TASK_ARCHIVE_DIR
    if proof is None and not os.path.lexists(archive):
        return {}
    if not isinstance(proof, dict) or set(proof) != {'sha256', *_TASK_COUNTS} or archive.is_symlink():
        raise ValueError('节点任务归档未验封')
    manifest = _read_regular(archive / _TASK_MANIFEST, 4096)
    if sha256(manifest).hexdigest() != proof['sha256']:
        raise ValueError('节点任务归档清单与验封摘要不符')
    data = json.loads(manifest)
    if data.get('nodeId') != source_node or any(data.get(key) != proof[key] for key in _TASK_COUNTS):
        raise ValueError('节点任务归档与原节点身份或统计不符')
    return {'LINGNET2_PEER_TASK_ARCHIVE_DIR': str(archive), 'LINGNET2_PEER_TASK_ARCHIVE_V1': '1'}


def node_launch_settings(directory: Path, prepared: dict, *, verify_roster: bool) -> dict[str, str]:
    """Check the static seal every launch and the initial roster until writers are open."""
    proof = prepared.get('nodeHandoff')
    file = directory / NODE_HANDOFF_FILE
    if proof is None and not os.path.lexists(file):
        if 'nodeTaskArchive' in prepared or os.path.lexists(directory / TASK_ARCHIVE_DIR):
            raise ValueError('节点任务归档缺少已验封的节点身份')
        return {}
    if not isinstance(proof, dict) or set(proof) != {'sha256', 'peers', 'withIdentity', 'enabled'}:
        raise ValueError('节点交接凭据未验封')
    raw = _read_regular(file, _MAX_NODE)
    if sha256(raw).hexdigest() != proof['sha256']:
        raise ValueError('节点交接配置与验封摘要不符')
    data = json.loads(raw)
    if (not isinstance(data, dict) or data.get('format') != _FORMAT or
            any(type(proof.get(key)) is not int or proof[key] < 0 or data.get(key) != proof[key] for key in ('peers', 'withIdentity')) or
            proof['withIdentity'] > proof['peers']):
        raise ValueError('节点交接计数与验封记录不符')
    identity = _identity(data.get('identity'), (prepared.get('verification') or {}).get('sourceNode') or '')
    if identity['enabled'] is not proof['enabled']:
        raise ValueError('节点启用状态与验封记录不符')
    roster = directory / 'workspace' / PEER_DIRECTORY_FILE
    if verify_roster and (_file_digest(roster, _MAX_ROSTER * 2) != data.get('peerDirectorySha256') or
                          any(os.path.lexists(str(roster) + suffix) for suffix in ('-wal', '-shm', '-journal'))):
        raise ValueError('节点通讯录与验封摘要不符')
    archive = _task_archive_settings(directory, prepared, identity['nodeId'])
    settings = {'LINGNET2_NODE_ID': identity['nodeId'], 'LINGNET2_NODE_TOKEN': identity['token'],
                'LINGNET2_NODE_NAME': identity['name'], 'LINGNET2_PEER_DIRECTORY': '1',
                'LINGNET2_PEER_RECEPTION_ENABLED': '1' if identity['enabled'] else '0',
                'LINGNET2_PEER_SHARE_ENABLED': '1' if identity['shareFiles'] else '0',
                'LINGNET2_PEER_NOTIFY': '1' if identity['notify'] else '0',
                'LINGNET2_PEER_PERMISSION_MODE': identity['permission'],
                'LINGNET2_PEER_ROLE': identity['role'], 'LINGNET2_PEER_ROLE_NOTES': identity['roleNotes'],
                **{'LINGNET2_NODE_' + key.upper(): identity[key] for key in _NODE_FIELDS}}
    if identity['workdir']:
        settings['LINGNET2_PEER_WORKDIR'] = identity['workdir']
    if identity['inboxDir']:
        settings['LINGNET2_PEER_INBOX_DIR'] = identity['inboxDir']
    if identity['idleSeconds'] is not None:
        settings['LINGNET2_PEER_IDLE_SECONDS'] = str(identity['idleSeconds'])
    if identity['runtime'] in _NATIVE_RUNTIMES:
        settings['LINGNET2_PEER_DEFAULT_RUNTIME'] = identity['runtime']
        if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}', identity['model']):
            settings['LINGNET2_PEER_DEFAULT_MODEL'] = identity['model']
    if identity['endpoint']:
        settings['LINGNET2_PEER_PUBLIC_URL'] = identity['endpoint']
    return {**settings, **archive}

