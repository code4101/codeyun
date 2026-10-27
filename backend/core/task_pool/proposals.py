"""Planner proposal contract and the program's validation of it.

A planner (any backend) only proposes. ``validate_proposal`` decides what may
be applied: every referenced ID must be an existing task of the same owner,
decisions must address tasks that currently need the planner, dependencies
form a DAG together with all existing edges, prerequisites must not already
have failed, and resource claims are canonicalized (unknown -> exclusive
workspace). Anything invalid is rejected as a whole for that task and
surfaces as ``needs_attention``; an invalid plan never executes. Decisions
about tasks that do not currently need the planner, or that changed since the
planner's snapshot, are ignored and never alter those tasks.

Decision actions:
    execute    run the task itself (with dependsOn/resources/instructions)
    split      bounded subtasks with sibling refs/existing IDs as dependencies
    accept     (verifying tasks) accept the reported deliverable
    revise     (verifying tasks) add follow-up subtasks before acceptance
    attention  the planner is uncertain or facts are missing

``recoveryPolicy`` (optional on execute decisions and subtasks) is ``manual``
unless the planner explicitly states ``local_reversible``: only then may a
worker resume/hand off an interrupted attempt without a person
(``worker.recovery_decision``); external side effects never replay blindly.
"""
from __future__ import annotations

from .resources import canonical_claims

ACTIONS = ('execute', 'split', 'accept', 'revise', 'attention')
PLANNING_ACTIONS = {'execute', 'split', 'attention'}
VERIFY_ACTIONS = {'accept', 'revise', 'attention'}
MAX_SUBTASKS = 12
MAX_TEXT = 8000
RECOVERY_POLICIES = ('manual', 'local_reversible')
DEFAULT_RECOVERY = 'manual'
_RECOVERY = {'type': 'string', 'enum': list(RECOVERY_POLICIES)}

_CLAIM = {'type': 'object', 'additionalProperties': False, 'required': ['key', 'mode'],
          'properties': {'key': {'type': 'string'}, 'mode': {'type': 'string', 'enum': ['read', 'write']}}}
_SUBTASK = {'type': 'object', 'additionalProperties': False,
            'required': ['ref', 'title', 'instructions', 'acceptance', 'dependsOn', 'resources'],
            'properties': {'ref': {'type': 'string'}, 'title': {'type': 'string'},
                           'instructions': {'type': 'string'}, 'acceptance': {'type': 'string'},
                           'dependsOn': {'type': 'array', 'items': {'type': 'string'}},
                           'resources': {'type': 'array', 'items': _CLAIM}, 'recoveryPolicy': _RECOVERY}}
DECISION_SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'required': ['taskId', 'action', 'reason', 'dependsOn', 'resources', 'instructions', 'acceptance', 'subtasks',
                 'summary', 'details'],
    'properties': {
        'taskId': {'type': 'string'}, 'action': {'type': 'string', 'enum': list(ACTIONS)},
        'reason': {'type': 'string'}, 'dependsOn': {'type': 'array', 'items': {'type': 'string'}},
        'resources': {'type': 'array', 'items': _CLAIM}, 'instructions': {'type': 'string'},
        'acceptance': {'type': 'string'}, 'subtasks': {'type': 'array', 'items': _SUBTASK, 'maxItems': MAX_SUBTASKS},
        'summary': {'type': 'string'}, 'details': {'type': 'string'}, 'recoveryPolicy': _RECOVERY,
    },
}
PROPOSAL_SCHEMA = {
    'type': 'object', 'additionalProperties': False, 'required': ['decisions', 'confidence'],
    'properties': {'decisions': {'type': 'array', 'items': DECISION_SCHEMA},
                   'confidence': {'type': 'string', 'enum': ['high', 'low']}},
}


def _text(value, limit=MAX_TEXT) -> str:
    return str(value or '').strip()[:limit]


def _full(value, label: str, limit=MAX_TEXT) -> str:
    """Execution text kept whole: oversize is rejected, never cut (its tail may be the key constraint)."""
    text = str(value or '').strip()
    if len(text) > limit:
        raise ValueError(f'{label}超过 {limit} 字，拒绝截断')
    return text


def _recovery(value) -> str:
    if value in (None, ''):
        return DEFAULT_RECOVERY
    if value not in RECOVERY_POLICIES:
        raise ValueError(f'未知恢复策略：{value}')
    return value


def _ids(value) -> list[str]:
    if not isinstance(value, list):
        raise ValueError('dependsOn 必须是列表')
    return list(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))


def find_cycle(edges: dict[str, set[str]]) -> list[str] | None:
    """A dependency cycle (node list) in ``task -> prerequisites`` edges, else None."""
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node):
        state[node] = 1
        stack.append(node)
        for nxt in sorted(edges.get(node, ())):
            if state.get(nxt) == 1:
                return stack[stack.index(nxt):] + [nxt]
            if state.get(nxt) is None:
                found = visit(nxt)
                if found:
                    return found
        stack.pop()
        state[node] = 2
        return None

    for node in sorted(edges):
        if state.get(node) is None:
            found = visit(node)
            if found:
                return found
    return None


def _node_owner(node: str) -> str:
    """Target task owning a graph node; sibling refs are ``ref:<parent>:<ref>``."""
    return node.split(':')[1] if node.startswith('ref:') else node


def validate_proposal(proposal, *, pool: dict[str, dict], targets: dict[str, str],
                      snapshot: dict[str, int] | None = None) -> tuple[list[dict], dict[str, str], list[dict]]:
    """Validate a raw planner proposal against the current pool.

    ``pool`` maps every existing task ID of the owner to ``{'state', 'dependsOn',
    'workspace', 'parentId', 'version'}``. ``targets`` maps task IDs that
    currently need the planner to ``'planning'`` or ``'verifying'``.
    ``snapshot`` holds the target versions the planner was shown; a target
    changed since (edited, cancelled, replanned) is stale.

    Returns ``(accepted, rejected, ignored)``:

    - ``accepted``: normalized decisions; together with every existing edge
      they form one acyclic graph (validated as a whole, order-independent).
    - ``rejected``: ``{target_id: reason}`` - only current, non-stale targets.
      The caller marks these ``needs_attention``.
    - ``ignored``: ``[{'taskId', 'reason'}]`` for decisions about non-target,
      unknown or stale tasks. They never change those tasks (a malformed
      decision about a running task must not touch it or its locks).
    """
    snapshot = snapshot or {}
    stale = {task_id for task_id in targets
             if task_id in snapshot and pool.get(task_id, {}).get('version') != snapshot[task_id]}
    live = {task_id: phase for task_id, phase in targets.items() if task_id not in stale}
    rejected: dict[str, str] = {}
    ignored: list[dict] = [{'taskId': task_id, 'reason': 'stale'} for task_id in sorted(stale)]
    if not isinstance(proposal, dict) or not isinstance(proposal.get('decisions'), list):
        return [], {task_id: '规划结果格式无效' for task_id in live}, ignored
    low_confidence = proposal.get('confidence') != 'high'
    raws = [raw for raw in proposal['decisions'] if isinstance(raw, dict)]
    counts: dict[str, int] = {}
    for raw in raws:
        task_id = str(raw.get('taskId') or '')
        counts[task_id] = counts.get(task_id, 0) + 1
    base = {task_id: set(item.get('dependsOn') or []) for task_id, item in pool.items()}
    candidates: dict[str, tuple[dict, dict[str, set]]] = {}
    for raw in raws:
        task_id = str(raw.get('taskId') or '')
        if task_id not in live:
            if task_id not in stale:
                ignored.append({'taskId': task_id, 'reason': 'not_a_target'})
            continue
        if counts[task_id] > 1:
            rejected[task_id] = '同一任务有多个规划决定'
            continue
        try:
            candidates[task_id] = _validate_decision(raw, task_id, live[task_id], pool, low_confidence)
        except ValueError as exc:
            rejected[task_id] = str(exc)
    # One combined graph: existing edges, replaced by every candidate's edges.
    # Reject the targets on a cycle until the remaining graph is acyclic;
    # rejected decisions contribute no provisional edges.
    while True:
        graph = {key: set(value) for key, value in base.items()}
        for _, additions in candidates.values():
            graph.update({key: set(value) for key, value in additions.items()})
        cycle = find_cycle(graph)
        if not cycle:
            break
        owners = {_node_owner(node) for node in cycle} & set(candidates)
        if not owners:  # Existing edges alone are cyclic: nothing is safe.
            for task_id in candidates:
                rejected[task_id] = '现有依赖存在环'
            candidates.clear()
            break
        for task_id in owners:
            rejected[task_id] = '依赖存在环'
            candidates.pop(task_id)
    for task_id in live:
        if task_id not in candidates and task_id not in rejected:
            rejected[task_id] = '规划结果未覆盖该任务'
    accepted = [candidates[task_id][0] for task_id in live if task_id in candidates]
    return accepted, rejected, ignored


def _validate_decision(raw: dict, task_id: str, phase: str, pool: dict,
                       low_confidence: bool) -> tuple[dict, dict[str, set]]:
    """``(decision, edges)`` for one target, checked in isolation (cycles later)."""
    action = raw.get('action')
    allowed = PLANNING_ACTIONS if phase == 'planning' else VERIFY_ACTIONS
    if action not in allowed:
        raise ValueError(f'不允许的规划动作：{action}')
    reason = _text(raw.get('reason'), 2000)
    if action == 'attention':
        return {'taskId': task_id, 'action': 'attention', 'reason': reason or '规划器无法确定安全方案'}, {}
    if low_confidence:
        # Uncertainty never executes work or accepts outputs.
        raise ValueError('规划器置信度低，需要人工确认')
    workspace = pool[task_id].get('workspace') or ''
    decision = {'taskId': task_id, 'action': action, 'reason': reason}
    if action == 'accept':
        summary = _text(raw.get('summary'), 400)
        if not summary:
            raise ValueError('验收结论需要摘要')
        decision.update(summary=summary, details=_text(raw.get('details')))
        return decision, {}
    if action == 'execute':
        depends = _ids(raw.get('dependsOn', []))
        _check_prerequisites(task_id, depends, pool)
        decision.update(dependsOn=depends, resources=canonical_claims(raw.get('resources'), workspace),
                        instructions=_full(raw.get('instructions'), '执行说明'),
                        acceptance=_full(raw.get('acceptance'), '验收标准'),
                        recoveryPolicy=_recovery(raw.get('recoveryPolicy')))
        return decision, {task_id: set(depends)}
    subtasks = raw.get('subtasks')
    if not isinstance(subtasks, list) or not 1 <= len(subtasks) <= MAX_SUBTASKS:
        raise ValueError(f'子任务数量须为 1–{MAX_SUBTASKS}')
    refs = [str(item.get('ref') or '').strip() if isinstance(item, dict) else '' for item in subtasks]
    if any(not ref or ':' in ref for ref in refs) or len(set(refs)) != len(refs) or set(refs) & set(pool):
        raise ValueError('子任务引用必须唯一且不能与现有任务 ID 冲突')
    # Root prerequisites: earlier non-child deps plus the decision's dependsOn.
    # Every child inherits them, so no child starts before the root could.
    declared = _ids(raw.get('dependsOn', []))
    _check_prerequisites(task_id, declared, pool)
    prior = list(pool[task_id].get('dependsOn') or [])
    inherited = list(dict.fromkeys([dep for dep in prior if pool.get(dep, {}).get('parentId') != task_id] + declared))

    def node(ref):
        return f'ref:{task_id}:{ref}'

    normalized, edges = [], {}
    for ref, item in zip(refs, subtasks):
        title, instructions = _text(item.get('title'), 200), _full(item.get('instructions'), '子任务说明')
        if not title or not instructions:
            raise ValueError('子任务需要标题和说明')
        depends = _ids(item.get('dependsOn', []))
        if ref in depends:
            raise ValueError('子任务不能依赖自身')
        if task_id in depends:
            raise ValueError('子任务不能依赖其父任务')
        depends += [dep for dep in inherited if dep not in depends]
        _check_prerequisites(task_id, [dep for dep in depends if dep not in refs], pool)
        edges[node(ref)] = {node(dep) if dep in refs else dep for dep in depends}
        normalized.append({'ref': ref, 'title': title, 'instructions': instructions,
                           'acceptance': _full(item.get('acceptance'), '子任务验收标准'), 'dependsOn': depends,
                           'resources': canonical_claims(item.get('resources'), workspace),
                           'recoveryPolicy': _recovery(item.get('recoveryPolicy'))})
    # The parent waits for its subtasks plus all prerequisites (old children
    # stay for revision receipts). Children never point back at the parent.
    edges[task_id] = set(prior) | set(declared) | {node(ref) for ref in refs}
    decision.update(dependsOn=inherited, subtasks=normalized)
    return decision, edges


def _check_prerequisites(task_id: str, depends: list[str], pool: dict) -> None:
    for dep in depends:
        if dep == task_id:
            raise ValueError('任务不能依赖自身')
        if dep not in pool:
            raise ValueError(f'依赖的任务不存在：{dep}')
        if pool[dep]['state'] in {'failed', 'cancelled'}:
            raise ValueError(f'依赖的任务已失败或取消：{dep}')
        if pool[dep].get('parentId') == task_id:
            raise ValueError('任务不能依赖自己的子任务')
