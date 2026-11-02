import re as _re
from backend.core.messaging.wechat_trigger import auto_trigger
"""Owner @ requests admit new groups; ordinary conversation never calls a model.

The creation message is durable input for the normal group worker. Config keeps
its identity so a crash between saving config and making the hook cannot lose
that request or replay older group history. No separate reply sender is used.
"""
import re


def registration_scope(event: dict, account_id: str) -> str | None:
    from backend.core.messaging.wechat_agent import OWNER_ACCOUNT, ATTENDANCE_MENTION_ALIASES
    from backend.core.messaging.wechat_wake_policy import is_hard
    if (event.get('sender_id') != OWNER_ACCOUNT or not re.fullmatch(r'\d+@chatroom', event.get('chat_id', ''))
            or event.get('message_type') not in (1, '1')):
        return None
    hook = {'account_id':account_id, 'mention_aliases':ATTENDANCE_MENTION_ALIASES}
    if not is_hard(event, hook):
        return None
    text = str(event.get('text') or '')
    if text.startswith(OWNER_ACCOUNT + ':\n'):
        text = text[len(OWNER_ACCOUNT)+2:]
    text = re.sub(r'^@[^\s，,:：]+[\s，,:：]*', '', text).strip()
    match = re.match(r'^(?:请|帮我|麻烦)?\s*(?:创建|建立|接入|绑定|开通|启用)\s*(?:这个群|本群|此群|该群|群聊|群)'
                     r'.{0,20}?(?:机器人|自动处理)(?:功能|能力)?[\s，,。:：；;]*(.*)$', text, re.S)
    if not match or len(match[1].strip()) < 4:
        return None  # Scope must come from the owner's text, never an attachment.
    return match[1].strip()[:2000]


def chat_display_name(source, chat_id: str) -> str:
    """Verify the robot can see this chat; the name is display-only, never identity."""
    for offset in range(0, 100000, 500):
        rows = source.list_chats(limit=500, offset=offset)
        found = next((r for r in rows if r.get('username')==chat_id), None)
        if found:
            return found.get('name') or chat_id
        if len(rows)<500:
            break
    raise ValueError('Creation request group is not visible to the robot')


def event_member_count(event: dict) -> int | None:
    """Group size (incl. the bot) from the message source <membercount>, when present."""
    found = _re.search(r'<membercount>(\d+)</membercount>', str(event.get('source') or ''))
    return int(found.group(1)) if found else None


def register_group(event: dict, account_id: str, source, store) -> dict | None:
    """Validate real sender/group, then idempotently persist one scoped hook."""
    from backend.core.messaging.wechat_agent import ATTENDANCE_ACCOUNT
    scope = registration_scope(event, account_id)
    if account_id != ATTENDANCE_ACCOUNT or scope is None:
        return None
    from backend.core.messaging.wechat_direct import config as direct
    from backend.core.messaging.wechat_direct.store import DirectStore
    from backend.core.messaging.wechat_agent import ROOT_DIR, OWNER_ACCOUNT, agent_root
    current = direct.load_config()
    chat = direct.find_chat(account_id, event['chat_id'], current)
    if chat:
        return {'created': False, 'hook': chat, 'direct': True}
    from backend.core.messaging.wechat_agent import ATTENDANCE_MENTION_ALIASES
    chat = direct.create_chat(account_id, event['chat_id'], chat_display_name(source, event['chat_id']),
                bot_name=ATTENDANCE_MENTION_ALIASES[0], aliases=ATTENDANCE_MENTION_ALIASES[1:],
                cwd=str(ROOT_DIR), owner=OWNER_ACCOUNT, role=scope, agent='cx', member_count=event_member_count(event))
    DirectStore(agent_root() / 'direct.sqlite').ensure_chat(chat['key'], event['seq'] - 1)
    direct.save_config({**current, 'chats': [*current['chats'], chat]}, expected_config=current)
    return {'created': True, 'hook': chat, 'direct': True}


def process_group_registrations(service, account_id: str) -> list[str]:
    """Scan durable new owner messages; publication failures do not advance admission."""
    from backend.core.messaging.wechat_agent import OWNER_ACCOUNT
    name = 'group_registration_cursor:' + account_id
    through = service.store.latest_sequence(account_id)
    after = service.store.get_meta(name, through)
    created = []
    while True:
        rows = service.store.owner_messages(account_id, OWNER_ACCOUNT, after)
        for event in rows:
            result = register_group(event, account_id, service.source(account_id), service.store)
            if result and result.get('direct'):
                from backend.core.messaging.wechat_direct.runtime import ensure_direct_runtime
                ensure_direct_runtime(service).sync()
                if result['created']:
                    created.append(result['hook']['key'])
            after = event['seq']
            service.store.set_meta(name, after)
        if len(rows)<100:
            service.store.set_meta(name, through)
            break
    return created
