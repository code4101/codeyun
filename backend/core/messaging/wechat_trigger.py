"""微信机器人触发三档：点名 / 跟聊 / 全收，旧版 hook 与直连共用的纯判定。

- mention（点名）：只认 @机器人，或引用回复机器人发的消息。
- follow（跟聊）：被点名后 follow_minutes 分钟内的其他消息交给本地模型判断是否在对机器人说话；
  判「是」视同点名并续期，判「否」跳过。模型只做判断，不回答。
- all（全收）：每条都处理，除非明确 @ 了别人或引用了别人（非机器人）的消息。

机器人自己的消息永远不触发。本模块只做判定与计时，不读写存储、不调模型；
调用方传入 judge(event) -> bool 与按群保存的 awake_until。
"""
from __future__ import annotations

import re
import time

MODES = ('mention', 'follow', 'all')
MODE_LABELS = {'mention': '点名', 'follow': '跟聊', 'all': '全收'}
DEFAULT_FOLLOW_MINUTES = 10

TAKE, SKIP, JUDGE = 'take', 'skip', 'judge'
# Replaced settings: rejected by validation once migrated.
LEGACY_TRIGGER_FIELDS = frozenset({'wake_mode', 'followup_seconds', 'router_answers'})
DIRECT_LEGACY_FIELDS = frozenset({'wake_minutes'})
# Applied by running services on the next message, without a reload.
HOT_FIELDS = ('enabled', 'trigger_mode', 'follow_minutes', 'trigger_manual')


def trigger_settings(config: dict) -> tuple[str, int]:
    """(mode, follow_minutes) from a hook/chat config; rejects unknown modes."""
    # Not yet migrated: derive from the legacy settings with the same mapping as the migration.
    mode = config['trigger_mode'] if 'trigger_mode' in config else migrate_hook(config)['trigger_mode']
    if mode not in MODES:
        raise ValueError(f'trigger_mode 须为 {"/".join(MODES)}')
    minutes = config.get('follow_minutes', DEFAULT_FOLLOW_MINUTES)
    if type(minutes) is not int or not 1 <= minutes <= 24 * 60:
        raise ValueError('follow_minutes 须为 1-1440 的整数')
    return mode, minutes


def _body(event: dict) -> str:
    text = str(event.get('text') or '')
    sender = str(event.get('sender_id') or '')
    return text[len(sender) + 2:] if sender and text.startswith(sender + ':\n') else text


def quoted_sender(event: dict) -> str | None:
    """Sender of the message this one quotes (refermsg), or None when it quotes nothing.

    In groups ``chatusr`` is the quoted member; in private chats only ``fromusr`` is set.
    """
    block = re.search(r'<refermsg\b[^>]*>([\s\S]*?)</refermsg>', _body(event), re.IGNORECASE)
    if not block:
        return None
    tag = lambda name: (re.search(rf'<{name}>\s*([^<]*?)\s*</{name}>', block.group(1)) or [None, ''])[1]
    return tag('chatusr') or tag('fromusr') or ''


def mentions_bot(event: dict, bot_id: str, aliases=()) -> bool:
    """Native @ metadata first; text fallback only for a leading full @alias."""
    mentions = set(event.get('mentions') or [])
    if bot_id in mentions:
        return True
    if mentions:
        return False  # native recipients outrank text nicknames
    body = _body(event)
    return any(re.match(r'^@' + re.escape(alias) + r'(?:\s|[ ，,:：]|$)', body) for alias in aliases if alias)


def addressed_to_bot(event: dict, bot_id: str, aliases=()) -> bool:
    """点名：@机器人，或引用回复机器人的消息。"""
    return mentions_bot(event, bot_id, aliases) or quoted_sender(event) == bot_id


def addressed_to_other(event: dict, bot_id: str, aliases=()) -> bool:
    """明确 @ 了别人或引用了别人的消息（且没有同时点名机器人）。"""
    if addressed_to_bot(event, bot_id, aliases):
        return False
    quoted = quoted_sender(event)
    return bool(event.get('mentions')) or _body(event).lstrip().startswith('@') or bool(quoted and quoted != bot_id)


def decide(event: dict, *, mode: str, bot_id: str, aliases=(), awake_until: float = 0, now: float | None = None) -> str:
    """take / skip / judge (follow mode, inside the window, needs the local model)."""
    if mode not in MODES:
        raise ValueError(f'未知触发档位：{mode}')
    if event.get('sender_id') == bot_id:
        return SKIP
    if addressed_to_bot(event, bot_id, aliases):
        return TAKE
    if mode == 'all':
        return SKIP if addressed_to_other(event, bot_id, aliases) else TAKE
    if mode == 'follow' and not addressed_to_other(event, bot_id, aliases):
        return JUDGE if (time.time() if now is None else now) <= awake_until else SKIP
    return SKIP


def admit(event: dict, *, mode: str, bot_id: str, aliases=(), awake_until: float = 0, follow_minutes: int,
          judge, now: float | None = None) -> tuple[bool, float]:
    """(handle?, new awake_until). A take or a judged yes restarts the follow window."""
    now = time.time() if now is None else now
    verdict = decide(event, mode=mode, bot_id=bot_id, aliases=aliases, awake_until=awake_until, now=now)
    if verdict == JUDGE:
        verdict = TAKE if judge(event) else SKIP
    if verdict == TAKE:
        return True, (now + follow_minutes * 60 if mode == 'follow' else awake_until)
    return False, awake_until


def default_mode(member_count: int | None, *, private: bool = False) -> str:
    """Automatic default: private chats count as 2; groups (members incl. the bot) <=3 全收, else 跟聊.

    点名 is never an automatic default; it only comes from a manual setting.
    """
    if private:
        return 'all'
    return 'all' if member_count is not None and member_count <= 3 else 'follow'


def auto_trigger(entry: dict, member_count: int | None, *, private: bool = False) -> dict:
    """Fields to store for an automatic default; a manual setting (trigger_manual) is kept as is."""
    if entry.get('trigger_manual'):
        return {}
    return {'trigger_mode': default_mode(member_count, private=private), 'trigger_manual': False,
            'follow_minutes': entry.get('follow_minutes', DEFAULT_FOLLOW_MINUTES)}


def recompute_auto(entry: dict, member_count: int | None, *, private: bool = False) -> dict:
    """Changes when the group size moves an automatic default; manual settings and unknown sizes stay."""
    if entry.get('trigger_manual') or (member_count is None and not private):
        return {}
    mode = default_mode(member_count, private=private)
    return {} if mode == entry.get('trigger_mode') else {'trigger_mode': mode, 'trigger_manual': False}


def migrate_hook(hook: dict) -> dict:
    """Old wechat-agent hook settings → {trigger_mode, follow_minutes} (latex group: all)."""
    if hook.get('chat_id') == '50525321029@chatroom' or hook.get('wake_mode') == 'all_members' \
            or hook.get('kind') == 'owner_private':
        mode = 'all'
    elif hook.get('wake_mode') == 'mentions':
        mode = 'mention'
    elif hook.get('message_routing') or hook.get('followup_seconds'):
        mode = 'follow'
    elif hook.get('priority_sender_ids'):
        mode = 'all'  # old default: the owner woke the bot without @ (e.g. diary groups)
    else:
        mode = 'mention'
    return {'trigger_mode': mode, 'follow_minutes': DEFAULT_FOLLOW_MINUTES}


def migrate_direct_chat(chat: dict, *, private: bool = False) -> dict:
    """Direct chat settings → three modes: private chats all, wake_minutes>0 follow, else mention."""
    if private:
        mode = 'all'
    elif int(chat.get('wake_minutes', 6) or 0) > 0:
        mode = 'follow'
    else:
        mode = 'mention'
    return {'trigger_mode': mode, 'follow_minutes': DEFAULT_FOLLOW_MINUTES}
