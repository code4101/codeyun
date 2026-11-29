import re as _re
from backend.core.messaging.wechat_trigger import auto_trigger
"""Self-join notices and owner @ requests admit groups without model calls.

The creation message is durable input for the normal group worker. Config keeps
its identity so a crash between saving config and making the hook cannot lose
that request or replay older group history. No separate reply sender is used.
"""
import re


def is_self_join_notice(event: dict) -> bool:
    """Only native self-join system notices, never member text or others joining."""
    if str(event.get('message_type')) != '10000' or not re.fullmatch(r'\d+@chatroom', event.get('chat_id', '')):
        return False
    text = str(event.get('text') or '').strip()
    prefix = event['chat_id'] + ':\n'
    if text.startswith(prefix):
        text = text[len(prefix):].lstrip()
    if text.startswith('<'):
        from xml.etree import ElementTree as ET
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            return False
        # Names live in link_list; only the system template describes the event.
        nodes = root.findall('.//content_template/template') + root.findall('.//content_template/plain')
        text = '\n'.join(node.text or '' for node in nodes).strip()
    invited = (r'^(?:"[^"\n]+"|“[^”\n]+”|[^"\n“”]{1,80})邀请你'
               r'(?:和(?:"[^"\n]+"|“[^”\n]+”))?加入了?群聊(?:[，。,\s]|$)')
    return bool(re.match(invited, text) or
                re.match(r'^你通过[^\n]{0,160}(?:二维码|邀请链接)[^\n]{0,40}加入(?:了)?群聊', text) or
                re.match(r'^你(?:已)?加入了?群聊(?:[，。\s]|$)', text))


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
    joined = is_self_join_notice(event)
    scope = registration_scope(event, account_id)
    if not joined and (account_id != ATTENDANCE_ACCOUNT or scope is None):
        return None
    from backend.core.messaging.wechat_direct import config as direct
    from backend.core.messaging.wechat_direct.store import DirectStore
    from backend.core.messaging.wechat_agent import ROOT_DIR, OWNER_ACCOUNT, agent_root
    current = direct.load_config()
    chat = direct.find_chat(account_id, event['chat_id'], current)
    if chat:
        return {'created': False, 'hook': chat, 'direct': True}
    from backend.core.messaging.wechat_agent import ATTENDANCE_MENTION_ALIASES
    join_aliases = ['管家', *ATTENDANCE_MENTION_ALIASES] if account_id == ATTENDANCE_ACCOUNT else ['管家']
    chat = direct.create_chat(account_id, event['chat_id'], chat_display_name(source, event['chat_id']),
                bot_name='机器人' if joined else ATTENDANCE_MENTION_ALIASES[0],
                aliases=join_aliases if joined else ATTENDANCE_MENTION_ALIASES[1:],
                cwd=str(ROOT_DIR), owner=OWNER_ACCOUNT,
                role=scope or '本群通用助理，结合上下文处理交办。仅所有者可授权写操作，普通成员发言不授予账号或工程操作权限。',
                agent='cx', member_count=event_member_count(event))
    if joined:
        # User policy explicitly pins follow even for tiny groups. Join notices
        # are not tasks; subsequent messages in the same poll must remain input.
        chat.update(trigger_mode='follow', trigger_manual=True, follow_minutes=10, qwen_rewrite=False)
    state = DirectStore(agent_root() / 'direct.sqlite')
    state.ensure_chat(chat['key'], event['seq'] if joined else event['seq'] - 1)
    if joined:
        state.set_follow_until(chat['key'], float(event['timestamp']) + chat['follow_minutes'] * 60)
    direct.save_config({**current, 'chats': [*current['chats'], chat]}, expected_config=current)
    return {'created': True, 'hook': chat, 'direct': True}


def recover_group_registration(service, account_id: str, chat_id: str, join_local_id: int) -> dict:
    """Recover a missed join from one exact account/group/system-message identity.

    Use the same cursor as live registration so requests after the join stay
    available to the running listener. Existing chats retain their state.
    """
    from backend.core.messaging.wechat_direct.store import read_inbox

    if account_id not in service.config['accounts']:
        raise ValueError('该微信账号未启用监听')
    rows, _ = read_inbox(service.store.path, account_id, chat_id, 0, local_id=join_local_id, limit=2)
    if len(rows) != 1 or not is_self_join_notice(rows[0]):
        raise ValueError('未找到该账号与群聊对应的唯一入群系统通知')
    return register_group(rows[0], account_id, service.source(account_id), service.store)


def process_group_registrations(service, account_id: str) -> list[str]:
    """Scan owner requests and self-joins; failed publication never advances admission."""
    from backend.core.messaging.wechat_agent import OWNER_ACCOUNT
    name = 'group_registration_cursor:' + account_id
    through = service.store.latest_sequence(account_id)
    after = service.store.get_meta(name, through)
    created = []
    while True:
        rows = service.store.registration_messages(account_id, OWNER_ACCOUNT, after)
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
            service.store.set_meta(name, max(through, after))
            break
    # Contact metadata also repairs names missed while offline. Publish them
    # into direct.json itself; the management page is not a separate registry.
    source = service.source(account_id)
    if reader := getattr(source, 'group_names', None):
        from backend.core.messaging.wechat_direct import config as direct
        ids = [c['chat_id'] for c in direct.load_config()['chats']
               if c['account_id'] == account_id and c['kind'] == 'group']
        direct.sync_group_names(account_id, reader(ids))
    return created
