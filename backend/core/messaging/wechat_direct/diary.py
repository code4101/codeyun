"""Diary business policy over shared, versioned recording APIs; no legacy worker."""
from backend.core.messaging.wechat_agent import model_message


def policy(hook: dict) -> dict | None:
    fields = {'engineering_diary': 'engineering', 'diary_silent': 'silent',
              'diary_dash_document': 'dash_document', 'routine_model': 'routine_model', 'routine_effort': 'routine_effort'}
    result = {new: hook[old] for old, new in fields.items() if old in hook}
    return result or None


def context(chat: dict, messages: list[dict]) -> tuple[dict, dict]:
    settings = chat.get('diary') or {}
    hook = {'account_id': chat['account_id'], 'chat_id': chat['chat_id'], 'domain': 'general', 'kind': chat.get('kind', 'group'),
            'description': chat['role'], 'engineering_diary': settings.get('engineering', False),
            'diary_dash_document': settings.get('dash_document', False), 'diary_silent': settings.get('silent', False),
            'routine_model': settings.get('routine_model'), 'routine_effort': settings.get('routine_effort', 'low')}
    return hook, {'new_messages': [model_message(m) for m in messages]}


DASH_COMMAND = 'diary-dash'


def matches_dash(chat: dict | None, event: dict) -> bool:
    if (not chat or not chat.get('enabled', True) or not (chat.get('diary') or {}).get('dash_document')
            or event.get('sender_id') == chat['account_id'] or event.get('chat_id') != chat['chat_id']
            or event.get('message_type') not in (1, '1') or event.get('history_only')
            or event.get('quote')):
        return False
    from backend.core.messaging.wechat_diary_recording import is_diary_dash
    hook, payload = context(chat, [event])
    return is_diary_dash(hook, payload['new_messages'][0])


def record_dash(chat: dict | None, event: dict) -> dict | None:
    """Execute one authenticated diary marker, never falling back to a model."""
    if not matches_dash(chat, event):
        return None
    from backend.core.messaging.wechat_diary_recording import record_diary_dash
    return record_diary_dash(*context(chat, [event]))


def record(chat: dict, messages: list[dict]) -> dict | None:
    if not chat.get('diary'):
        return None
    from backend.core.messaging.wechat_diary_recording import record_plain_diary
    return record_plain_diary(*context(chat, messages))


def model_profile(chat: dict, messages: list[dict]) -> dict | None:
    if chat.get('agent') != 'cx' or not chat.get('diary'):
        return None
    from backend.core.messaging.wechat_diary_model_routing import diary_model_profile
    return diary_model_profile(*context(chat, messages))
