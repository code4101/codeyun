"""Engineering commands such as /status: recognized and answered without any model.

Recognition runs inside AgentStore.ingest, so a command event is owned by the
command layer in the same transaction that makes it visible; hook readers
exclude command_inbox. Commands work in every chat of a robot account, whether
or not a hook exists. Sending is not idempotent: sending/uncertain rows are
never retried automatically.
"""
from __future__ import annotations

from datetime import datetime
import logging
import re
import time

logger = logging.getLogger(__name__)

ACTIONS = {'help', 'status', 'bot'}
ALLOW = {'owner', 'members'}
ACTION_DESCRIPTIONS = {
    'help': '列出可用命令',
    'status': '查看本聊天机器人状态；/status all 查看全部',
    'bot': '开关本聊天 AI 机器人：on [范围]、off、mode default|mentions|all、reset',
}
DEFAULT_COMMANDS = {'prefix': '/', 'items': [
    {'name': 'help', 'aliases': ['帮助'], 'action': 'help', 'allow': 'members', 'desc': ACTION_DESCRIPTIONS['help']},
    {'name': 'status', 'aliases': ['状态'], 'action': 'status', 'allow': 'members', 'desc': ACTION_DESCRIPTIONS['status']},
    {'name': 'bot', 'aliases': [], 'action': 'bot', 'allow': 'owner', 'desc': ACTION_DESCRIPTIONS['bot']},
]}
COMMAND_REPLY_LIMIT = 800
WAKE_MODES = {'点名': 'mention', 'mention': 'mention', '跟聊': 'follow', 'follow': 'follow', '全收': 'all', 'all': 'all'}
_MENTION = re.compile(r'^@[^\s，,:：]+[\s，,:：]*')


def commands_config(config: dict) -> dict:
    return config.get('commands') or DEFAULT_COMMANDS


def validate_commands(commands) -> None:
    """Reject ambiguous or unsupported command configuration before saving."""
    if not isinstance(commands, dict) or set(commands) - {'prefix', 'items'}:
        raise ValueError('commands accepts prefix and items')
    prefix = commands.get('prefix', '/')
    if not isinstance(prefix, str) or not prefix or re.search(r'\s', prefix):
        raise ValueError('commands.prefix must be a non-empty string without spaces')
    items = commands.get('items')
    if not isinstance(items, list) or not items:
        raise ValueError('commands.items must be a non-empty list')
    seen = set()
    for item in items:
        if not isinstance(item, dict) or set(item) - {'name', 'aliases', 'action', 'allow', 'desc'}:
            raise ValueError('command item accepts name, aliases, action, allow, desc')
        aliases = item.get('aliases', [])
        if not isinstance(aliases, list):
            raise ValueError('command aliases must be a list')
        for word in [item.get('name'), *aliases]:
            if not isinstance(word, str) or not word or re.search(r'\s', word):
                raise ValueError('command name/alias must be a non-empty word')
            if word.casefold() in seen:
                raise ValueError(f'Duplicate command name or alias: {word}')
            seen.add(word.casefold())
        if item.get('action') not in ACTIONS:
            raise ValueError(f"Invalid command action: {item.get('action')}")
        if item.get('allow', 'members') not in ALLOW:
            raise ValueError(f"Invalid command allow: {item.get('allow')}")
        if 'desc' in item and not isinstance(item['desc'], str):
            raise ValueError('command desc must be a string')


def _find_item(commands: dict, word: str) -> dict | None:
    for item in commands.get('items', []):
        if word.casefold() in {w.casefold() for w in [item['name'], *item.get('aliases', [])]}:
            return item
    return None


def parse_command(event: dict, account_id: str, commands: dict | None) -> dict | None:
    """Return {'name','action','allow','args'} for a registered command, else None."""
    commands = commands or DEFAULT_COMMANDS
    sender = event.get('sender_id') or ''
    if event.get('message_type') not in (1, '1') or not sender or sender == account_id:
        return None
    text = str(event.get('text') or '')
    if text.startswith(sender + ':\n'):
        text = text[len(sender) + 2:]
    text = text.strip()
    while True:
        stripped = _MENTION.sub('', text, count=1).strip()
        if stripped == text:
            break
        text = stripped
    prefix = commands.get('prefix', '/')
    if not text.startswith(prefix):
        return None
    parts = text[len(prefix):].split()
    if not parts or not text[len(prefix):][:1].strip():
        return None  # "/ status" is not a command.
    item = _find_item(commands, parts[0])
    if item is None:
        return None
    return {'name': item['name'], 'action': item['action'], 'allow': item.get('allow', 'members'),
            'args': parts[1:]}


def command_matcher(account_id: str, config: dict):
    commands = commands_config(config)
    try:
        from backend.core.messaging.wechat_direct.commands import NOT_DIRECT, direct_matcher
        direct = direct_matcher(account_id)
    except Exception as exc:  # 直连配置损坏不能影响旧命令
        logger.warning('WeChat direct command matcher unavailable: %s', exc)
        return lambda event: parse_command(event, account_id, commands)

    def match(event):
        result = direct(event)  # 只接管直连聊天，其余聊天沿用旧识别
        return parse_command(event, account_id, commands) if result is NOT_DIRECT else result
    return match


def _owner() -> str:
    from backend.core.messaging.wechat_agent import OWNER_ACCOUNT
    return OWNER_ACCOUNT


def permitted(item: dict, sender_id: str, account_id: str) -> bool:
    if sender_id == account_id:
        return False
    return sender_id == _owner() if item.get('allow', 'members') == 'owner' else True


def _fmt(ts) -> str:
    if not ts:
        return '无'
    from backend.core.messaging.wechat_sessions import SHANGHAI
    return datetime.fromtimestamp(ts, SHANGHAI).strftime('%m-%d %H:%M')


def _command_list(commands: dict, sender_id: str, account_id: str) -> list[str]:
    prefix = commands.get('prefix', '/')
    lines = []
    for item in commands.get('items', []):
        if not permitted(item, sender_id, account_id):
            continue
        aliases = '、'.join(prefix + a for a in item.get('aliases', []))
        desc = item.get('desc') or ACTION_DESCRIPTIONS.get(item['action'], '')
        lines.append(prefix + item['name'] + (f'（{aliases}）' if aliases else '') + (f'：{desc}' if desc else ''))
    return lines


def _hook_state(service, hook: dict) -> dict:
    try:
        return service.store.hook(hook['key'])
    except KeyError:
        return {}


def _hook_summary_line(service, hook: dict) -> tuple[bool, str]:
    state = _hook_state(service, hook)
    status = state.get('status', '未知')
    line = (f"{hook.get('name') or hook['key']}：{status}，最近消息 "
            f"{_fmt(service.store.chat_last_message_at(hook['account_id'], hook['chat_id']))}，"
            f"最近回复 {_fmt(service.store.last_sent_reply_at(hook['key']))}")
    return status == 'failed', line


def _status_all(service, account_id: str) -> str:
    rows = [_hook_summary_line(service, h) for h in service.config.get('hooks', []) if h['account_id'] == account_id]
    rows.sort(key=lambda r: not r[0])  # failed first, stable otherwise
    return '\n'.join(['全部机器人状态：', *[r[1] for r in rows]] if rows else ['未配置任何 AI 机器人'])


def _heartbeat(service) -> float | None:
    return service.last_poll_at or (service.store.get_meta('listener') or {}).get('last_poll_at')


def action_status(service, account_id: str, row: dict, commands: dict) -> str:
    chat_id, sender = row['chat_id'], row['sender_id']
    hook = next((h for h in service.config.get('hooks', [])
                 if h['account_id'] == account_id and h['chat_id'] == chat_id), None)
    owner = sender == _owner()
    if (hook and hook.get('kind') == 'owner_private' and owner) or (owner and row['args'][:1] == ['all']):
        return _status_all(service, account_id)
    if hook is None:
        available = '、'.join(_command_list(commands, sender, account_id))
        return f'本聊天未开启 AI 机器人，可用命令：{available}\n服务心跳：{_fmt(_heartbeat(service))}'
    state = _hook_state(service, hook)
    lines = [f"机器人：{hook.get('name') or hook['key']}",
             f"处理器：{hook.get('processor', 'codex')}",
             f"触发档位：{_mode_label(hook)}",
             f"启用：{'是' if hook.get('enabled', True) else '否'}",
             f"状态：{state.get('status', '未知')}"]
    if state.get('last_error'):
        lines.append(f"最近错误：{str(state['last_error'])[:200]}")
    if state.get('retry_at'):
        lines.append(f"重试时间：{_fmt(state['retry_at'])}")
    lines.append(f"最近消息：{_fmt(service.store.chat_last_message_at(account_id, chat_id))}")
    lines.append(f"最近成功回复：{_fmt(service.store.last_sent_reply_at(hook['key']))}")
    return '\n'.join(lines)


def _mode_label(hook: dict) -> str:
    from backend.core.messaging.wechat_trigger import MODE_LABELS, trigger_settings
    mode, minutes = trigger_settings(hook)
    return f'{MODE_LABELS[mode]}（{minutes} 分钟）' if mode == 'follow' else MODE_LABELS[mode]


def _update_hook(service, account_id: str, chat_id: str, **changes) -> dict:
    """Optimistic config write; the running service follows without restart."""
    from backend.core.messaging.wechat_agent import load_config, save_config
    old = load_config()
    hooks = [{**h, **changes} if h['account_id'] == account_id and h['chat_id'] == chat_id else h
             for h in old.get('hooks', [])]
    service.apply_config(save_config({**old, 'hooks': hooks}, expected_config=old))
    return next(h for h in service.config['hooks'] if h['account_id'] == account_id and h['chat_id'] == chat_id)


def _create_hook(service, account_id: str, row: dict, scope: str) -> str:
    if service.store.get_meta('wechat_runtime') == 'direct':
        from backend.core.messaging.wechat_direct.runtime import ensure_direct_runtime
        from backend.core.messaging.wechat_direct import config as direct
        runtime = ensure_direct_runtime(service)
        reply = runtime.register(account_id, row, agent='cx')
        current = direct.load_config()
        import copy
        updated = copy.deepcopy(current)
        chat = direct.find_chat(account_id, row['chat_id'], updated)
        if chat:
            chat['role'] = scope
            direct.save_config(updated, expected_config=current)
        return reply
    from backend.core.messaging.wechat_agent import load_config, save_config
    from backend.core.messaging.wechat_group_registration import (build_group_hook, chat_display_name,
                                                                  request_reload_if_required)
    chat_id = row['chat_id']
    if not re.fullmatch(r'\d+@chatroom', chat_id):
        return '私聊暂不支持开启'
    from backend.core.messaging.wechat_group_registration import event_member_count
    hook = build_group_hook(account_id, chat_id, chat_display_name(service.source(account_id), chat_id), scope,
                            registration_message_id=row['event']['message_id'],
                            member_count=event_member_count(row['event']))
    old = load_config()
    service.apply_config(save_config({**old, 'hooks': [*old.get('hooks', []), hook]}, expected_config=old))
    # Anchored at the command itself, which hooks never read: no backlog replay.
    service.store.ensure_hook(hook['key'], account_id, chat_id, start_message_id=hook['registration_message_id'])
    service.store.set_meta('group_registration_reload_required', True)
    request_reload_if_required(service)
    return f'已开启（范围：{scope}），正在重载，空闲后生效'


def action_bot(service, account_id: str, row: dict, commands: dict) -> str:
    prefix = commands.get('prefix', '/')
    name = next((i['name'] for i in commands.get('items', []) if i['action'] == 'bot'), 'bot')
    usage = (f'子命令：{prefix}{name} on [范围说明]、{prefix}{name} off、'
             f'{prefix}{name} mode 点名|跟聊|全收 [跟聊分钟]、{prefix}{name} reset')
    chat_id, args = row['chat_id'], row['args']
    hook = next((h for h in service.config.get('hooks', [])
                 if h['account_id'] == account_id and h['chat_id'] == chat_id), None)
    sub = args[0].lower() if args else ''
    if not sub:
        state = '未开启' if hook is None else '已开启' if hook.get('enabled', True) else '已关闭'
        mode = f"，触发档位 {_mode_label(hook)}" if hook else ''
        return f'本聊天 AI 机器人：{state}{mode}\n{usage}'
    if sub == 'on':
        if hook is None:
            return _create_hook(service, account_id, row, ' '.join(args[1:]) or '通用助手')
        if hook.get('enabled', True):
            return '本聊天 AI 机器人已是开启状态'
        _update_hook(service, account_id, chat_id, enabled=True)
        return '已开启'
    if hook is None:
        return f'本聊天未开启 AI 机器人；可用 {prefix}{name} on [范围说明] 开启'
    if sub == 'off':
        if not hook.get('enabled', True):
            return '本聊天 AI 机器人已是关闭状态'
        _update_hook(service, account_id, chat_id, enabled=False)
        return '已关闭；关闭期间的新消息在重新开启后不会补处理，进行中的回合会完成'
    if sub == 'mode' and len(args) in (2, 3) and args[1].lower() in WAKE_MODES and (len(args) == 2 or args[2].isdigit()):
        changes = {'trigger_mode': WAKE_MODES[args[1].lower()], 'trigger_manual': True}
        if len(args) == 3:
            changes['follow_minutes'] = int(args[2])
        try:
            hook = _update_hook(service, account_id, chat_id, **changes)
        except ValueError as exc:
            return f'未修改：{exc}'
        return f'已改为{_mode_label(hook)}，下一条消息起生效'
    if sub == 'reset':
        reason = service.store.reset_failed_hook(hook['key'])
        return '已重置为空闲，下一条消息起恢复处理' if reason is None else f'未重置：{reason}'
    return usage


def run_action(service, account_id: str, row: dict, item: dict, commands: dict) -> str:
    action = item['action']
    if action == 'help':
        return '可用命令：\n' + '\n'.join(_command_list(commands, row['sender_id'], account_id))
    if action == 'status':
        return action_status(service, account_id, row, commands)
    return action_bot(service, account_id, row, commands)


_NOT_DIRECT, _ASYNC = object(), object()


def _direct_command(service, account_id: str, row: dict):
    """直连聊天的命令和任意聊天的 /bot direct 交给直连层；其余返回 _NOT_DIRECT 走旧流程。"""
    try:
        from backend.core.messaging.wechat_direct import commands as direct_commands
        if not direct_commands.owns(account_id, row):
            return _NOT_DIRECT
    except Exception as exc:  # 直连配置损坏不能影响旧命令
        logger.warning('WeChat direct command ownership unavailable: %s', exc)
        return _NOT_DIRECT
    try:
        from backend.core.messaging.wechat_direct.runtime import ensure_direct_runtime
        result = direct_commands.handle(ensure_direct_runtime(service), account_id, row)
    except Exception as exc:
        logger.warning('WeChat direct command %s failed: %s', row['seq'], exc)
        return f'命令执行失败：{type(exc).__name__}'
    return _ASYNC if result is direct_commands.ASYNC else result


def process_commands(service, account_id: str) -> list[int]:
    """Execute pending commands once each; denied commands stay silent."""
    from backend.core.messaging.wechat_delivery import split_wechat_text
    commands = commands_config(service.config)
    handled = []
    for row in service.store.pending_commands(account_id):
        seq = row['seq']
        direct = _direct_command(service, account_id, row)
        if direct is _NOT_DIRECT:
            item = _find_item(commands, row['name'])
            if item is None or not permitted(item, row['sender_id'], account_id):
                direct = None
        if direct is None:
            service.store.transition_command(seq, 'pending', 'denied')
            handled.append(seq)
            continue
        if direct is _ASYNC:
            handled.append(seq)  # 直连后台执行器（/btw、/bot role、/full）负责发送和状态
            continue
        try:
            text = (run_action(service, account_id, row, item, commands) if direct is _NOT_DIRECT
                    else direct)[:COMMAND_REPLY_LIMIT]
        except Exception as exc:
            # Nothing has been sent yet, so a short failure notice is safe and
            # later commands are not blocked by one broken action.
            logger.warning('WeChat command %s action failed: %s', seq, exc)
            service.store.set_meta(f'command_failure:{seq}', {'at': time.time(), 'name': row['name'],
                                   'error_type': type(exc).__name__, 'error': str(exc)[:2000]})
            text = f'命令执行失败：{type(exc).__name__}'
        if not service.store.transition_command(seq, 'pending', 'sending', reply=text):
            continue  # Another sweep owns it.
        sender = service.sender
        if sender is None:
            from pyxllib.autogui.weixin4_instrumentation import send_text
            sender = send_text
        receipts = []
        try:
            for part in split_wechat_text(text, COMMAND_REPLY_LIMIT):
                receipts.append(sender(row['chat_id'], part, sender_account_id=account_id))
        except Exception as exc:
            logger.warning('WeChat command %s send uncertain: %s', seq, exc)
            service.store.transition_command(seq, 'sending', 'uncertain',
                                             receipt={'error': str(exc), 'sent_parts': len(receipts), 'at': time.time()})
        else:
            service.store.transition_command(seq, 'sending', 'done',
                                             receipt=receipts[0] if len(receipts) == 1 else {'parts': receipts})
        handled.append(seq)
    return handled
