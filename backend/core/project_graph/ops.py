"""Atomic PG operations compiled into object changes (pure; no session, no I/O).

One vocabulary for canvas gestures, agent endpoints and collaboration replay:
`compile_ops(objects, ops, now) -> (changes, results)`. `changes` maps object id
to its final value (None = deleted) and only lists objects that differ from
`objects`; callers land it through room.commit / the PRG CAS path, which keep
the authoritative graph validation. Errors follow commit_objects: LookupError →
404, PermissionError → 409, ValueError → 422.

Document existence and ACL for `attach_doc` belong to the caller (provider API);
here it only rewrites the node's reference and refuses to drop an inline body.
"""
import copy
import uuid
from typing import Any

from backend.core.project_graph import agent_view as view
from backend.core.project_graph import document_refs as refs

MAX_OPS = 200
NODE_PATCH = {'title', 'color', 'fontScaleLevel'}
EDGE_PATCH = {'label', 'color'}


def _id(op: dict, key: str = 'id') -> str:
    value = op.get(key)
    if not isinstance(value, str) or not value or value.startswith('@') or len(value) > 200:
        raise ValueError(f'无效对象 ID：{key}')
    return value


def _number(op: dict, key: str) -> float:
    value = op.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or abs(value) > 1e9:
        raise ValueError(f'无效坐标：{key}')
    return float(value)


def _patch(op: dict, allowed: set[str]) -> dict:
    patch = op.get('patch')
    if not isinstance(patch, dict) or not patch or set(patch) - allowed:
        raise ValueError(f'补丁只允许字段：{"、".join(sorted(allowed))}')
    return patch


def _color(value: Any) -> dict:
    if not isinstance(value, dict) or any(not isinstance(value.get(c), (int, float)) or isinstance(value.get(c), bool)
                                          for c in 'rgba'):
        raise ValueError('颜色需为 {r,g,b,a}')
    return {'_': 'Color', **{c: value[c] for c in 'rgba'}}


def _touch(before: dict, after: dict, now: int) -> dict:
    after['updatedAt'] = max(now, before.get('updatedAt') or 0, before.get('createdAt') or 0)
    return after


def _edge(objects: dict, edge_id: str) -> dict:
    value = objects.get(edge_id)
    if not isinstance(value, dict) or not view.is_edge(value):
        raise LookupError('连线不存在')
    return value


def _node(objects: dict, node_id: str) -> dict:
    value = view.stage_node(objects, node_id)
    if value is None:
        raise LookupError('节点不存在')
    return value


def _fresh(objects: dict, object_id: str) -> str:
    if object_id in objects:
        raise ValueError(f'对象已存在：{object_id}')
    return object_id


def _moved(node: dict, x: float, y: float, now: int) -> dict:
    after = copy.deepcopy(node)
    try:
        location = after['collisionBox']['shapes'][0]['location']
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError('节点没有可移动的位置') from exc
    location['x'], location['y'] = x, y
    return _touch(node, after, now)


def apply_op(objects: dict, op: dict, now: int) -> tuple[dict, dict]:
    """One operation → (changes, result) against `objects` (not mutated)."""
    if not isinstance(op, dict):
        raise ValueError('无效操作')
    kind = op.get('op')
    if kind == 'create_node':
        node_id = _fresh(objects, _id(op))
        parent_id = op.get('parentId') or None
        # The provider owns IDs: a parent link without an explicit edgeId gets a fresh one.
        edge_id = (_fresh(objects, _id(op, 'edgeId')) if op.get('edgeId') is not None else str(uuid.uuid4())) if parent_id else ''
        title = op.get('title', '')
        if not isinstance(title, str) or len(title) > 2000:
            raise ValueError('无效标题')
        changes, result = view.add_node(objects, node_id, edge_id, title, None, parent_id, now)
        if 'x' in op or 'y' in op:
            x, y = _number(op, 'x'), _number(op, 'y')
            changes[node_id] = _moved(changes[node_id], x, y, now)
            result = {**result, 'x': x, 'y': y}
        return changes, result
    if kind == 'update_node':
        node_id, patch = _id(op), _patch(op, NODE_PATCH)
        before = _node(objects, node_id)
        after = dict(before)
        if 'title' in patch:
            if not isinstance(patch['title'], str) or len(patch['title']) > 2000:
                raise ValueError('无效标题')
            after['text'] = patch['title']
        if 'color' in patch:
            after['color'] = _color(patch['color'])
        if 'fontScaleLevel' in patch:
            if not isinstance(patch['fontScaleLevel'], int) or isinstance(patch['fontScaleLevel'], bool):
                raise ValueError('无效字号级别')
            after['fontScaleLevel'] = patch['fontScaleLevel']
        if after == before:
            return {}, {'id': node_id, 'changed': False}
        return {node_id: _touch(before, after, now)}, {'id': node_id, 'changed': True}
    if kind == 'move_node':
        node_id = _id(op)
        return {node_id: _moved(_node(objects, node_id), _number(op, 'x'), _number(op, 'y'), now)}, {'id': node_id}
    if kind == 'move_nodes':
        moves = op.get('moves')
        if not isinstance(moves, list) or not 1 <= len(moves) <= MAX_OPS:
            raise ValueError('无效移动批次')
        changes = {}
        for move in moves:
            node_id = _id(move)
            if node_id in changes:
                raise ValueError(f'重复移动节点：{node_id}')
            changes[node_id] = _moved(_node(objects, node_id), _number(move, 'x'), _number(move, 'y'), now)
        return changes, {'ids': list(changes)}
    if kind == 'attach_doc':
        node_id = _id(op, 'nodeId')
        before = _node(objects, node_id)
        doc_id = op.get('docId')
        state = refs.node_state(before)
        if state == 'inline':
            raise PermissionError('节点已有内联正文；请先转为独立文档，避免覆盖原正文')
        details = refs.ref_details(doc_id) if doc_id is not None else []
        if before.get('details') == details or (not details and state == 'none'):
            return {}, {'nodeId': node_id, 'docId': refs.document_ref(before), 'changed': False}
        return ({node_id: _touch(before, {**before, 'details': details}, now)},
                {'nodeId': node_id, 'docId': refs.document_ref({'details': details}), 'changed': True})
    if kind == 'delete_node':
        return view.remove_node(objects, _id(op))
    if kind == 'create_edge':
        edge_id = _fresh(objects, _id(op))
        label = op.get('label', '')
        if not isinstance(label, str) or len(label) > 2000:
            raise ValueError('无效连线标签')
        return view.add_edge(objects, edge_id, _id(op, 'source'), _id(op, 'target'), label, now)
    if kind == 'append_todo_log':
        # Scheduler actions, kept apart from the body (last 20 lines).
        from backend.core.project_graph.todo_scheduler import append_log
        node_id, line = _id(op), op.get('line')
        if not isinstance(line, str) or not line.strip() or len(line) > 300:
            raise ValueError('无效待办日志')
        before = _node(objects, node_id)
        return {node_id: {**before, 'todoLog': append_log(before.get('todoLog'), line)}}, {'id': node_id, 'line': line}
    if kind == 'update_todo':
        from backend.core.project_graph.todos import patch_todo
        node_id = _id(op)
        before = _node(objects, node_id)
        todo = patch_todo(before.get('todo'), op.get('todo'))
        if todo == before.get('todo'):
            return {}, {'id': node_id, 'changed': False, 'todo': todo}
        after = {key: value for key, value in before.items() if key != 'todo'} | ({'todo': todo} if todo is not None else {})
        return {node_id: _touch(before, after, now)}, {'id': node_id, 'changed': True, 'todo': todo}
    if kind == 'update_edge':
        edge_id, patch = _id(op), _patch(op, EDGE_PATCH)
        before = _edge(objects, edge_id)
        after = dict(before)
        if 'label' in patch:
            if not isinstance(patch['label'], str) or len(patch['label']) > 2000:
                raise ValueError('无效连线标签')
            after['text'] = patch['label']
        if 'color' in patch:
            after['color'] = _color(patch['color'])
        if after == before:
            return {}, {'id': edge_id, 'changed': False}
        return {edge_id: _touch(before, after, now)}, {'id': edge_id, 'changed': True}
    if kind == 'delete_edge':
        return view.remove_edge(objects, _id(op))
    raise ValueError(f'未知操作：{kind}')


def compile_ops(objects: dict, ops: list, now: int) -> tuple[dict, list[dict]]:
    """Apply `ops` in order on a working copy; later ops see earlier ones.

    Returns (changes, results): changes holds the final value of every object
    that differs from `objects` (None = deleted); a batch that creates and then
    deletes the same object leaves no change for it.
    """
    if not isinstance(ops, list) or not 1 <= len(ops) <= MAX_OPS:
        raise ValueError('无效操作批次')
    working = dict(objects)
    results = []
    for op in ops:
        changes, result = apply_op(working, op, now)
        for key, value in changes.items():
            if value is None:
                working.pop(key, None)
            else:
                working[key] = value
        results.append(result)
    keys = set(objects) | set(working)
    return {key: working.get(key) for key in keys if working.get(key) != objects.get(key)}, results
