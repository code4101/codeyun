"""Owner-only maintenance controls over direct sessions; inbox progress is untouched."""
import time


def resolve_chat(key: str) -> dict:
    from backend.core.messaging.wechat_direct.config import load_config
    chat = next((c for c in load_config()['chats'] if key in {c['key'], c.get('source_key')}), None)
    if chat is None:
        raise ValueError('Unknown configured WeChat chat')
    return chat


def archive():
    from backend.core.messaging.wechat_agent import agent_root
    from backend.core.messaging.wechat_agent_store import AgentStore
    return AgentStore(agent_root() / 'events.sqlite')


def state(chat: dict) -> dict:
    key = chat.get('source_key') or chat['key']
    store = archive()
    return {'supervision': store.get_meta('supervision:' + key) or {},
            'execution_owner': store.get_meta('execution_owner:' + key) or {},
            'maintenance': bool(store.get_meta('direct_admission_paused'))
                or (store.get_meta('reload') or {}).get('status') in {'scheduled', 'waiting_for_idle'}}


def pause_admission(paused: bool):
    """Local maintenance gate; polling continues and queued input remains intact."""
    if type(paused) is not bool:
        raise ValueError('paused must be boolean')
    archive().set_meta('direct_admission_paused', paused)


def set_supervision(key: str, *, supervisor_thread_id: str, instructions: str) -> dict:
    chat = resolve_chat(key)
    if not supervisor_thread_id.strip() or len(instructions) > 6000:
        raise ValueError('Invalid supervisor identity or instructions')
    record = {'supervisor_thread_id': supervisor_thread_id, 'instructions': instructions.strip(), 'updated_at': time.time()}
    archive().set_meta('supervision:' + (chat.get('source_key') or chat['key']), record)
    return record


def lease_execution(key: str, *, supervisor_thread_id: str, thread_id: str, ttl_seconds: int = 600,
                    restore_replaced_thread: bool = False) -> dict:
    chat = resolve_chat(key)
    if not supervisor_thread_id.strip() or type(ttl_seconds) is not int or not 60 <= ttl_seconds <= 600:
        raise ValueError('Invalid supervised execution lease')
    if thread_id and thread_id != chat['session_id']:
        raise ValueError('Execution owner must be the existing direct session')
    record = {'supervisor_thread_id': supervisor_thread_id, 'thread_id': thread_id,
              'updated_at': time.time(), 'expires_at': time.time() + ttl_seconds if thread_id else 0}
    archive().set_meta('execution_owner:' + (chat.get('source_key') or chat['key']), record)
    return record
