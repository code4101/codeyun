"""Exact Beast Abyss task identities and native first-row ordering.

QuestData.GetRealTask/GetSortValue sorts claimable rows before pending rows,
then appends claimed rows, with config.sort inside each group. The GUI adapter
must also match the visible first-row title; ordering alone never grants input.
"""
import json
from functools import lru_cache

from backend.core.fanxiu.catalog.resources import resolve_fanxiu_export_root
from backend.core.fanxiu.instrumentation.daily_task_rewards import (
    TaskRewardDomainSpec, read_task_reward_spec_fast_snapshot,
)


@lru_cache(maxsize=32)
def beast_task_configs(activity_id: int, subtype: int) -> tuple[dict, ...]:
    """Read exact exported ActiveTask IDs; never infer IDs from a name."""
    path = resolve_fanxiu_export_root() / 'parsed_configs' / 'ActiveTask' / 'rows.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    rows = data if isinstance(data, list) else data['rows']
    selected = [r for r in rows if int(r.get('activityId') or 0) == activity_id
                and int(r.get('subType') or 0) == subtype]
    if not selected or len({int(r['id']) for r in selected}) != len(selected):
        raise RuntimeError('兽渊任务配置缺失或重复')
    return tuple(selected)


def first_beast_task(configs, states):
    """Project the native order only from a complete, unique selected task set."""
    by_id = {int(r['id']): r for r in configs}
    if len(states) != len(by_id) or {r['task_id'] for r in states} != set(by_id):
        raise RuntimeError('兽渊任务状态不完整')
    def order(row):
        return (2 if row['claimed'] else 0 if row['claimable'] else 1,
                int(by_id[row['task_id']]['sort']))
    first = min(states, key=order)
    return {**first, 'name': str(by_id[first['task_id']].get('name_plain') or
                               by_id[first['task_id']]['name'])}


def read_beast_task_head(activity_id: int, subtype: int) -> dict:
    configs = beast_task_configs(activity_id, subtype)
    # These tasks have different native condition types, so this spec binds
    # IDs only. The shared reader returns native status/turn/rewardTime;
    # it does not interpret a synthetic threshold or issue game commands.
    spec = TaskRewardDomainSpec(key=f'beast-abyss:{activity_id}:{subtype}',
        label='兽渊任务', activity_id=activity_id,
        task_ids=tuple(int(r['id']) for r in configs), condition_key='', thresholds=())
    state = read_task_reward_spec_fast_snapshot(spec)
    if not (state.get('ok') and state.get('complete')):
        raise RuntimeError(f'兽渊任务 Runtime 不完整：{state.get("reason")}')
    return first_beast_task(configs, state['tasks'])
