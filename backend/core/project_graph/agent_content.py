"""Task mentions and replies in native Plate blocks, independent of execution.

Mentions are source text, never hidden commands in links/code or previous AI
reports. Stable paragraph IDs keep claims stable when other blocks move.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import mimetypes
import re
from pathlib import Path

# Public spellings map to native applications; legacy spellings remain valid.
MENTION_APPLICATIONS = {'cc': 'claude', 'cx': 'codex', 'claude': 'claude',
                        'codex': 'codex', 'opencode': 'opencode'}
_NAMES = '|'.join(re.escape(name) for name in MENTION_APPLICATIONS)
MENTION = re.compile(r'(?<![\w@/])@(' + _NAMES + r')\b', re.I)
NAME = re.compile(r'(?<![\w@/])@?(' + _NAMES + r')\b', re.I)
SKIP = {'a', 'link', 'code_block', 'code_line', 'code', 'pre'}


def plain_text(value) -> str:
    if isinstance(value, list):
        return '\n'.join(plain_text(x) for x in value)
    if not isinstance(value, dict):
        return ''
    if isinstance(value.get('text'), str):
        return value['text']
    kind = value.get('type')
    if kind in {'codeyun-conversation-question', 'codeyun-conversation-answer'}:
        label = '历史提问' if kind.endswith('question') else '历史回复 · ' + str(value.get('application', 'AI'))
        return label + '：\n' + plain_text(value.get('children', []))
    if kind == 'codeyun-collapse' and value.get('title'):
        return value['title'] + '\n' + plain_text(value.get('children', []))
    return ''.join(plain_text(x) for x in value.get('children', []))


def eligible_text(value) -> str:
    if not isinstance(value, dict) or value.get('type') in SKIP or value.get('code') or value.get('aiTaskId'):
        return ''
    if isinstance(value.get('text'), str):
        return value['text']
    return ''.join(eligible_text(x) for x in value.get('children', []))


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def source_value(block):
    """Ignore presentation and other consumed @s when checking question edits."""
    if isinstance(block, list):
        return [source_value(x) for x in block]
    if isinstance(block, dict):
        return {k: source_value(v) for k, v in block.items() if k not in {'id', 'collapsed'}}
    if isinstance(block, str):
        return MENTION.sub(lambda m: m.group(1), block)
    return block


def legacy_find_mentions(node: dict) -> list[dict]:
    """Return claims for numbered, +/− and ordinary question groups.

    A marker concludes the preceding group. No numbering is removed or
    rewritten; a group can contain arbitrary rich text and images.
    """
    found, group = [], []
    for block in node.get('details') or []:
        if not isinstance(block, dict) or block.get('aiTaskId'):
            continue
        text = eligible_text(block)
        matches = list(MENTION.finditer(text))
        group.append(block)
        for match in matches:
            occurrence = sum(1 for name in NAME.finditer(text) if name.start() < match.start())
            anchor = block.get('id') or digest(source_value(block))
            found.append({'application': MENTION_APPLICATIONS[match.group(1).lower()], 'anchor': anchor,
                          'occurrence': occurrence, 'marker': match.group(0),
                          'sourceHash': digest(source_value(group)),
                          'question': plain_text(group), 'blocks': copy.deepcopy(group)})
        if matches:
            group = []
    return found


def find_mentions(node: dict) -> list[dict]:
    from .conversation_content import find_mentions as find
    return find(node)


def claim_key(node_id: str, mention: dict) -> str:
    return digest([node_id, mention['anchor'], mention['occurrence'], mention['application']])


def connected_context(objects: dict, node_id: str) -> dict:
    """Undirected connectivity, retaining edge directions/labels in the index.

    Only graph edges establish context, not incidental group/gallery references.
    Full details are deliberately absent from this index.
    """
    nodes = {k: v for k, v in objects.items() if not k.startswith('@') and 'Edge' not in str(v.get('_', ''))}
    adjacency = {k: set() for k in nodes}
    edges = []
    for key, value in objects.items():
        if 'Edge' not in str(value.get('_', '')):
            continue
        refs = [x.get('$graphRef') for x in value.get('associationList', []) if isinstance(x, dict)]
        if len(refs) < 2 or refs[0] not in nodes or refs[1] not in nodes:
            continue
        a, b = refs[:2]
        adjacency[a].add(b)
        adjacency[b].add(a)
        edges.append({'id': key, 'source': a, 'target': b, 'label': value.get('text', '')})
    seen, queue = set(), [node_id]
    while queue:
        current = queue.pop()
        if current in seen or current not in nodes:
            continue
        seen.add(current)
        queue.extend(adjacency[current] - seen)
    return {'nodes': [{'id': k, 'title': nodes[k].get('text', ''), 'hasDetails': bool(nodes[k].get('details'))}
                      for k in sorted(seen)],
            'edges': [edge for edge in edges if edge['source'] in seen and edge['target'] in seen]}


def parse_reply(text: str) -> dict:
    text = text.strip()
    # Native applications sometimes prepend a progress sentence to a fenced
    # final receipt. Only unwrap a complete trailing fence, never arbitrary
    # JSON quoted in the middle of a response.
    fenced = re.search(r'(?:^|\n)```(?:json)?[ \t]*\r?\n(.*?)\r?\n```\s*$', text, re.S | re.I)
    if fenced:
        text = fenced.group(1).strip()
    if text.startswith('```'):
        text = '\n'.join(text.splitlines()[1:-1])
    try:
        reply = json.loads(text)
    except ValueError:
        # A native application can emit a short progress preface followed by
        # its final JSON. Accept only a complete final object at the end.
        reply = None
        decoder = json.JSONDecoder()
        for start, character in enumerate(text):
            if character != '{':
                continue
            try:
                candidate, end = decoder.raw_decode(text[start:])
            except ValueError:
                continue
            if not text[start + end:].strip() and isinstance(candidate, dict) and 'outcome' in candidate:
                reply = candidate
                break
        if reply is None:
            raise ValueError('Missing final JSON report')
    if not isinstance(reply, dict) or reply.get('outcome') not in {'completed', 'blocked', 'incomplete'}:
        raise ValueError('Agent must return a structured outcome')
    if not isinstance(reply.get('summary'), str) or not reply['summary'].strip():
        raise ValueError('Agent summary is required')
    if not isinstance(reply.get('details', ''), str) or not isinstance(reply.get('images', []), list):
        raise ValueError('Invalid details/images')
    return reply


def reply_blocks(task_id: str, reply: dict) -> list[dict]:
    def paragraph(text):
        return {'type': 'p', 'children': [{'text': text}], 'aiTaskId': task_id}
    summary = reply['summary'].strip()
    details = reply.get('details', '').strip()
    if len(summary) > 180:
        first = re.split(r'(?<=[。！？.!?])\s*', summary, maxsplit=1)[0]
        brief = first if len(first) <= 160 else summary[:160] + '…'
        details = summary + ('\n\n' + details if details else '')
        summary = brief
    blocks = [paragraph('+、' + summary)]
    if details:
        blocks.append({'type': 'codeyun-collapse', 'title': 'AI 处理详情', 'collapsed': True,
                       'aiTaskId': task_id,
                       'children': [paragraph(x) for x in details.splitlines() if x.strip()]})
    for item in reply.get('images', []):
        if not isinstance(item, dict):
            raise ValueError('Invalid image')
        path = Path(item['path']).resolve(strict=True)
        mime = mimetypes.guess_type(path.name)[0]
        if mime not in {'image/png', 'image/jpeg', 'image/webp', 'image/gif'} or path.stat().st_size > 10_000_000:
            raise ValueError('Unsupported/oversized report image')
        from PIL import Image
        with Image.open(path) as image:
            image.verify()
        blocks.append({'type': 'img', 'url': f'data:{mime};base64,' + base64.b64encode(path.read_bytes()).decode(),
                       'children': [{'text': ''}], 'aiTaskId': task_id})
        if item.get('caption'):
            blocks.append(paragraph(str(item['caption'])))
    return blocks


def legacy_apply_reply(node: dict, task: dict, blocks: list[dict]) -> dict:
    """Idempotent surgical merge. Changed questions fail; unrelated edits survive."""
    task_id = task['id']
    if any(block.get('aiTaskId') == task_id for block in node.get('details', []) if isinstance(block, dict)):
        return node
    # Linked-document tasks are claimed by document identity (agent_sources.py).
    subject = task.get('claimSubject') or task['nodeId']
    matching = [m for m in find_mentions(node) if claim_key(subject, m) == task['claimKey']]
    if len(matching) != 1 or matching[0]['sourceHash'] != task['sourceHash']:
        raise ValueError('原提问或标记已改变；保留报告，等待人工合并')
    mention = matching[0]
    result = copy.deepcopy(node)
    for index, block in enumerate(result['details']):
        anchor = block.get('id') or digest(source_value(block))
        if anchor != mention['anchor']:
            continue
        # Walk eligible leaves, including split formatting runs, deleting one @.
        offset = next(m.start() for m in NAME.finditer(eligible_text(block))
                      if sum(1 for n in NAME.finditer(eligible_text(block)) if n.start() < m.start()) == mention['occurrence'])
        def consume(value):
            nonlocal offset
            if value.get('type') in SKIP or value.get('code'):
                return
            if isinstance(value.get('text'), str):
                if 0 <= offset < len(value['text']):
                    value['text'] = value['text'][:offset] + value['text'][offset + 1:]
                    offset = -1
                elif offset >= 0:
                    offset -= len(value['text'])
            else:
                for child in value.get('children', []):
                    consume(child)
        consume(block)
        result['details'][index + 1:index + 1] = copy.deepcopy(blocks)
        return result
    raise ValueError('找不到原标记')


def apply_reply(node: dict, task: dict, blocks: list[dict]) -> dict:
    from .conversation_content import apply_reply as apply
    return apply(node, task, blocks)
