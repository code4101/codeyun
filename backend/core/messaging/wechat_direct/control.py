"""Owner-only maintenance controls over direct sessions; inbox progress is untouched."""
import time
from hashlib import sha256
from backend.core.runtime.resource_leases import LEASE_SECONDS, LeaseError, ResourceLeaseStore, lease_ceiling


def execution_resource(chat: dict) -> str:
    return chat_resource('execution', chat)


def chat_resource(kind: str, chat: dict) -> str:
    identity = f"{chat['account_id']}\0{chat['chat_id']}".encode()
    return f'wechat:{kind}:{sha256(identity).hexdigest()}'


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
    grant = ResourceLeaseStore().status(execution_resource(chat))
    legacy = store.get_meta('execution_owner:' + key) or {}
    legacy['expires_at'] = min(legacy.get('expires_at', 0), legacy.get('updated_at', 0) + LEASE_SECONDS)
    return {'supervision': store.get_meta('supervision:' + key) or {},
            'execution_owner': {**grant, 'thread_id': chat['session_id']} if grant['active'] else legacy,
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


def lease_execution(key: str, *, supervisor_thread_id: str, thread_id: str, ttl_seconds: int = LEASE_SECONDS,
                    restore_replaced_thread: bool = False, token: str | None = None) -> dict:
    chat = resolve_chat(key)
    if (not supervisor_thread_id.strip() or type(ttl_seconds) is not int
            or not 60 <= ttl_seconds <= lease_ceiling(execution_resource(chat))):
        raise ValueError('Invalid supervised execution lease')
    if thread_id and thread_id != chat['session_id']:
        raise ValueError('Execution owner must be the existing direct session')
    resource = execution_resource(chat)
    store = ResourceLeaseStore()
    owner = 'wechat-supervisor:' + supervisor_thread_id
    if token and store.check(resource, token)['owner'] != owner:
        raise LeaseError('not_owner')
    if not thread_id:
        if not token:
            raise LeaseError('lease_required')
        return {'released': store.release(resource, token)}
    grant = store.renew(resource, token) if token else store.acquire(resource, owner, ttl_seconds=ttl_seconds)
    return {**grant, 'supervisor_thread_id': supervisor_thread_id, 'thread_id': thread_id}
