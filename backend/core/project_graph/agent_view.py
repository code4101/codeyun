"""Structured read-only graph views for AI agents (no base64 PRG parsing).

Pure functions over the canonical object map (codec.import_prg /
collaboration read_objects). Node bodies are supplied by a caller-provided
``body(node_id, node) -> list`` so linked documents keep their provider ACL.
Inline image data never leaves as base64; callers pass ``image_url(node_id, i)``.
"""
from __future__ import annotations

import re
from typing import Callable

from backend.core.project_graph.agent_content import plain_text
from backend.core.project_graph.node_timestamps import complete_node_timestamps

Body = Callable[[str, dict], list]
ImageUrl = Callable[[str, int], str]

INSTRUCTION_PREFIXES = ('#agent', 'agent 说明')
HASHTAG = re.compile(r'(?<![\w#])#([^\s#]+)')
SUMMARY_CHARS = 200
SORTS = ('created_desc', 'created_asc', 'updated_desc')


def is_edge(value: dict) -> bool:
    return 'Edge' in str(value.get('_', ''))


def split(objects: dict[str, dict], file_created_at: int | None = None) -> tuple[dict[str, dict], list[dict]]:
    """Stage nodes (legacy dates completed in memory only) and directed edges."""
    objects = complete_node_timestamps(objects, file_created_at)
    nodes = {k: v for k, v in objects.items() if not k.startswith('@') and isinstance(v, dict) and not is_edge(v)}
    edges = []
    for key, value in objects.items():
        if key.startswith('@') or not is_edge(value):
            continue
        refs = [x.get('$graphRef') for x in value.get('associationList', []) if isinstance(x, dict)]
        if len(refs) >= 2 and refs[0] in nodes and refs[1] in nodes:
            edges.append({'id': key, 'source': refs[0], 'target': refs[1], 'label': value.get('text', '') or ''})
    return nodes, edges


def title_of(node: dict) -> str:
    return str(node.get('text') or '')


def location(node: dict) -> tuple[float | None, float | None]:
    try:
        point = node['collisionBox']['shapes'][0]['location']
        return point['x'], point['y']
    except (KeyError, IndexError, TypeError):
        return None, None


def tags_of(node_id: str, node: dict, tagged: set[str]) -> list[str]:
    """`#word` tokens in the title, plus `tagged` when PG's tag panel lists the node."""
    tags = HASHTAG.findall(title_of(node))
    return tags + (['tagged'] if node_id in tagged else [])


def tagged_ids(objects: dict[str, dict]) -> set[str]:
    value = (objects.get('@tags') or {}).get('value') or []
    return {item.get('$graphRef') if isinstance(item, dict) else item for item in value
            if isinstance(item, (str, dict))} - {None}


def images_of(value) -> list[dict]:
    """Image blocks in document order; index is the stable per-body address."""
    found = []

    def visit(item):
        if isinstance(item, list):
            for child in item:
                visit(child)
        elif isinstance(item, dict):
            if item.get('type') == 'img' and isinstance(item.get('url'), str):
                found.append(item)
            visit(item.get('children', []))
    visit(value)
    return found


def image_data(url: str) -> tuple[str, str] | None:
    """(mime, base64) of an inline data URL, else None."""
    if url.startswith('data:image/') and ';base64,' in url:
        header, encoded = url.split(',', 1)
        return header[5:].split(';')[0], encoded
    return None


def image_url(url: str, node_id: str, index: int, address: ImageUrl) -> str:
    return address(node_id, index) if image_data(url) else url


def to_markdown(value, node_id: str = '', address: ImageUrl | None = None) -> str:
    """Compact Plate → Markdown; unknown blocks degrade to their text."""
    counter = iter(range(1_000_000))

    def inline(item) -> str:
        if isinstance(item, list):
            return ''.join(inline(x) for x in item)
        if not isinstance(item, dict):
            return ''
        if isinstance(item.get('text'), str):
            text = item['text']
            if text.strip() and item.get('code'):
                return f'`{text}`'
            if text.strip() and item.get('bold'):
                return f'**{text}**'
            return text
        if item.get('type') == 'a':
            return f"[{inline(item.get('children', []))}]({item.get('url', '')})"
        if item.get('type') == 'img':
            return block(item)
        return inline(item.get('children', []))

    def block(item) -> str:
        if not isinstance(item, dict):
            return ''
        kind = item.get('type')
        children = item.get('children', [])
        if kind == 'img':
            index = next(counter)
            url = item.get('url', '')
            return f'![image {index}]({image_url(url, node_id, index, address) if address else url})'
        if kind in {'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}:
            return '#' * int(kind[1]) + ' ' + inline(children)
        if kind == 'blockquote':
            return '> ' + inline(children)
        if kind == 'code_block':
            return '```\n' + plain_text(children) + '\n```'
        if kind == 'table':
            rows = [[inline(cell.get('children', [])).replace('|', '\\|').replace('\n', ' ')
                     for cell in row.get('children', []) if isinstance(cell, dict)]
                    for row in children if isinstance(row, dict)]
            if not rows:
                return ''
            width = max(len(r) for r in rows)
            rows = [r + [''] * (width - len(r)) for r in rows]
            lines = ['| ' + ' | '.join(rows[0]) + ' |', '|' + ' --- |' * width]
            return '\n'.join(lines + ['| ' + ' | '.join(r) + ' |' for r in rows[1:]])
        if kind in {'codeyun-conversation-question', 'codeyun-conversation-answer', 'codeyun-collapse'}:
            head = item.get('title') or ('历史提问' if kind.endswith('question') else '历史回复 · ' + str(item.get('application', 'AI')))
            return f'**{head}**\n\n' + '\n\n'.join(filter(None, (block(x) for x in children)))
        if any(isinstance(x, dict) and x.get('type') and x.get('type') not in {'a'} for x in children) \
                and kind not in {'p'}:
            return '\n\n'.join(filter(None, (block(x) for x in children)))
        text = inline(children)
        if item.get('listStyleType'):
            indent = '  ' * max(int(item.get('indent') or 1) - 1, 0)
            marker = '1.' if item['listStyleType'] == 'decimal' else '-'
            return f'{indent}{marker} {text}'
        return text

    if not isinstance(value, list):
        return ''
    return '\n\n'.join(part for part in (block(x) for x in value) if part.strip()).strip()


def degrees(edges: list[dict]) -> dict[str, int]:
    result: dict[str, int] = {}
    for edge in edges:
        result[edge['source']] = result.get(edge['source'], 0) + 1
        result[edge['target']] = result.get(edge['target'], 0) + 1
    return result


def is_instruction(node: dict) -> bool:
    return title_of(node).strip().lower().startswith(INSTRUCTION_PREFIXES)


def overview(objects: dict, meta: dict, body: Body, api_base: str, file_created_at: int | None = None) -> dict:
    nodes, edges = split(objects, file_created_at)
    candidates = sorted((k for k, v in nodes.items() if is_instruction(v)), key=lambda k: (nodes[k]['createdAt'], k))
    instruction = None
    if candidates:
        node_id = candidates[0]
        instruction = {'id': node_id, 'title': title_of(nodes[node_id]),
                       'text': plain_text(body(node_id, nodes[node_id])).strip()}
    return {**meta, 'nodeCount': len(nodes), 'edgeCount': len(edges),
            'instructionNode': instruction,
            'instructions': instruction['text'] if instruction else None,
            'api': endpoints(api_base)}


def endpoints(base: str) -> list[dict]:
    return [
        {'method': 'GET', 'path': f'{base}/overview', 'purpose': '标题、版本、规模、说明节点正文与接口清单'},
        {'method': 'GET', 'path': f'{base}/nodes?sort=created_desc|created_asc|updated_desc&limit=&offset=&q=',
         'purpose': '节点清单（时间、正文长度、连线度数、标签），q 按标题和正文子串过滤'},
        {'method': 'GET', 'path': f'{base}/graph?format=json|md', 'purpose': '节点与有向连线；md 为按连线方向组织的缩进树'},
        {'method': 'GET', 'path': f'{base}/nodes/{{node_id}}?depth=0|1|2',
         'purpose': '单节点正文（纯文本与 Markdown）、时间、入/出边邻居；depth 带出邻居正文摘要'},
        {'method': 'GET', 'path': f'{base}/nodes/{{node_id}}/images/{{index}}', 'purpose': '节点正文中第 index 张内嵌图片'},
        {'method': 'POST', 'path': f'{base}/nodes', 'body': '{title, body?, parentId?, expectedRevision?}',
         'purpose': '新建节点（editor）；body 为 Markdown/纯文本，存为节点的独立文档；parentId 自动连线并就近放置；返回 id、documentId 与 revision'},
        {'method': 'PATCH', 'path': f'{base}/nodes/{{node_id}}', 'body': '{title?, body?, expectedRevision?}',
         'purpose': '改标题或整体替换正文（editor）；独立文档节点的正文写入其文档（需文档 editor 权限），旧版内嵌正文仍原地替换'},
        {'method': 'DELETE', 'path': f'{base}/nodes/{{node_id}}?expectedRevision=', 'purpose': '删除节点及相连连线（editor）'},
        {'method': 'POST', 'path': f'{base}/edges', 'body': '{source, target, label?, expectedRevision?}',
         'purpose': '新建有向连线（editor）'},
        {'method': 'DELETE', 'path': f'{base}/edges/{{edge_id}}?expectedRevision=', 'purpose': '删除连线（editor）'},
        {'method': 'GET', 'path': f'{base}/nodes?todo=1', 'purpose': '只列带待办字段 todo 的节点（含 todo）'},
        {'method': 'PATCH', 'path': f'{base}/nodes/{{node_id}}', 'body': '{todo: {status?, device?, nextTime?, window?, priority?} | null}',
         'purpose': '待办部分更新（editor）；status=todo|doing|done|paused，device=mf|imac|mac|human|null，nextTime 为带时区 ISO 时间；null 移除待办'},
        {'method': 'GET', 'path': f'{base}/todos/due?now=', 'purpose': '到期待办（status=todo 且 nextTime<=now），含前置（label=前置 的入边）完成情况、ready 与 inWindow'},
    ]


def node_list(objects: dict, body: Body, sort: str = 'created_desc', limit: int = 50, offset: int = 0,
              q: str | None = None, file_created_at: int | None = None, todo_only: bool = False) -> dict:
    nodes, edges = split(objects, file_created_at)
    degree = degrees(edges)
    tagged = tagged_ids(objects)
    needle = (q or '').strip().casefold()
    items = []
    for node_id, node in nodes.items():
        value = body(node_id, node)
        text = plain_text(value).strip()
        if needle and needle not in title_of(node).casefold() and needle not in text.casefold():
            continue
        if todo_only and not isinstance(node.get('todo'), dict):
            continue
        items.append({'id': node_id, 'title': title_of(node), 'createdAt': node['createdAt'],
                      'updatedAt': node['updatedAt'], 'hasBody': bool(text or images_of(value)),
                      'bodyChars': len(text), 'degree': degree.get(node_id, 0),
                      'tags': tags_of(node_id, node, tagged)} | ({'todo': node['todo']} if isinstance(node.get('todo'), dict) else {}) | ({'todoLog': node['todoLog'][-5:]} if isinstance(node.get('todoLog'), list) else {}))
    field, reverse = {'created_desc': ('createdAt', True), 'created_asc': ('createdAt', False),
                      'updated_desc': ('updatedAt', True)}[sort]
    items.sort(key=lambda item: (item[field], item['id']), reverse=reverse)
    return {'total': len(items), 'offset': offset, 'limit': limit, 'sort': sort,
            'items': items[offset:offset + limit]}


def graph(objects: dict, file_created_at: int | None = None) -> dict:
    nodes, edges = split(objects, file_created_at)
    result = []
    for node_id, node in nodes.items():
        x, y = location(node)
        result.append({'id': node_id, 'title': title_of(node), 'createdAt': node['createdAt'],
                       'updatedAt': node['updatedAt'], 'x': x, 'y': y})
    result.sort(key=lambda item: (item['createdAt'], item['id']))
    return {'nodes': result, 'edges': edges}


def graph_markdown(objects: dict, title: str = '', file_created_at: int | None = None) -> str:
    """Directed forest: roots lack incoming edges; cycles start from the oldest
    unvisited node. A node reached again is shown as a `↺` back-reference."""
    nodes, edges = split(objects, file_created_at)
    order = lambda k: (nodes[k]['createdAt'], k)
    children: dict[str, list[tuple[str, str]]] = {k: [] for k in nodes}
    incoming = {k: 0 for k in nodes}
    for edge in edges:
        children[edge['source']].append((edge['target'], edge['label']))
        incoming[edge['target']] += 1
    for key in children:
        children[key].sort(key=lambda item: order(item[0]))
    connected = {e['source'] for e in edges} | {e['target'] for e in edges}
    lines = [f'# {title}'] if title else []
    seen: set[str] = set()

    def label(node_id: str) -> str:
        return (title_of(nodes[node_id]).replace('\n', ' ') or '(无标题)') + f' `{node_id}`'

    def walk(node_id: str, depth: int, edge_label: str = ''):
        prefix = '  ' * depth + '- ' + (f'[{edge_label}] ' if edge_label else '')
        if node_id in seen:
            lines.append(prefix + '↺ ' + label(node_id))
            return
        seen.add(node_id)
        lines.append(prefix + label(node_id))
        for target, text in children[node_id]:
            walk(target, depth + 1, text)

    roots = sorted((k for k in connected if not incoming[k]), key=order)
    for root in roots:
        walk(root, 0)
    for rest in sorted(connected - seen, key=order):
        if rest not in seen:
            walk(rest, 0)
    isolated = sorted(set(nodes) - connected, key=order)
    if isolated:
        lines += ['', '## 孤立节点'] + ['- ' + label(k) for k in isolated]
    return '\n'.join(lines) + '\n'


def node_detail(objects: dict, node_id: str, body: Body, address: ImageUrl, depth: int = 0,
                file_created_at: int | None = None) -> dict | None:
    nodes, edges = split(objects, file_created_at)
    node = nodes.get(node_id)
    if node is None:
        return None
    value = body(node_id, node)
    cache: dict[str, str] = {}

    def summary(key: str) -> str:
        if key not in cache:
            text = plain_text(body(key, nodes[key])).strip()
            cache[key] = text if len(text) <= SUMMARY_CHARS else text[:SUMMARY_CHARS] + '…'
        return cache[key]

    def neighbour(edge: dict, key: str) -> dict:
        item = {'id': key, 'title': title_of(nodes[key]), 'edgeId': edge['id'], 'label': edge['label']}
        if depth >= 1:
            item['summary'] = summary(key)
        return item

    incoming = [neighbour(e, e['source']) for e in edges if e['target'] == node_id]
    outgoing = [neighbour(e, e['target']) for e in edges if e['source'] == node_id]
    result = {'id': node_id, 'title': title_of(node), 'createdAt': node['createdAt'], 'updatedAt': node['updatedAt'],
              'text': block_text(value).strip(), 'markdown': to_markdown(value, node_id, address),
              'images': [{'index': i, 'url': image_url(img['url'], node_id, i, address)}
                         for i, img in enumerate(images_of(value))],
              'incoming': incoming, 'outgoing': outgoing}
    if depth >= 2:
        first = {n['id'] for n in incoming + outgoing}
        second = []
        for edge in edges:
            for near, far in ((edge['source'], edge['target']), (edge['target'], edge['source'])):
                if near in first and far != node_id and far not in first and far not in {s['id'] for s in second}:
                    second.append({'id': far, 'title': title_of(nodes[far]), 'via': near, 'summary': summary(far)})
        result['secondHop'] = second
    return result


def block_text(value) -> str:
    """Plain text with one line break between sibling blocks (plain_text joins
    nested blocks inline, which glues e.g. a question to the following answer)."""
    if isinstance(value, list):
        return '\n'.join(filter(None, (block_text(x) for x in value)))
    if not isinstance(value, dict):
        return ''
    children = value.get('children', [])
    if isinstance(value.get('text'), str) or not any(
            isinstance(x, dict) and x.get('type') and x.get('type') not in {'a'} for x in children):
        return plain_text(value)
    kind = value.get('type')
    inner = block_text(children)
    if kind in {'codeyun-conversation-question', 'codeyun-conversation-answer'}:
        return ('历史提问' if kind.endswith('question') else '历史回复 · ' + str(value.get('application', 'AI'))) + '：\n' + inner
    if kind == 'codeyun-collapse' and value.get('title'):
        return value['title'] + '\n' + inner
    return inner


# ---- Node-level writes: pure change builders over the object map ----------
# Each builder returns ``(changes, result)``; ``changes`` maps object id to its
# new value (None deletes). The API layer commits them as one CAS/room batch.

NODE_SIZE = (220, 76)
GAP = 40
LIST_ITEM = re.compile(r'^(\s*)([-*+]|\d+[.)])\s+(.*)$')


def markdown_to_plate(source: str) -> list[dict]:
    """Agent Markdown/plain text → editor details blocks (Plate value).

    Supports headings, quotes, bullet/ordered lists (indent by 2 spaces),
    fenced code and paragraphs; inline markup stays literal text.
    """
    blocks, lines, index = [], str(source or '').replace('\r\n', '\n').split('\n'), 0
    while index < len(lines):
        line = lines[index]
        index += 1
        if line.strip().startswith('```'):
            code = []
            while index < len(lines) and not lines[index].strip().startswith('```'):
                code.append(lines[index])
                index += 1
            index += 1
            blocks.append({'type': 'code_block', 'children': [
                {'type': 'code_line', 'children': [{'text': x}]} for x in code or ['']]})
            continue
        if not line.strip():
            continue
        heading = re.match(r'^(#{1,6})\s+(.*)$', line)
        item = LIST_ITEM.match(line)
        if heading:
            blocks.append({'type': f'h{len(heading.group(1))}', 'children': [{'text': heading.group(2)}]})
        elif line.lstrip().startswith('>'):
            blocks.append({'type': 'blockquote', 'children': [{'text': line.lstrip()[1:].lstrip()}]})
        elif item:
            blocks.append({'type': 'p', 'children': [{'text': item.group(3)}], 'indent': len(item.group(1)) // 2 + 1,
                           'listStyleType': 'disc' if item.group(2) in {'-', '*', '+'} else 'decimal'})
        else:
            blocks.append({'type': 'p', 'children': [{'text': line}]})
    return blocks


def rectangle(node: dict) -> tuple[float, float, float, float] | None:
    try:
        shape = node['collisionBox']['shapes'][0]
        return shape['location']['x'], shape['location']['y'], shape['size']['x'], shape['size']['y']
    except (KeyError, IndexError, TypeError):
        return None


def place(nodes: dict[str, dict], parent_id: str | None) -> tuple[float, float]:
    """Free spot right of the parent (scanning down), else below the whole graph."""
    boxes = [box for box in map(rectangle, nodes.values()) if box]
    width, height = NODE_SIZE

    def free(x, y):
        return all(x + width + GAP <= bx or bx + bw + GAP <= x or y + height + GAP <= by or by + bh + GAP <= y
                   for bx, by, bw, bh in boxes)
    parent = rectangle(nodes[parent_id]) if parent_id else None
    if parent:
        x, y = parent[0] + parent[2] + GAP * 2, parent[1]
        while not free(x, y):
            y += height + GAP
        return x, y
    if not boxes:
        return 0.0, 0.0
    return min(b[0] for b in boxes), max(b[1] + b[3] for b in boxes) + GAP * 2


def new_node(node_id: str, title: str, details: list, x: float, y: float, now: int) -> dict:
    return {'_': 'TextNode', 'uuid': node_id, 'text': title, 'details': details,
            'collisionBox': {'_': 'CollisionBox', 'shapes': [{'_': 'Rectangle',
                'location': {'_': 'Vector', 'x': x, 'y': y},
                'size': {'_': 'Vector', 'x': NODE_SIZE[0], 'y': NODE_SIZE[1]}}]},
            'color': {'_': 'Color', 'r': 0, 'g': 0, 'b': 0, 'a': 0}, 'fontScaleLevel': 0, 'sizeAdjust': 'auto',
            'fontFamily': '', 'fontWeight': '', 'borderStyle': 'solid', 'createdAt': now, 'updatedAt': now}


def new_edge(edge_id: str, source: str, target: str, label: str, now: int) -> dict:
    return {'_': 'LineEdge', 'associationList': [{'$graphRef': source}, {'$graphRef': target}],
            'color': {'_': 'Color', 'r': 0, 'g': 0, 'b': 0, 'a': 0},
            'targetRectangleRate': {'_': 'Vector', 'x': 0.01, 'y': 0.5},
            'sourceRectangleRate': {'_': 'Vector', 'x': 0.99, 'y': 0.5},
            'uuid': edge_id, 'text': label, 'lineType': 'solid', 'arrowType': 'default',
            'createdAt': now, 'updatedAt': now}


def order_with(objects: dict, added=(), removed=frozenset()) -> dict:
    order = [k for k in objects.get('@order', {}).get('value', []) if k not in removed]
    return {'value': order + [k for k in added if k not in order]}


def stage_node(objects: dict, node_id: str) -> dict | None:
    value = objects.get(node_id)
    return value if not node_id.startswith('@') and isinstance(value, dict) and not is_edge(value) else None


def add_node(objects: dict, node_id: str, edge_id: str, title: str, body: str | None,
             parent_id: str | None, now: int) -> tuple[dict, dict]:
    nodes, _ = split(objects)
    if parent_id and parent_id not in nodes:
        raise LookupError('父节点不存在')
    x, y = place(nodes, parent_id)
    changes = {node_id: new_node(node_id, title, markdown_to_plate(body) if body else [], x, y, now)}
    if parent_id:
        changes[edge_id] = new_edge(edge_id, parent_id, node_id, '', now)
    changes['@order'] = order_with(objects, list(changes))
    return changes, {'id': node_id, 'edgeId': edge_id if parent_id else None, 'x': x, 'y': y}


def edit_node(objects: dict, node_id: str, title: str | None, body: str | None, now: int) -> tuple[dict, dict]:
    from backend.core.project_graph.document_refs import document_ref
    before = stage_node(objects, node_id)
    if before is None:
        raise LookupError('节点不存在')
    after = dict(before)
    if title is not None:
        after['text'] = title
    if body is not None:
        if document_ref(before) is not None:
            raise PermissionError('节点正文是关联文档，请通过文档接口修改')
        after['details'] = markdown_to_plate(body)
    if after == before:
        return {}, {'id': node_id, 'changed': False}
    after['updatedAt'] = max(now, before.get('updatedAt') or 0, before.get('createdAt') or 0)
    return {node_id: after}, {'id': node_id, 'changed': True, 'updatedAt': after['updatedAt']}


def add_edge(objects: dict, edge_id: str, source: str, target: str, label: str, now: int) -> tuple[dict, dict]:
    if stage_node(objects, source) is None or stage_node(objects, target) is None:
        raise LookupError('连线端点节点不存在')
    return ({edge_id: new_edge(edge_id, source, target, label, now), '@order': order_with(objects, [edge_id])},
            {'id': edge_id, 'source': source, 'target': target, 'label': label})


def references(value, key: str) -> bool:
    if isinstance(value, dict):
        return value.get('$graphRef') == key or any(references(v, key) for v in value.values())
    if isinstance(value, list):
        return any(references(v, key) for v in value)
    return False


def remove(objects: dict, keys: set[str]) -> dict:
    """Delete objects; anything else still pointing at them refuses the delete."""
    for other, value in objects.items():
        if other not in keys and other != '@order' and any(references(value, k) for k in keys):
            raise PermissionError(f'对象仍被 {other} 引用，未删除')
    return {**{k: None for k in keys}, '@order': order_with(objects, removed=keys)}


def remove_edge(objects: dict, edge_id: str) -> tuple[dict, dict]:
    value = objects.get(edge_id)
    if edge_id.startswith('@') or not isinstance(value, dict) or not is_edge(value):
        raise LookupError('连线不存在')
    return remove(objects, {edge_id}), {'id': edge_id, 'deleted': True}


def remove_node(objects: dict, node_id: str) -> tuple[dict, dict]:
    if stage_node(objects, node_id) is None:
        raise LookupError('节点不存在')
    edges = {k for k, v in objects.items() if not k.startswith('@') and isinstance(v, dict) and is_edge(v)
             and references(v.get('associationList', []), node_id)}
    return remove(objects, {node_id} | edges), {'id': node_id, 'deleted': True, 'edges': sorted(edges)}
