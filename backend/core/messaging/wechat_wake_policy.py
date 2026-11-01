"""所有旧版微信处理器共用的消息接入规则，按群三档触发（见 :mod:`.wechat_trigger`）。

点名：只认 @机器人与引用回复机器人；跟聊：点名后 follow_minutes 内由路由层的本地模型判是/否；
全收：每条都处理，明确 @ 或引用别人的除外。所有者私聊固定全收。机器人自身消息与拍一拍始终不能唤醒。
唤醒与业务权限互相独立；档位每次现读配置，修改即时生效。
"""
from __future__ import annotations

import time

from backend.core.messaging import wechat_trigger as trigger
from backend.core.messaging.wechat_pat import is_pat_event


def _aliases(hook: dict) -> list[str]:
    return hook.get('mention_aliases') or []


def _bot_ids(hook: dict) -> set[str]:
    return set(hook.get('mention_ids') or [hook['account_id']])


def trigger_mode(hook: dict) -> str:
    return 'all' if hook.get('kind') == 'owner_private' else trigger.trigger_settings(hook)[0]


def follow_seconds(hook: dict) -> int:
    """Follow window length; only the 跟聊 mode keeps one."""
    return trigger.trigger_settings(hook)[1] * 60 if trigger_mode(hook) == 'follow' else 0


def is_hard(event: dict, hook: dict) -> bool:
    """点名：原生 @ 机器人（含开头 @别名）或引用回复机器人的消息。"""
    if event.get('sender_id') == hook['account_id']:
        return False
    return any(trigger.addressed_to_bot(event, bot, _aliases(hook)) for bot in _bot_ids(hook))


def addresses_other(event: dict, hook: dict) -> bool:
    """明确 @ 或引用了别人而未点名机器人，不因身份或跟进窗口接管。"""
    if is_hard(event, hook):
        return False
    return trigger.addressed_to_other(event, hook['account_id'], _aliases(hook))


def wake_messages(messages: list[dict], hook: dict) -> list[dict]:
    """能直接发起请求的消息：点名，或全收档的非他人消息。"""
    mode = trigger_mode(hook)
    return [m for m in messages if m.get('sender_id') != hook['account_id'] and not addresses_other(m, hook)
            and not is_pat_event(m) and (is_hard(m, hook) or mode == 'all')]


def admit_messages(messages: list[dict], hook: dict, state: dict) -> bool:
    """新请求的通用门控。跟聊档窗口内的未点名消息由路由层先判是/否；未开路由时窗口内直接接收。"""
    if wake_messages(messages, hook):
        return True
    if trigger_mode(hook) != 'follow':
        return False
    if not any(m.get('sender_id') != hook['account_id'] and not addresses_other(m, hook) and not is_pat_event(m)
               for m in messages):
        return False
    return state.get('awake_until', 0) >= time.time()
