"""直连聊天的工程命令：识别（ingest 事务内）和执行。旧 hook 与未登记聊天沿用 wechat_commands。

工程指令与 AI 对话的点名／跟聊／全收档位独立。已登记群里，裸命令给各机器人；
显式 @ 时只由被点名的账号执行。未登记群仍须原生 @ 才执行登记等命令。
/btw、/bot role 是显式模型命令，由 DirectRuntime 的后台执行器收尾。
"""
from __future__ import annotations

from pathlib import Path
import re
import uuid

from backend.core.messaging.wechat_commands import parse_command, _fmt
from backend.core.messaging.wechat_direct import diary
from backend.core.messaging.wechat_trigger import mentions_bot

ASYNC = object()  # 已交给后台执行器，命令行状态由执行器推进
NOT_DIRECT = object()
DIRECT_COMMANDS = {'prefix': '/', 'items': [
    {'name': 'help', 'aliases': ['帮助'], 'action': 'help', 'allow': 'members'},
    {'name': 'status', 'aliases': ['状态'], 'action': 'status', 'allow': 'members'},
    {'name': 'full', 'aliases': [], 'action': 'full', 'allow': 'members'},
    {'name': 'btw', 'aliases': [], 'action': 'btw', 'allow': 'members'},
    {'name': 'new', 'aliases': [], 'action': 'new', 'allow': 'owner'},
    {'name': 'retry', 'aliases': ['重试'], 'action': 'retry', 'allow': 'owner'},
    {'name': 'bot', 'aliases': [], 'action': 'bot', 'allow': 'owner'},
]}
HELP_TEXT = """直连机器人命令（已登记群可直接输入，@ 可指定机器人）：
/status 查看状态和进度
/full 上一轮回复全文
/btw 问题 插话提问，不打断主线
/new 换新会话（仅主人）
/retry [任务编号] 重新处理失败任务，保留原消息和附件（仅主人）
/bot 查看配置；/bot on|off；/bot role 说明；/bot cwd 路径；/bot name 称呼；/bot agent cx|dot（仅主人）
/bot mode 点名|跟聊|全收 [跟聊分钟]：触发档位（仅主人）"""
MODE_USAGE = '用法：/bot mode 点名|跟聊|全收 [跟聊分钟 1–1440]'
MODE_NAMES = {'点名': 'mention', 'mention': 'mention', '跟聊': 'follow', 'follow': 'follow', '全收': 'all', 'all': 'all'}
AGENT_USAGE = '用法：/bot agent cx|dot（cx=Codex，dot=Codex Dot）'
_MENTION = re.compile(r'^@[^\s，,:：]+[\s，,:：]*')


def _owner() -> str:
    from backend.core.messaging.wechat_agent import OWNER_ACCOUNT
    return OWNER_ACCOUNT


def command_for_bot(event: dict, chat: dict) -> bool:
    """Native recipients outrank text aliases; a quotation is not a command recipient."""
    if not (event.get('mentions') or leading_mention_name(event)):
        return True
    return mentions_bot(event, chat['account_id'], [chat['bot_name'], *chat.get('aliases', [])])


def direct_matcher(account_id: str, config: dict | None = None):
    """返回 event -> 命令 | None | NOT_DIRECT。只在直连聊天里接管识别。"""
    if config is None:
        from backend.core.messaging.wechat_direct.config import load_config
        config = load_config()
    chats = {c['chat_id']: c for c in config['chats'] if c['account_id'] == account_id}

    def match(event):
        chat = chats.get(event.get('chat_id'))
        if chat is None:
            return NOT_DIRECT
        if diary.matches_dash(chat, event):
            return {'name': diary.DASH_COMMAND, 'args': []}
        if not command_for_bot(event, chat):
            return None
        return parse_command(event, account_id, DIRECT_COMMANDS)
    return match


def body_after_command(event: dict) -> str:
    """命令后的原文（保留空白），用于 /btw 问题、/bot role 说明。"""
    text = str(event.get('text') or '')
    sender = event.get('sender_id') or ''
    if sender and text.startswith(sender + ':\n'):
        text = text[len(sender) + 2:]
    text = text.strip()
    while True:
        stripped = _MENTION.sub('', text, count=1).strip()
        if stripped == text:
            break
        text = stripped
    return re.sub(r'^/\S+(?:\s+(?:role|direct))?', '', text, count=1).strip()


def leading_mention_name(event: dict) -> str | None:
    text = str(event.get('text') or '')
    sender = event.get('sender_id') or ''
    if sender and text.startswith(sender + ':\n'):
        text = text[len(sender) + 2:]
    found = re.match(r'^@([^\s ，,:：]+)', text.strip())
    return found.group(1) if found else None


def owns(account_id: str, row: dict) -> bool:
    """该命令是否由直连层处理：直连聊天里的命令，或任意聊天里的 /bot direct。"""
    from backend.core.messaging.wechat_direct.config import find_chat
    if find_chat(account_id, row['chat_id']):
        return True
    return row['name'] in {'help', 'status', 'bot'}


def handle(runtime, account_id: str, row: dict):
    """返回回复文本；None 表示静默拒绝；ASYNC 表示已交给后台执行器。"""
    from backend.core.messaging.wechat_direct import config as direct_config
    chat = direct_config.find_chat(account_id, row['chat_id'])
    sender, event = row['sender_id'], row['event']
    owner = sender == _owner()
    from backend.core.messaging.wechat_direct.security import rejection_reason
    if rejection_reason({**event, 'sender_id': sender}):
        return None  # /btw 等入口同样不能把越权指令送入模型
    if chat is None:
        group = row['chat_id'].endswith('@chatroom')
        if group and account_id not in (event.get('mentions') or []):
            return None  # 未登记的群没有可核验的本地别名，须使用原生 @。
        if row['name'] == 'help':
            return HELP_TEXT
        if row['name'] == 'status':
            return runtime.status_all() if owner and row['args'] == ['all'] else '本聊天尚未登记机器人'
        if not owner:
            return None
        if not row['args'] or row['args'][0].lower() not in {'on', 'direct'}:
            return '可用 /bot on [职责说明] 开启机器人'
        agent, role = split_agent(body_after_command(event))
        if row['args'][0].lower() == 'on':
            agent, role = split_agent(' '.join(row['args'][1:]))
        return runtime.register(account_id, row, role=role, agent=agent)
    item = next((i for i in DIRECT_COMMANDS['items'] if i['name'] == row['name']), None)
    if item is None or (item['allow'] == 'owner' and not owner) or sender == account_id or not command_for_bot(event, chat):
        return None
    action, args = item['action'], row['args']
    if action == 'help':
        return HELP_TEXT
    if action == 'status':
        return runtime.status_all() if owner and args == ['all'] else runtime.status_text(chat)
    if action == 'full':
        return runtime.send_full(chat, row)
    if action == 'btw':
        question = body_after_command(event)
        return runtime.submit_btw(chat, row, question) if question else '用法：/btw 问题'
    if action == 'new':
        runtime.cancel_turn(chat['key'])
        update_chat(chat['key'], session_id=str(uuid.uuid4()))
        return '已换新会话，下一条消息起使用新会话'
    if action == 'retry':
        if len(args) > 1 or args and (len(args[0]) > 19 or not args[0].isascii()
                                     or not args[0].isdigit() or not 0 < int(args[0]) < 2**63):
            return '用法：/retry [失败任务编号]'
        return runtime.retry_turn(chat, int(args[0]) if args else None)
    sub = args[0].lower() if args else ''
    if not sub:
        return (f"直连机器人：{'已启用' if chat['enabled'] else '已关闭'}\n称呼：{chat['bot_name']}\n"
                f"智能体：{chat.get('agent', 'cx')}\n工作目录：{chat['cwd']}\n职责：{chat['role'] or '未设'}")
    if sub in {'on', 'off'}:
        enabled = sub == 'on'
        if chat['enabled'] == enabled:
            return f"已是{'开启' if enabled else '关闭'}状态"
        if not enabled:
            runtime.cancel_turn(chat['key'])
        else:
            runtime.skip_disabled(chat)
        update_chat(chat['key'], enabled=enabled)
        return '已开启' if enabled else '已关闭；执行中的一轮已停止'
    if sub == 'direct':
        return '本聊天已是直连机器人'
    if sub == 'cwd' and len(args) >= 2:
        path = ' '.join(args[1:])
        if not Path(path).is_dir():
            return f'目录不存在：{path}'
        update_chat(chat['key'], cwd=str(Path(path).resolve()))
        return f'工作目录已设为 {Path(path).resolve()}'
    if sub == 'mode':
        return set_mode(runtime, chat, args[1:])
    if sub == 'agent':
        return switch_agent(runtime, chat, args[1].lower() if len(args) == 2 else '')
    if sub == 'name' and len(args) >= 2:
        update_chat(chat['key'], bot_name=' '.join(args[1:]))
        return f"称呼已设为 {' '.join(args[1:])}"
    if sub == 'role':
        description = body_after_command(event)
        return runtime.submit_role(chat, row, description) if description else '用法：/bot role 职责说明'
    return HELP_TEXT


def split_agent(text: str) -> tuple[str, str]:
    """/bot direct [cx|dot] [职责说明]：开头是 cx/dot 时取作智能体，其余是职责说明；缺省 cx。"""
    first, _, rest = text.partition(' ')
    from backend.core.messaging.wechat_direct.config import AGENTS
    return (first.lower(), rest.strip()) if first.lower() in AGENTS else ('cx', text)


def set_mode(runtime, chat: dict, args: list[str]) -> str:
    """写入触发档位（下一条消息起生效）；跟聊档按新时长从现在起计满，其他档关闭唤醒窗口。"""
    from backend.core.messaging.wechat_trigger import MODE_LABELS, trigger_settings
    if not args or len(args) > 2 or args[0].lower() not in MODE_NAMES or (len(args) == 2 and not args[1].isdigit()):
        return MODE_USAGE
    changes = {'trigger_mode': MODE_NAMES[args[0].lower()], 'trigger_manual': True}
    if len(args) == 2:
        changes['follow_minutes'] = int(args[1])
    try:
        mode, minutes = trigger_settings({**chat, **changes})
    except ValueError:
        return MODE_USAGE
    update_chat(chat['key'], **changes)
    runtime.reset_wake(chat['key'], minutes if mode == 'follow' else 0)
    return f"触发档位已设为{MODE_LABELS[mode]}" + (f'（{minutes} 分钟）' if mode == 'follow' else '')


def switch_agent(runtime, chat: dict, agent: str) -> str:
    """切换智能体并换新会话（不同运行时的会话 id 互不通用）。正在处理的一轮不打断：先拒绝，等它结束或 /new 后再切。"""
    from backend.core.messaging.wechat_direct.config import AGENTS
    if agent not in AGENTS:
        return AGENT_USAGE
    if chat.get('agent', 'cx') == agent:
        return f'已经是 {agent}'
    if runtime.is_busy(chat['key']):
        return '正在处理上一条消息，等它结束后再切换；也可以先发 /new 停掉这一轮'
    update_chat(chat['key'], agent=agent, session_id=str(uuid.uuid4()), **({'peer': ''} if agent == 'dot' else {}))
    return f'已切换到 {agent}，从下一条消息起用新会话'


def update_chat(key: str, **changes) -> dict:
    from backend.core.messaging.wechat_direct import config as direct_config
    for _ in range(3):
        current = direct_config.load_config()
        chats = [{**c, **changes} if c['key'] == key else c for c in current['chats']]
        try:
            return direct_config.save_config({**current, 'chats': chats}, expected_config=current)
        except RuntimeError:
            continue
    raise RuntimeError('direct.json 并发更新，请重试')


_FAILURE_REASONS = [  # (匹配错误文本的正则, 大白话原因)；按顺序取第一个命中
    (re.compile(r'发送结果不确定'), '回复可能没发出去，没有自动重发'),
    (re.compile(r'resource_busy'), '桌面正被其他任务占用'),
    (re.compile(r'SetCursorPos|native_input_failed|different_windows_session|different_input_desktop|'
                r'input_desktop_unavailable|激活.*窗口|定位鼠标|定位微信托盘', re.I), '微信桌面操作失败'),
    (re.compile(r'附件|原件|文件材料|原消息|归档不完整|等待超过|多个历史任务'), '原消息或附件未准备好'),
    (re.compile(r'401|403|authenticat|invalid api key|oauth|log ?in', re.I), '智能体登录或授权失效'),
    (re.compile(r'credit|billing|usage limit|quota|rate limit', re.I), '智能体额度用完了'),
    (re.compile(r'max_output_tokens|output token', re.I), '回复太长，被截断了'),
    (re.compile(r'stalled', re.I), '长时间没有动静，已自动停止'),
    (re.compile(r'\b(499|5\d\d)\b|overloaded|reconnect|econn|timeout|timed out|socket|network|connection',
                re.I), '接口持续不稳定，原会话重试未成功'),
    (re.compile(r'FileNotFound|not found|spawn|启动', re.I), '没能启动智能体'),
]


def failure_reason(error: str | None) -> str:
    text = str(error or '')
    return next((reason for pattern, reason in _FAILURE_REASONS if pattern.search(text)), '处理出错')


def _minutes(seconds: float) -> int:
    return max(0, int(seconds // 60))


def status_lines(chat: dict, latest: dict | None, live: dict | None, *, now: float,
                 wake: dict | None = None) -> list[str]:
    """/status 的业务视图：不显示会话 id、职责预设、续流计数和代数，也不出现原始 JSON。"""
    lines = [f"直连机器人：{chat['title']}（{'已启用' if chat['enabled'] else '已关闭'}）",
             f"智能体：{chat.get('agent', 'cx')}", f"工作目录：{chat['cwd']}"]
    if wake is not None:  # 私聊、两人群不显示
        lines.append('唤醒已关闭' if not wake['enabled'] else
                     f"唤醒中，还剩 {wake['remaining_minutes']} 分钟" if wake['remaining_minutes'] > 0 else '未唤醒（@ 唤醒）')
    if live:
        if live.get('phase') == 'judging':
            lines.append('状态：' + live['latest'])
            return lines
        if live.get('phase') == 'preparing':
            lines.append(f"状态：正在准备附件原件，已等待 {_minutes(live['elapsed_seconds'])} 分钟")
            return lines
        lines.append(f"状态：处理中，已跑 {_minutes(live['elapsed_seconds'])} 分钟，"
                     f"{_minutes(live['idle_seconds'])} 分钟前还有动静")
        if live.get('relays'):
            lines.append('接口不稳定，正在续流')
        if live.get('latest'):
            lines.append(f"最新进展：{live['latest']}")
        return lines
    status = (latest or {}).get('status')
    at = _fmt((latest or {}).get('finished') or (latest or {}).get('started'))
    if status == 'replied':
        lines.append(f'状态：空闲，上次回复 {at}')
    elif status == 'failed':
        reason = failure_reason(latest.get('error'))
        lines.append(f'状态：已完成（{at}），但{reason}' if reason.startswith('回复可能')
                     else f'状态：失败（{at}），{reason}')
    elif status == 'interrupted':
        lines.append(f'状态：已停止（{at}）')
    elif status == 'running':
        lines.append(f"状态：处理中，{_fmt(latest.get('last_event_at') or latest.get('started'))} 还有动静")
        if latest.get('latest'):
            lines.append(f"最新进展：{latest['latest']}")
    else:
        lines.append('状态：空闲，还没有回复过')
    if status in {'failed', 'interrupted'} and latest.get('request_seqs'):
        lines.append(f"任务 {latest['id']}；主人可用 /retry 重试")
    return lines
