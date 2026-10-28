"""所有微信处理器共用的消息接入规则，唤醒与业务权限互相独立。

default 的正数跟进窗口约束所有成员，0 保持历史所有者优先/持续跟进行为；mentions 每次新请求要求 @；
all_members 允许任何成员直接发起。机器人自身消息始终不能唤醒。
"""
from __future__ import annotations

import re
import time


def is_hard(event: dict, hook: dict) -> bool:
    """原生 @ 元数据优先；文本兼容只匹配开头的完整 @ 名称。"""
    if event.get('sender_id') == hook['account_id']:
        return False
    if set(event.get('mentions') or []) & set(hook.get('mention_ids') or [hook['account_id']]):
        return True
    if event.get('mentions'):
        return False  # 原生收件人权威高于文本昵称。
    text = event.get('text', '')
    sender = event.get('sender_id', '')
    if sender and text.startswith(sender + ':\n'):
        text = text[len(sender) + 2:]
    return any(re.match(r'^@' + re.escape(alias) + r'(?:\s|[，,:：]|$)', text)
               for alias in hook.get('mention_aliases') or [])


def addresses_other(event: dict, hook: dict) -> bool:
    """明确 @ 真人而未 @ 机器人，不因身份或跟进窗口接管。"""
    if is_hard(event, hook):
        return False
    text = str(event.get('text') or '')
    sender = event.get('sender_id', '')
    if sender and text.startswith(sender + ':\n'):
        text = text[len(sender) + 2:]
    return bool(event.get('mentions')) or text.lstrip().startswith('@')


def wake_messages(messages: list[dict], hook: dict) -> list[dict]:
    """返回能发起请求的消息；所有者不能绕过正数跟进窗口或明确 @ 模式。"""
    mode = hook.get('wake_mode', 'default')
    return [m for m in messages if m.get('sender_id') != hook['account_id'] and not addresses_other(m, hook) and (
        hook.get('kind') == 'owner_private' or is_hard(m, hook) or mode == 'all_members'
        or (mode == 'default' and not hook.get('followup_seconds', 0)
            and m.get('sender_id') in hook.get('priority_sender_ids', [])))]


def admit_messages(messages: list[dict], hook: dict, state: dict) -> bool:
    """新请求的通用门控；正在执行的请求如何接受补充由执行器负责。"""
    if not any(m.get('sender_id') != hook['account_id'] and not addresses_other(m, hook) for m in messages):
        return False
    if wake_messages(messages, hook):
        return True
    if hook.get('wake_mode') == 'mentions':
        return False
    window = hook.get('followup_seconds', 0)
    return (bool(state.get('thread_id')) if window == 0
            else state.get('awake_until', 0) >= time.time())
