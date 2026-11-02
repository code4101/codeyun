"""微信机器人配置表：每行就是 config.json 的一个 hook 或 direct.json 的一个直连聊天。

读：任何文件或数据库读不到都只让对应字段为空；只读取模型名，不读取 key/token/base_url。
写：白名单字段逐个改，原文件其余键与顺序不变，经各自体系的校验器把关后原子写回；顺序存为条目的 order 字段。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
import sqlite3
import tomllib

STATUS_LABELS = {'idle': '空闲', 'running': '处理中', 'failed': '失败', 'replied': '空闲', 'cancelled': '空闲',
                 'uncertain': '失败'}
from backend.core.messaging.wechat_trigger import MODE_LABELS, MODES, HOT_FIELDS, trigger_settings


def _trigger_label(entry: dict) -> str:
    mode, minutes = trigger_settings(entry)
    return f'{MODE_LABELS[mode]}（{minutes} 分钟）' if mode == 'follow' else MODE_LABELS[mode]
ROUTER_LABEL = 'qwen3.5:4b（本地）'


def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        return {}


def claude_model(settings_path: Path) -> str | None:
    data = _json(settings_path)
    model = (data.get('env') or {}).get('ANTHROPIC_MODEL') or data.get('model')
    return model if isinstance(model, str) and model else None


def codex_model(config_path: Path) -> str | None:
    try:
        model = tomllib.loads(config_path.read_text(encoding='utf-8')).get('model')
    except Exception:
        return None
    return model if isinstance(model, str) and model else None


def model_family(agent: str, *, claude: str | None, codex: str | None, override: str | None = None) -> str:
    if agent in {'claude', 'cc'}:
        model = override or claude
        return f'Claude（{model}）' if model else 'Claude（跟随 cc 默认）'
    if agent in {'codex', 'cx'}:
        model = override or codex
        return f'GPT（{model}）' if model else 'GPT（跟随 codex 默认）'
    if agent == 'ds':
        return f'DeepSeek（{override}）' if override else 'DeepSeek'
    if agent == 'lingnet':
        return '转交 Mac 灵网'
    if agent == 'device_agent':
        return '转交设备主体'
    if agent in {'dots', 'dot_pull'}:
        return '规则处理（无模型）'
    return agent or ''


def _fmt(ts) -> str:
    try:
        return dt.datetime.fromtimestamp(float(ts)).strftime('%m-%d %H:%M') if ts else ''
    except Exception:
        return ''


def _query(path: Path, sql: str, args: tuple):
    if not path.exists():
        return None
    try:
        conn = sqlite3.connect(f'{path.resolve().as_uri()}?mode=ro', uri=True, timeout=5)
        try:
            conn.row_factory = sqlite3.Row
            return conn.execute(sql, args).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def _scalar(path: Path, sql: str, args: tuple):
    row = _query(path, sql, args)
    return row[0] if row else None


def _status(code: str | None, error: str | None) -> str:
    if not code:
        return ''
    label = STATUS_LABELS.get(code, code)
    if label == '失败' and error:
        return f'失败：{str(error).strip().splitlines()[0][:80]}'
    return label


def build_rows(root: Path, *, claude_settings: Path, codex_config: Path) -> list[dict]:
    claude, codex = claude_model(claude_settings), codex_model(codex_config)
    events, direct_db = root / 'events.sqlite', root / 'direct.sqlite'
    legacy = _json(root / 'config.json')
    rows = []
    for hook in legacy.get('hooks') or []:
        if not isinstance(hook, dict):
            continue
        try:
            from backend.core.messaging.wechat_agent import normalize_hook_processor
            hook = normalize_hook_processor(hook)  # 考勤/凡修群实际执行者以加载时归一化为准
        except Exception:
            pass
        key, account, chat = hook.get('key', ''), hook.get('account_id', ''), hook.get('chat_id', '')
        processor = hook.get('processor', 'codex')
        state = _query(events, 'SELECT status,last_error FROM hooks WHERE key=?', (key,))
        routed = hook.get('message_routing') and hook.get('kind', 'group') == 'group'
        rows.append({
            'id': entry_id('legacy', key), 'kind': 'legacy', '_order': hook.get('order'),
            'values': {'enabled': hook.get('enabled', True) is not False, 'processor': processor,
                       'trigger_mode': trigger_settings(hook)[0], 'follow_minutes': trigger_settings(hook)[1]},
            'group': _group_of(hook),
            'name': hook.get('name') or hook.get('title') or '',
            'chat_type': '私聊' if hook.get('kind') in {'private', 'owner_private'} or not str(chat).endswith('@chatroom') else '群聊',
            'enabled': '是' if hook.get('enabled', True) else '否',
            'status': _status(state['status'], state['last_error']) if state else '',
            'agent': processor,
            'model': model_family(processor, claude=claude, codex=codex, override=hook.get('model')),
            'router': ROUTER_LABEL if trigger_settings(hook)[0] == 'follow' else '无',
            'wake': '全收' if hook.get('kind') == 'owner_private' else _trigger_label(hook),
            'cwd': '',
            'last_message_at': _fmt(_scalar(events, 'SELECT MAX(timestamp) FROM inbox WHERE account_id=? AND chat_id=?',
                                            (account, chat))),
            'last_reply_at': _fmt(_scalar(events, "SELECT MAX(created_at) FROM outbox WHERE hook_key=? AND status='sent'",
                                          (key,))),
        })
    direct = _json(root / 'direct.json')
    for chat in direct.get('chats') or []:
        if not isinstance(chat, dict):
            continue
        key, agent = chat.get('key', ''), chat.get('agent', 'cc')
        turn = _query(direct_db, 'SELECT status,error FROM turns WHERE chat_key=? ORDER BY id DESC LIMIT 1', (key,))
        private = chat.get('kind') != 'group'
        mode, minutes = ('all', trigger_settings(chat)[1]) if private else trigger_settings(chat)
        rows.append({
            'id': entry_id('direct', key), 'kind': 'direct', '_order': chat.get('order'),
            'values': {'enabled': chat.get('enabled', True) is not False, 'agent': agent,
                       'trigger_mode': mode, 'follow_minutes': minutes, 'cwd': chat.get('cwd') or ''},
            'group': _group_of(chat),
            'name': chat.get('title') or '',
            'chat_type': '群聊' if chat.get('kind') == 'group' else '私聊',
            'enabled': '是' if chat.get('enabled', True) else '否',
            'status': _status(turn['status'], turn['error']) if turn else ('空闲' if direct_db.exists() else ''),
            'agent': agent,
            'model': model_family(agent, claude=claude, codex=codex,
                                  override=direct.get('model') if agent == 'cc' else None),
            'router': f'跟聊判断 qwen3.5:4b（{minutes} 分钟）' if mode == 'follow' else '无',
            'wake': MODE_LABELS[mode] + (f'（{minutes} 分钟）' if mode == 'follow' else ''),
            'cwd': chat.get('cwd') or '',
            'last_message_at': _fmt(_scalar(events, 'SELECT MAX(timestamp) FROM inbox WHERE account_id=? AND chat_id=?',
                                            (chat.get('account_id', ''), chat.get('chat_id', '')))),
            'last_reply_at': _fmt(_scalar(direct_db, "SELECT MAX(updated) FROM sends WHERE chat_key=? AND status='sent'",
                                          (key,))),
        })
    # 用户拖好的顺序优先；没排过的条目按文件中的原顺序排在后面
    ordered = sorted(enumerate(rows), key=lambda p: (p[1]['_order'] is None, p[1]['_order'] or 0, p[0]))
    return [{k: v for k, v in row.items() if k != '_order'} for _, row in ordered]


def _group_of(entry: dict) -> str:
    group = entry.get('group')
    return group.strip() if isinstance(group, str) else ''


def default_rows() -> list[dict]:
    from backend.core.messaging.wechat_agent import agent_root
    try:
        from backend.core.codex.official_setup import resolve_codex_home
        codex_home = resolve_codex_home()
    except Exception:
        codex_home = Path.home() / '.codex'
    return build_rows(agent_root(), claude_settings=Path.home() / '.claude' / 'settings.json',
                      codex_config=codex_home / 'config.toml')


def default_root() -> Path:
    from backend.core.messaging.wechat_agent import agent_root
    return agent_root()


COLUMNS = [('group', '分组'), ('name', '聊天'), ('chat_type', '类型'), ('enabled', '启用'), ('status', '运行状态'),
           ('agent', '智能体'), ('model', '模型系列'), ('router', '前置分流'), ('wake', '触发档位'),
           ('cwd', '工作目录'), ('last_message_at', '最近消息'), ('last_reply_at', '最近回复')]


def group_sequence(rows: list[dict], group_order: list[str]) -> list[str]:
    """页面分组段顺序：保存的分组（含暂时为空的新建分组）在前，其余分组按首次出现，未分组（''）始终最后。"""
    present = list(dict.fromkeys(r.get('group', '') for r in rows if r.get('group')))
    return list(dict.fromkeys(group_order)) + [g for g in present if g not in group_order] + ['']


def grouped_rows(rows: list[dict], group_order: list[str]) -> list[dict]:
    rank = {g: i for i, g in enumerate(group_sequence(rows, group_order))}
    return sorted(rows, key=lambda r: rank[r.get('group', '')])  # 稳定排序：组内保持 order


def rows_to_xlsx(rows: list[dict]) -> bytes:
    from io import BytesIO
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = '微信机器人'
    ws.append([title for _, title in COLUMNS])
    for row in rows:
        ws.append([row.get(field, '') for field, _ in COLUMNS])
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---- 写回 ----

class EditError(ValueError):
    """校验失败：原因直接给前端。"""


def entry_id(kind: str, key: str) -> str:
    """稳定 id：由体系与配置 key 派生，不含 wxid/chat_id 原文。"""
    return f"{kind[0].upper()}-{hashlib.sha1(f'{kind}:{key}'.encode('utf-8')).hexdigest()[:12]}"


def _rules() -> dict:
    from backend.core.messaging.wechat_agent import PROCESSORS
    from backend.core.messaging.wechat_direct.config import AGENTS
    rules = {
        'legacy': {'enabled': lambda v: type(v) is bool, 'processor': lambda v: v in PROCESSORS,
                   'trigger_mode': lambda v: v in MODES,
                   'follow_minutes': lambda v: type(v) is int and 1 <= v <= 1440},
        'direct': {'enabled': lambda v: type(v) is bool, 'agent': lambda v: v in AGENTS,
                   'trigger_mode': lambda v: v in MODES,
                   'follow_minutes': lambda v: type(v) is int and 1 <= v <= 1440,
                   'cwd': lambda v: isinstance(v, str) and bool(v.strip())},
    }
    for kind_rules in rules.values():
        kind_rules['group'] = _valid_group
    return rules


GROUP_MAX_CHARS = 40
DISPLAY_FIELDS = {'group'}  # 纯展示字段：只写配置，不触发机器人重载


def _valid_group(value) -> bool:
    return isinstance(value, str) and len(value.strip()) <= GROUP_MAX_CHARS


def edit_options() -> dict:
    """下拉选项取自代码里实际支持的集合。"""
    from backend.core.messaging.wechat_agent import PROCESSORS
    from backend.core.messaging.wechat_direct.config import AGENTS
    return {'legacy': {'processor': sorted(PROCESSORS),
                       'trigger_mode': [{'value': k, 'label': MODE_LABELS[k]} for k in MODES],
                       'follow_minutes': {'min': 1, 'max': 1440}},
            'direct': {'agent': sorted(AGENTS), 'trigger_mode': [{'value': k, 'label': MODE_LABELS[k]} for k in MODES],
                       'follow_minutes': {'min': 1, 'max': 1440}}}


_FIELD_DEFAULTS = {'enabled': True, 'processor': 'codex', 'trigger_mode': 'mention', 'follow_minutes': 10,
                   'agent': 'cc', 'cwd': '', 'group': ''}


def _file(root: Path, kind: str) -> tuple[Path, str]:
    return (root / 'config.json', 'hooks') if kind == 'legacy' else (root / 'direct.json', 'chats')


def _read_raw(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def _write_raw(path: Path, data: dict) -> None:
    """与两体系 save_config 相同的格式与原子替换。"""
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(path)


def _validate(root: Path, kind: str, data: dict) -> None:
    try:
        if kind == 'legacy':
            from backend.core.messaging.wechat_agent import validate_config
            validate_config(data)
        else:
            from backend.core.messaging.wechat_direct.config import validate_config
            validate_config(data, legacy_config=_read_raw(root / 'config.json'))
    except ValueError as exc:
        raise EditError(f'配置校验未通过：{exc}') from exc


def _direct_busy(root: Path, key: str) -> bool:
    """跨进程判断：直连最近一轮仍为 running 即正在处理（对应 /bot agent 用的 runtime.is_busy）。"""
    return _scalar(root / 'direct.sqlite', 'SELECT status FROM turns WHERE chat_key=? ORDER BY id DESC LIMIT 1',
                   (key,)) == 'running'


def update_entry(root: Path, row_id: str, field: str, value, *, reload=None) -> dict:
    """改一个条目的一个字段并原子写回；旧版有变化时走空闲后平滑重载，直连 worker 每轮重读 direct.json。"""
    import uuid
    from filelock import FileLock
    kind = {'L': 'legacy', 'D': 'direct'}.get(str(row_id)[:1])
    if kind is None:
        raise EditError('未知条目')
    rules = _rules()[kind]
    if field not in rules:
        raise EditError(f'字段 {field} 不可编辑；可编辑：{"、".join(rules)}')
    if field in {'cwd', 'group'} and isinstance(value, str):
        value = value.strip()
    if not rules[field](value):
        raise EditError(f'字段 {field} 的取值不合法：{value!r}')
    path, list_key = _file(root, kind)
    with FileLock(str(path.with_suffix('.lock')), timeout=15):
        data = _read_raw(path)
        entry = next((e for e in data.get(list_key) or []
                      if isinstance(e, dict) and entry_id(kind, e.get('key', '')) == row_id), None)
        if entry is None:
            raise EditError('条目不存在或已被移除，请刷新')
        current = (_group_of(entry) if field == 'group' else trigger_settings(entry)[field == 'follow_minutes']
                   if field in {'trigger_mode', 'follow_minutes'} else entry.get(field, _FIELD_DEFAULTS[field]))
        if current == value:
            return {'changed': False}
        changes = {field: value}
        if kind == 'direct' and field == 'agent':
            if _direct_busy(root, entry['key']):
                raise EditError('正在处理上一条消息，等它结束后再切换；也可以先在聊天里发 /new 停掉这一轮')
            changes['session_id'] = str(uuid.uuid4())  # 与 /bot agent 相同：cc/cx 会话互不通用
        if kind == 'direct' and field == 'cwd' and not Path(value).is_dir():
            raise EditError('工作目录不存在')
        if field == 'group' and not value:
            entry.pop('group', None)  # 移出分组：不留空字段
        else:
            if field in {'trigger_mode', 'follow_minutes'}:
                # Pin both trigger fields and drop the replaced wake settings on first edit.
                mode, minutes = trigger_settings(entry)
                entry.setdefault('trigger_mode', mode)
                entry.setdefault('follow_minutes', minutes)
                for old in ('wake_mode', 'followup_seconds', 'router_answers', 'wake_minutes'):
                    entry.pop(old, None)
                changes['trigger_manual'] = True  # 手动设置：人数变化不再覆盖
            entry.update(changes)  # 原位更新：键顺序与其他字段不变
        _validate(root, kind, data)
        _write_raw(path, data)
    result = {'changed': True}
    if kind == 'legacy' and field not in DISPLAY_FIELDS and field not in HOT_FIELDS:  # hot: next message
        if reload is None:
            from backend.core.messaging.wechat_agent import request_wechat_agent_reload as reload
        result['reload'] = reload()
    return result


def save_order(root: Path, row_ids: list[str]) -> dict:
    """按页面顺序给每个条目写 order（0 起）；必须恰好覆盖当前全部条目。只影响展示，不触发重载。"""
    from filelock import FileLock
    if not isinstance(row_ids, list) or len(set(row_ids)) != len(row_ids):
        raise EditError('顺序必须是不重复的条目列表')
    position = {rid: i for i, rid in enumerate(row_ids)}
    plans = [(kind, *_file(root, kind)) for kind in ('legacy', 'direct') if _file(root, kind)[0].exists()]
    locks = [FileLock(str(path.with_suffix('.lock')), timeout=15) for _, path, _ in plans]
    for lock in locks:
        lock.acquire()
    try:
        loaded = [(kind, path, list_key, _read_raw(path)) for kind, path, list_key in plans]
        seen = {entry_id(kind, e.get('key', '')) for kind, _, list_key, data in loaded
                for e in data.get(list_key) or [] if isinstance(e, dict)}
        if seen != set(row_ids):
            raise EditError('条目列表与当前配置不一致，请刷新后再拖动')
        for kind, path, list_key, data in loaded:
            changed = False
            for e in data.get(list_key) or []:
                if isinstance(e, dict) and e.get('order') != position[entry_id(kind, e.get('key', ''))]:
                    e['order'] = position[entry_id(kind, e.get('key', ''))]
                    changed = True
            if changed:
                _validate(root, kind, data)
                _write_raw(path, data)
    finally:
        for lock in reversed(locks):
            lock.release()
    return {'saved': len(row_ids)}



def _page_state_path(root: Path) -> Path:
    """页面专用状态（分组段顺序），与机器人配置分开，机器人不读它。"""
    return root / 'wechat-bots-page.json'


def load_group_order(root: Path) -> list[str]:
    groups = _json(_page_state_path(root)).get('group_order')
    return [g for g in groups if isinstance(g, str)] if isinstance(groups, list) else []


def save_group_order(root: Path, groups: list[str]) -> dict:
    from filelock import FileLock
    if (not isinstance(groups, list) or any(not isinstance(g, str) or not g.strip() or len(g.strip()) > GROUP_MAX_CHARS
                                             for g in groups)):
        raise EditError(f'分组顺序必须是非空分组名列表（每个不超过 {GROUP_MAX_CHARS} 字）')
    groups = [g.strip() for g in groups]
    if len(set(groups)) != len(groups):
        raise EditError('分组名不能重复')
    path = _page_state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path.with_suffix('.lock')), timeout=15):
        data = _json(path)
        data['group_order'] = groups
        _write_raw(path, data)
    return {'group_order': groups}


# ---- 分组设置：组头设档位/智能体，组内聊天默认跟组 ----
#
# 组设置只存页面状态文件（机器人不读它），生效靠把值逐条写进成员自己的配置（照常走 update_entry，
# 档位因此记为手动值，人数变化不再覆盖）。「单独设置」= 成员当前值与组值不同，无需另存标记；
# 聊天里 /bot 命令改出的不同值同样算单独设置，组值再变也不覆盖它。

GROUP_FIELDS = ('trigger_mode', 'follow_minutes', 'agent', 'processor')


def group_field_applies(row: dict, field: str) -> bool:
    """agent 只对直连、processor 只对旧版；直连私聊固定全收，不跟组档位。"""
    if field == 'agent':
        return row['kind'] == 'direct'
    if field == 'processor':
        return row['kind'] == 'legacy'
    return not (row['kind'] == 'direct' and row.get('chat_type') == '私聊')


def load_group_settings(root: Path) -> dict[str, dict]:
    raw = _json(_page_state_path(root)).get('group_settings')
    if not isinstance(raw, dict):
        return {}
    return {g: {f: v for f, v in s.items() if f in GROUP_FIELDS}
            for g, s in raw.items() if isinstance(g, str) and isinstance(s, dict)}


def migrate_group_processors(root: Path) -> None:
    """Rename legacy group defaults without applying them over per-chat overrides."""
    def mutate(data):
        for settings in (data.get('group_settings') or {}).values():
            if isinstance(settings, dict) and 'processor' in settings:
                processor = settings.pop('processor')
                settings.setdefault('agent', 'cc' if processor == 'claude' else 'cx')
    _update_page_state(root, mutate)


def _update_page_state(root: Path, mutate) -> None:
    from filelock import FileLock
    path = _page_state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path.with_suffix('.lock')), timeout=15):
        data = _json(path)
        mutate(data)
        _write_raw(path, data)


def annotate_rows(rows: list[dict], settings: dict[str, dict]) -> list[dict]:
    """给每行加 overrides：组里设了值、本条值却不同的字段（页面显示「单独设置」标记）。"""
    for row in rows:
        group = settings.get(row.get('group', ''), {})
        row['overrides'] = [f for f, v in group.items()
                            if group_field_applies(row, f) and row['values'].get(f) != v]
    return rows


def _current_rows(root: Path) -> list[dict]:
    missing = root / '.no-model-settings'
    return build_rows(root, claude_settings=missing, codex_config=missing)


def _validate_group_name(name) -> str:
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > GROUP_MAX_CHARS:
        raise EditError(f'分组名须为 1-{GROUP_MAX_CHARS} 字')
    return name.strip()


def _known_groups(root: Path) -> list[str]:
    return [g for g in group_sequence(_current_rows(root), load_group_order(root)) if g]


def _apply(root: Path, rows: list[dict], field: str, value, reload) -> dict:
    """把 field=value 写进这些行；逐条失败（如正在处理不能换智能体）收集返回，不中断其他行；旧版至多重载一次。"""
    applied, failed, need_reload = 0, [], False
    for row in rows:
        try:
            result = update_entry(root, row['id'], field, value, reload=lambda: True)
        except EditError as exc:
            failed.append({'id': row['id'], 'name': row.get('name', ''), 'reason': str(exc)})
            continue
        applied += bool(result.get('changed'))
        need_reload = need_reload or 'reload' in result
    out = {'applied': applied, 'failed': failed}
    if need_reload:
        if reload is None:
            from backend.core.messaging.wechat_agent import request_wechat_agent_reload as reload
        out['reload'] = reload()
    return out


def set_group_setting(root: Path, group: str, field: str, value, *, reload=None) -> dict:
    """设置（value=None 为取消）组的一项；跟组的成员（当前值等于旧组值，或此前组未设这项）一起改。"""
    group = _validate_group_name(group)
    if field not in GROUP_FIELDS:
        raise EditError(f'字段 {field} 不能设在组上；可设：{"、".join(GROUP_FIELDS)}')
    if group not in _known_groups(root):
        raise EditError('分组不存在，请刷新')
    if value is not None and not _rules()['legacy' if field == 'processor' else 'direct'][field](value):
        raise EditError(f'字段 {field} 的取值不合法：{value!r}')
    previous: dict = {}

    def mutate(data):
        all_settings = data.setdefault('group_settings', {})
        own = all_settings.setdefault(group, {})
        previous.update(own)
        if value is None:
            own.pop(field, None)
        else:
            own[field] = value
        if not own:
            all_settings.pop(group, None)

    _update_page_state(root, mutate)
    if value is None:
        return {'applied': 0, 'failed': []}  # 取消组设置：成员保持现值
    followers = [r for r in _current_rows(root) if r['group'] == group and group_field_applies(r, field)
                 and (field not in previous or r['values'].get(field) == previous[field])]
    return _apply(root, followers, field, value, reload)


def reset_to_group(root: Path, row_id: str, field: str, *, reload=None) -> dict:
    """单条恢复跟组：把组值写回这条。"""
    row = next((r for r in _current_rows(root) if r['id'] == row_id), None)
    if row is None:
        raise EditError('条目不存在或已被移除，请刷新')
    group_settings = load_group_settings(root).get(row['group'], {})
    if field not in group_settings or not group_field_applies(row, field):
        raise EditError('该分组没有设置这一项')
    return _apply(root, [row], field, group_settings[field], reload)


def assign_group(root: Path, row_ids: list[str], group: str, *, reload=None) -> dict:
    """把若干条放进分组（'' 为移出）；进组即跟组：组上设了的项写进这些条。"""
    group = _validate_group_name(group) if group else ''
    if not isinstance(row_ids, list) or not row_ids or len(set(row_ids)) != len(row_ids):
        raise EditError('请先选择要放入分组的聊天')
    rows = {r['id']: r for r in _current_rows(root)}
    if any(rid not in rows for rid in row_ids):
        raise EditError('条目不存在或已被移除，请刷新')
    for rid in row_ids:
        update_entry(root, rid, 'group', group)
    if group and group not in load_group_order(root):
        _update_page_state(root, lambda d: d.__setitem__('group_order', [*load_group_order(root), group]))
    result = {'moved': len(row_ids), 'applied': 0, 'failed': []}
    for field, value in load_group_settings(root).get(group, {}).items():
        targets = [rows[rid] for rid in row_ids if group_field_applies(rows[rid], field)]
        part = _apply(root, targets, field, value, reload)
        result['applied'] += part['applied']
        result['failed'] += part['failed']
    return result


def rename_group(root: Path, old: str, new: str) -> dict:
    """改组名：成员的 group、分组顺序与组设置一起改；不触发重载。"""
    old, new = _validate_group_name(old), _validate_group_name(new)
    groups = _known_groups(root)
    if old not in groups:
        raise EditError('分组不存在，请刷新')
    if new == old:
        return {'renamed': 0}
    if new in groups:
        raise EditError(f'已有分组「{new}」')
    members = [r['id'] for r in _current_rows(root) if r['group'] == old]
    for rid in members:
        update_entry(root, rid, 'group', new)

    def mutate(data):
        data['group_order'] = [new if g == old else g for g in groups]
        settings = data.get('group_settings')
        if isinstance(settings, dict) and old in settings:
            settings[new] = settings.pop(old)

    _update_page_state(root, mutate)
    return {'renamed': len(members)}


def delete_group(root: Path, group: str) -> dict:
    """删分组：成员移到未分组（各自的值保持不变），组设置一并删掉。"""
    group = _validate_group_name(group)
    members = [r['id'] for r in _current_rows(root) if r['group'] == group]
    for rid in members:
        update_entry(root, rid, 'group', '')

    def mutate(data):
        data['group_order'] = [g for g in load_group_order(root) if g != group]
        if isinstance(data.get('group_settings'), dict):
            data['group_settings'].pop(group, None)

    _update_page_state(root, mutate)
    return {'ungrouped': len(members)}
