"""Reloadable graph reading projections only. No storage, state, tasks or writes.

One call retains one implementation namespace, including its callback reads.
Formatting helpers and permission-aware body callbacks remain stable providers.
"""
from __future__ import annotations
from backend.core.project_graph.agent_view import (Body, ImageUrl, split, is_instruction,
    plain_text, title_of, degrees, tagged_ids, tags_of, location, SORTS, SUMMARY_CHARS,
    to_markdown, block_text, image_url, images_of, endpoints)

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
