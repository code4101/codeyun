"""Read invitation evidence for requests already admitted by the chat worker."""
from datetime import datetime
import logging
import re
from urllib.parse import urlsplit

import requests

from backend.core.access.auth import create_local_owner_session
from backend.core.messaging.wechat_direct.security import authored_text
from backend.core.messaging.wechat_group_registration import is_self_join_notice
from backend.core.messaging.wechat_sessions import SHANGHAI
from backend.core.settings import get_settings

logger = logging.getLogger(__name__)
REQUEST = re.compile(r'加(?:入)?(?:[这那本个\d一二三四五六七八九十]{0,5})群|(?:私聊|聊天记录|咱俩|我俩).{0,20}(?:里加|邀请)|群(?:聊)?邀请')
GROUP_NAME = re.compile(r'邀请你加入群聊["“]([^"“”\r\n]{1,150})["”]')
LOOKBACK_SECONDS = 6 * 3600


def _archive_get(route, account_id, **params):
    """Authenticate in the listener process. Neither the session nor raw rows reach the model."""
    owner = create_local_owner_session(username='code4101', expires_minutes=2)
    response = requests.get(f'http://127.0.0.1:{get_settings().backend_port}/api/wechat-archive/{route}',
                            params={'device_id': account_id, **params}, timeout=5,
                            headers={'Authorization': 'Bearer ' + owner['access_token']}, allow_redirects=False)
    response.raise_for_status()
    return response.json()


def _invite_status(account_id, sender_id, requested_at):
    def messages(chat_id, **params):
        return _archive_get('db-messages', account_id, chat_username=chat_id, order='desc',
                            limit=30, include_resources=False, **params)['items']

    for row in messages(sender_id):
        issued_at = int(row.get('create_time') or 0)
        if row.get('sender_username') != sender_id or abs(issued_at - requested_at) > LOOKBACK_SECONDS:
            continue
        card = row.get('appmsg') or {}
        if card.get('app_type') != 5 or card.get('title') != '邀请你加入群聊':
            continue
        url = urlsplit(card.get('url') or '')
        if (url.scheme, url.netloc, url.path) != (
                'https', 'support.weixin.qq.com', '/cgi-bin/mmsupport-bin/addchatroombyinvite'):
            continue
        status = f'已收到发言人私聊发送的入群邀请（{datetime.fromtimestamp(issued_at, SHANGHAI):%m-%d %H:%M}）。'
        match = GROUP_NAME.search(card.get('description') or '')
        if match:
            name = match[1]
            chats = _archive_get('db-chats', account_id, q=name, scope='all', page_size=50)
            matches = [chat['username'] for chat in chats['items'] if chat.get('name') == name
                       and re.fullmatch(r'\d+@chatroom', chat.get('username') or '')]
            if chats['total'] <= len(chats['items']) and len(matches) == 1:
                chat_id = matches[0]
                for notice in messages(chat_id, message_type='10000'):
                    if int(notice.get('create_time') or 0) >= issued_at and is_self_join_notice({
                            'chat_id': chat_id, 'message_type': notice.get('local_type_normalized'),
                            'text': notice.get('message_text')}):
                        return status + '微信系统消息已确认机器人加入受邀群聊。'
        return status + '目前尚未核实入群。'
    return '发言人与机器人近期的私聊中暂未发现入群邀请。'


def invitation_context(chat, asked):
    """Only resolve the actual requester's conversation, and return status without private content."""
    if chat['kind'] != 'group':
        return ''
    requests_by_sender = {}
    for event in asked:
        sender = event.get('sender_id') or ''
        if (sender != chat['account_id'] and re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{2,63}', sender)
                and REQUEST.search(authored_text(event))):
            requests_by_sender[sender] = event
    evidence = []
    for sender, event in requests_by_sender.items():
        try:
            status = _invite_status(chat['account_id'], sender, float(event['timestamp']))
        except (requests.RequestException, ValueError, KeyError, RuntimeError) as exc:
            logger.warning('WeChat group invitation read failed (%s)', type(exc).__name__)
            status = '工程暂时无法从归档核实这条邀请。'
        evidence.append(f"群消息 #{event['seq']}：{status}")
    if not evidence:
        return ''
    return ('\n\n[工程核验的入群邀请状态] 以下只用于回答对应请求。回复群聊时只说明收卡和入群状态。'
            '由工程读取归档，无需再调用私聊记录接口；只有微信系统确认入群才可回复已加入。\n'
            + '\n'.join(evidence))
