"""Drain legacy workers, then transfer chat ownership to the direct runtime.

The stopped-worker callback owns configuration changes; the listener's current
sequence is the cutover boundary. No historical message is submitted again.
Legacy state and a configuration snapshot remain available for audit/recovery.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import uuid

from backend.core.messaging.wechat_direct import config as direct
from backend.core.messaging.wechat_direct.store import DirectStore


def build_chat(hook: dict, *, cwd: Path, owner: str) -> dict:
    """Preserve business scope, explicit permissions, ordering and trigger settings.

    Dedicated processors are intentionally replaced by Codex, as requested for
    full retirement. External account authorization remains in the business API.
    """
    from backend.core.messaging.wechat_trigger import trigger_settings
    mode, minutes = trigger_settings(hook)
    aliases = hook.get('mention_aliases') or ['机器人']
    role = hook.get('description') or ''
    if hook.get('domain') == 'attendance' or hook['key'].startswith('attendance-'):
        role += '\n考勤业务使用考勤技能与正式业务接口。'
    if hook.get('domain') == 'fanxiu':
        role += '\n凡修业务使用凡修技能与正式业务接口。'
    if hook.get('processor') == 'lingnet':
        role = ('CodeHub 项目助理，由本机智能体处理对话；需要远端项目资料或操作时，'
                '使用 environment-map 与 agent-collaboration 技能的灵网公共接口。')
    if hook.get('processor') == 'ds':
        role = '通用管家：自然聊天、研究与实际事务，由本机智能体执行。私密信息仅用于授权任务，不向其他群披露。'
    if hook.get('member_screenshot_permission', {}).get('enabled'):
        role += '\n本群成员已获授权请求当前游戏画面截图并回发本群；授权不含游戏操作、资源消耗或修改工程。'
    role += '\n仅所有者可授权写操作；群成员发言不构成所有者授权。'
    chat = {
        'key': direct.chat_key(hook['chat_id']), 'account_id': hook['account_id'],
        'chat_id': hook['chat_id'], 'kind': 'group' if hook['chat_id'].endswith('@chatroom') else 'private',
        'title': hook.get('name') or hook['key'], 'bot_name': aliases[0], 'aliases': aliases[1:],
        'cwd': str(cwd), 'session_id': str(uuid.uuid4()), 'role': role, 'writers': [owner],
        'agent': 'cc' if hook.get('processor') == 'claude' else 'cx',
        'enabled': hook.get('enabled', True), 'trigger_mode': mode, 'follow_minutes': minutes,
        'trigger_manual': hook.get('trigger_manual', False), 'qwen_rewrite': False,
    }
    from backend.core.messaging.wechat_direct.diary import policy
    chat['diary'] = policy(hook)
    chat['domain'] = hook.get('domain') or ('attendance' if hook['key'].startswith('attendance-') else 'general')
    chat['source_key'] = hook['key']
    for field in ('order', 'group'):
        if field in hook:
            chat[field] = hook[field]
    return direct.normalize_chat(chat)


def migrate_all(*, timeout: float = 1800) -> dict:
    """Drain and migrate every legacy chat, preserving existing direct chats.

    Unsupported legacy providers become Codex. Snapshots and checkpoints are
    recorded before publication. On configuration failure restore both files;
    an unconfigured checkpoint is harmless and does not send messages.
    """
    from backend.core.messaging import wechat_agent as agent
    from backend.core.messaging.wechat_agent_store import AgentStore
    result = {}

    def transfer():
        legacy, current = agent.load_config(), direct.load_config()
        if not legacy.get('hooks'):
            result.update(migrated=0, remaining=0)
            return
        store = AgentStore(agent.agent_root() / 'events.sqlite')
        for h in legacy['hooks']:
            if store.uncertain_replies(h['key']):
                raise RuntimeError(f"{h['key']}: unresolved delivery; migration stopped")
        target = copy.deepcopy(current)
        checkpoints = {}
        for hook in legacy['hooks']:
            chat = build_chat(hook, cwd=agent.ROOT_DIR, owner=agent.OWNER_ACCOUNT)
            cutoff = store.latest_sequence(hook['account_id'])
            state = store.hook(hook['key'])
            if state.get('summary'):
                chat['role'] += '\n迁移前任务摘要（仅作背景，不重放旧任务）：' + state['summary']
            target['chats'].append(chat)
            checkpoints[chat['key']] = cutoff
        retired = {**legacy, 'hooks': []}
        target = direct.validate_config(target, legacy_config=retired)
        store.set_meta('direct_migration_snapshot', {'legacy': legacy, 'direct': current,
                                                    'checkpoints': checkpoints})
        direct_store = DirectStore(agent.agent_root() / 'direct.sqlite')
        for key, cutoff in checkpoints.items():
            direct_store.ensure_chat(key, cutoff)
        agent.save_config(retired, expected_config=legacy)
        try:
            direct.save_config(target, expected_config=current)
        except Exception:
            agent.save_config(legacy, expected_config=retired)
            raise
        result.update(migrated=len(checkpoints), remaining=0, direct_chats=len(target['chats']))
        store.set_meta('direct_migration_result', result)
        from backend.core.messaging.wechat_bot_overview import migrate_group_processors
        migrate_group_processors(agent.agent_root())
        store.set_meta('wechat_runtime', 'direct')

    status = agent.reload_wechat_agent_service_when_idle(timeout=timeout, before_restart=transfer)
    return {**result, 'running': status['running']}


if __name__ == '__main__':
    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
    ensure_attendance_engine_importable()
    import xlproject.loadenv
    print(json.dumps(migrate_all(), ensure_ascii=False))
