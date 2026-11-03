"""direct.json：直连聊天的显式身份与会话配置。

同一 account/chat 不能同时属于旧 hooks 和直连；保存时用 expected 乐观锁防止覆盖并发修改。
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import uuid

from filelock import FileLock

AGENTS = {'cc', 'cx', 'dot'}  # dot=现有「你的 Dot」，不是 CLI 或新桌面任务
CHAT_DEFAULTS = {'role': '', 'aliases': [], 'writers': [], 'summary_limit': 300, 'tell_summary': True,
                 'debounce_seconds': 4, 'enabled': True, 'agent': 'cc', 'peer': '', 'trigger_mode': 'follow',
                 'follow_minutes': 10, 'trigger_manual': False,
                 'qwen_rewrite': True, 'diary': None, 'domain': 'general', 'source_key': ''}
CHAT_FIELDS = {'key', 'account_id', 'chat_id', 'kind', 'title', 'bot_name', 'cwd', 'session_id', *CHAT_DEFAULTS}


def agent_root() -> Path:
    from backend.core.messaging import wechat_agent
    return wechat_agent.agent_root()


def config_path() -> Path:
    return agent_root() / 'direct.json'


def chat_key(chat_id: str) -> str:
    return 'direct-' + chat_id.split('@', 1)[0]


def normalize_chat(chat: dict) -> dict:
    """Defaults plus the trigger mode; an unmigrated wake_minutes maps like the migration (>0 跟聊)."""
    chat = dict(chat)
    if 'trigger_mode' not in chat:
        from backend.core.messaging.wechat_trigger import migrate_direct_chat
        chat.update(migrate_direct_chat(chat))
    chat.pop('wake_minutes', None)
    return {**CHAT_DEFAULTS, **chat}


def create_chat(account_id: str, chat_id: str, title: str, *, bot_name: str, cwd: str,
                owner: str, role: str = '', agent: str = 'cc', aliases=(), member_count=None) -> dict:
    """One registration schema shared by explicit commands and owner group requests."""
    from backend.core.messaging.wechat_trigger import auto_trigger
    private = not chat_id.endswith('@chatroom')
    return normalize_chat({'key': chat_key(chat_id), 'account_id': account_id, 'chat_id': chat_id,
                           'kind': 'private' if private else 'group', 'title': title, 'bot_name': bot_name,
                           'aliases': list(aliases), 'cwd': cwd, 'session_id': str(uuid.uuid4()),
                           'writers': [owner], 'role': role, 'agent': agent,
                           **auto_trigger({}, member_count, private=private)})


def load_config() -> dict:
    path = config_path()
    config = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'chats': [], 'model': None}
    return {**config, 'chats': [normalize_chat(c) for c in config.get('chats') or []], 'model': config.get('model')}


def direct_identities() -> set[tuple[str, str]]:
    """已登记直连的 (account_id, chat_id)；旧 save_config 用它做反向冲突校验。无 direct.json 时为空。"""
    return {(c['account_id'], c['chat_id']) for c in load_config()['chats']}


def find_chat(account_id: str, chat_id: str, config: dict | None = None) -> dict | None:
    config = config or load_config()
    return next((c for c in config['chats'] if c['account_id'] == account_id and c['chat_id'] == chat_id), None)


def legacy_conflicts(chats: list[dict], legacy_config: dict) -> list[str]:
    """直连 key 中与旧 hook 共用同一 account/chat 的部分。"""
    legacy = {(h.get('account_id'), h.get('chat_id')) for h in legacy_config.get('hooks') or []}
    return [c['key'] for c in chats if (c.get('account_id'), c.get('chat_id')) in legacy]


def validate_config(config: dict, *, legacy_config: dict) -> dict:
    if set(config) - {'chats', 'model'}:
        raise ValueError('direct.json accepts chats and model only')
    model = config.get('model')
    if model is not None and not (isinstance(model, str) and re.fullmatch(r'[A-Za-z0-9._\[\]-]+', model)):
        raise ValueError('model must be null or a model id')
    chats = [normalize_chat(c) for c in config.get('chats') or []]
    keys, identities = set(), set()
    for chat in chats:
        if set(chat) - CHAT_FIELDS - {'order', 'group'} or CHAT_FIELDS - set(chat):
            raise ValueError(f'Direct chat fields must be exactly {sorted(CHAT_FIELDS)} (+ optional order, group)')
        if 'order' in chat and type(chat['order']) is not int:
            raise ValueError('order must be an integer')
        if 'group' in chat and not isinstance(chat['group'], str):
            raise ValueError('group must be text')
        if not re.fullmatch(r'wxid_[A-Za-z0-9]+', str(chat['account_id'])):
            raise ValueError('Invalid account_id')
        group = re.fullmatch(r'\d+@chatroom', str(chat['chat_id']))
        private = re.fullmatch(r'wxid_[A-Za-z0-9_-]+|[A-Za-z][A-Za-z0-9_-]{5,}', str(chat['chat_id'])) and not group
        if chat['kind'] not in {'group', 'private'} or (chat['kind'] == 'group') != bool(group) or not (group or private):
            raise ValueError('kind must match chat_id (group: <digits>@chatroom, private: contact id)')
        if chat['chat_id'] == chat['account_id']:
            raise ValueError('A bot cannot chat with itself')
        if chat['key'] != chat_key(chat['chat_id']):
            raise ValueError('key must be direct-<chat id>')
        for field in ('title', 'bot_name'):
            if not isinstance(chat[field], str) or not chat[field].strip():
                raise ValueError(f'{field} is required')
        if not isinstance(chat['role'], str):
            raise ValueError('role must be text')
        if not isinstance(chat['domain'], str) or not isinstance(chat['source_key'], str):
            raise ValueError('domain and source_key must be text')
        if chat.get('diary') is not None:
            diary = chat['diary']
            if (not isinstance(diary, dict) or set(diary) - {'engineering', 'silent', 'dash_document', 'routine_model', 'routine_effort'}
                    or any(type(diary.get(k, False)) is not bool for k in ('engineering', 'silent', 'dash_document'))
                    or any(not isinstance(diary.get(k, ''), str) for k in ('routine_model', 'routine_effort'))):
                raise ValueError('Invalid diary policy')
        if (not isinstance(chat['aliases'], list) or any(not isinstance(a, str) or not a.strip() for a in chat['aliases'])):
            raise ValueError('aliases must be non-empty names')
        if not isinstance(chat['cwd'], str) or not Path(chat['cwd']).is_dir():
            raise ValueError('cwd must be an existing directory')
        try:
            if str(uuid.UUID(str(chat['session_id']))) != chat['session_id']:
                raise ValueError
        except ValueError:
            raise ValueError('session_id must be a canonical uuid') from None
        if (not isinstance(chat['writers'], list) or len(set(chat['writers'])) != len(chat['writers'])
                or any(not re.fullmatch(r'wxid_[A-Za-z0-9]+', str(w)) for w in chat['writers'])):
            raise ValueError('writers must be unique wxids')
        if type(chat['summary_limit']) is not int or not 50 <= chat['summary_limit'] <= 800:
            raise ValueError('summary_limit must be an integer 50..800')
        if type(chat['debounce_seconds']) not in {int, float} or not 0 <= chat['debounce_seconds'] <= 15:
            raise ValueError('debounce_seconds must be 0..15')
        from backend.core.messaging.wechat_trigger import trigger_settings
        trigger_settings(chat)  # trigger_mode / follow_minutes
        if chat['agent'] not in AGENTS:
            raise ValueError('agent must be cc, cx or dot')
        if not isinstance(chat['peer'], str) or chat['peer'] and chat['agent'] == 'dot':
            raise ValueError('peer must be a LingNet peer id, and only with cc or cx')
        if any(type(chat[field]) is not bool for field in ('tell_summary', 'enabled', 'qwen_rewrite')):
            raise ValueError('tell_summary, enabled and qwen_rewrite must be booleans')
        identity = (chat['account_id'], chat['chat_id'])
        if chat['key'] in keys or identity in identities:
            raise ValueError('Each account/chat must have exactly one direct entry')
        keys.add(chat['key'])
        identities.add(identity)
    conflicts = legacy_conflicts(chats, legacy_config)
    if conflicts:
        raise ValueError('聊天已由旧体系 hook 处理，不能同时登记为直连：' + '、'.join(conflicts))
    return {'chats': chats, 'model': model}


def save_config(config: dict, *, expected_config: dict | None = None, legacy_config: dict | None = None) -> dict:
    if legacy_config is None:
        from backend.core.messaging.wechat_agent import load_config as load_legacy
        legacy_config = load_legacy()
    config = validate_config(config, legacy_config=legacy_config)
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path.with_suffix('.lock')), timeout=15):
        if expected_config is not None and load_config() != expected_config:
            raise RuntimeError('直连配置已被其他操作更新，请重新读取后合并')
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(path)
    return config
