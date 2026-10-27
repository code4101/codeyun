"""GAI's document semantics: raw questions become native conversations once.

Task claims still use the original paragraph ID and marker occurrence. Wrapping,
answer arrival and tab selection never change a round's question hash.
"""
from __future__ import annotations

import copy
import re

from . import conversations as model
from .agent_content import MENTION, NAME, SKIP, digest, eligible_text, source_value, plain_text

ENTRY = re.compile(r'^\s*(?:\d+|\+)、')
HEADINGS = {f'h{i}' for i in range(1, 7)}


def _text(block):
    text = eligible_text(block)
    if block.get('type') == 'codeyun-collapse' and not block.get('aiTaskId'):
        text += '\n' + (block.get('title') or '')
    return text


def _entry(block):
    return (not block.get('listStyleType') and block.get('type') in {'p', 'codeyun-collapse'}
            and ENTRY.match(block.get('title', '') if block.get('type') == 'codeyun-collapse' else plain_text(block)))


def _scan(blocks, path=(), *, whole=False, **scope):
    found, group, legacy, start = [], [], [], 0
    canonical = digest(source_value(blocks)) if whole else None
    for index, block in enumerate(blocks):
        if not isinstance(block, dict):
            continue
        if block.get('aiTaskId') or block.get('type') == model.CONVERSATION:
            group, start = [], index + 1
            continue
        if not whole and block.get('type') in HEADINGS and not MENTION.search(_text(block)):
            # Dates/chapters remain document structure, outside the new topic.
            legacy.append(block)
            group, start = [], index + 1
            continue
        if not whole and (block.get('type') in HEADINGS or _entry(block)):
            group, start = [], index
        group.append(block)
        legacy.append(block)
        text = _text(block)
        for match in MENTION.finditer(text):
            question = blocks if whole else group
            source_hash = canonical or digest(source_value(question))
            found.append({
                **scope, 'application': {'cc': 'claude', 'cx': 'codex', 'claude': 'claude',
                                         'codex': 'codex', 'opencode': 'opencode'}[match.group(1).lower()],
                'anchor': block.get('id') or digest(source_value(block)),
                'occurrence': sum(1 for name in NAME.finditer(text) if name.start() < match.start()),
                'marker': match.group(0), 'markerOffset': match.start(),
                'sourceHash': source_hash, 'legacySourceHash': digest(source_value(legacy)),
                'question': plain_text(question), 'blocks': copy.deepcopy(question),
                'path': [*path, index], 'rangeStart': start, 'rangeEnd': index + 1,
            })
        if MENTION.search(text) and not whole:
            group, start = [], index + 1
        if MENTION.search(eligible_text(block)):
            legacy = []
    return found


def find_mentions(node):
    """Find executable user questions, never AI answers or unrelated rounds."""
    blocks = node.get('details') or []
    found = _scan(blocks, scopeKind='raw')
    for index, conversation in enumerate(blocks):
        if not isinstance(conversation, dict) or conversation.get('type') != model.CONVERSATION:
            continue
        waiting = False
        for child_index, turn in enumerate(conversation.get('children', [])):
            scope = {'conversationId': conversation['conversationId'], 'conversationIndex': index}
            if turn.get('type') == model.TURN:
                question = model.question_of(turn)
                if question is None:
                    continue
                question_index = turn['children'].index(question)
                current = _scan(question['children'], [index, child_index, question_index], whole=True,
                                scopeKind='question', roundId=turn['roundId'], **scope)
                for mention in current:
                    if question.get('initialSourceHash') == mention['sourceHash']:
                        mention['legacySourceHash'] = question.get('legacySourceHash', mention['sourceHash'])
                found.extend(current)
                waiting = waiting or bool(current)
            elif turn.get('type') == model.DRAFT and not waiting:
                found.extend(_scan(turn['children'], [index, child_index], whole=True,
                                   scopeKind='draft', **scope))
    return found


def same_source(mention, task):
    return task['sourceHash'] in {mention['sourceHash'], mention.get('legacySourceHash')}


# Entry markers only split questions while organizing; folded titles drop them.
ENTRY_MARKERS = re.compile(r'^\s*(?:(?:\d+|\+)、\s*)+')


def display_title(title):
    """Conversation header title without @ mentions or ``1、`` / ``+、`` markers."""
    return ENTRY_MARKERS.sub('', MENTION.sub('', title or '')).strip() or '对话'


def prepare_conversations(blocks, subject, *, only_claims=None):
    """Pure, idempotent claim-time promotion, preserving all original block IDs."""
    from .agent_content import claim_key
    result = copy.deepcopy(blocks)
    mentions = find_mentions({'details': blocks})
    selected = [m for m in mentions if m['scopeKind'] != 'question'
                and (only_claims is None or claim_key(subject, m) in only_claims)]
    drafts, raw = {}, {}
    for mention in selected:
        if mention['scopeKind'] == 'draft':
            drafts.setdefault(mention['conversationIndex'], mention)
        else:
            raw.setdefault((mention['rangeStart'], mention['rangeEnd']), mention)
    for index, mention in drafts.items():
        draft = result[index]['children'][mention['path'][1]]
        seed = subject + ':draft:' + str(draft.get('id') or digest(source_value(draft)))
        result[index] = model.append_turn(result[index], draft['children'], seed)
    # Reverse ranges keep untouched paragraph locations and original order.
    for (start, end), mention in sorted(raw.items(), reverse=True):
        question = result[start:end]
        first = question[0]
        seed = subject + ':question:' + str(first.get('id') or digest(source_value(first)))
        title = first.get('title') if first.get('type') == 'codeyun-collapse' else None
        conversation = model.make_conversation(question, seed, title=title)
        conversation['title'] = display_title(conversation['title'])
        stored = model.question_of(model.turns(conversation)[0])
        stored.update(initialSourceHash=mention['sourceHash'], legacySourceHash=mention['legacySourceHash'])
        result[start:end] = [conversation]
    return result


def history_for(node, task):
    """History is tied to the round identity, independent of the visible tab."""
    if not task.get('conversationId'):
        return []
    for block in node.get('details', []):
        if block.get('type') == model.CONVERSATION and block.get('conversationId') == task['conversationId']:
            if not any(turn['roundId'] == task.get('roundId') for turn in model.turns(block)):
                raise ValueError('原对话轮次已删除')
            return model.history_blocks(block, task['roundId'])
    raise ValueError('原对话已删除')


def canonical_source(blocks):
    """Flatten only user input for the quiet gate; generated replies don't type."""
    result = []
    for block in blocks:
        if not isinstance(block, dict) or block.get('aiTaskId'):
            continue
        if block.get('type') == model.CONVERSATION:
            for child in block.get('children', []):
                if child.get('type') == model.TURN:
                    question = model.question_of(child)
                    if question:
                        result.extend(canonical_source(question['children']))
                elif child.get('type') == model.DRAFT:
                    result.extend(canonical_source(child['children']))
        elif block.get('type') == 'p' and not plain_text(block).strip():
            continue
        else:
            result.append(block)
    return result


def _answer_blocks(blocks):
    """Display the full verified answer in its tab, retaining rich media."""
    result = []
    for block in copy.deepcopy(blocks):
        if block.get('type') == 'codeyun-collapse' and block.get('title') == 'AI 处理详情':
            result.extend(block['children'])
        else:
            result.append(block)
    if result and result[0].get('type') == 'p':
        leaves = result[0].get('children', [])
        if leaves and isinstance(leaves[0].get('text'), str):
            leaves[0]['text'] = leaves[0]['text'].removeprefix('+、')
    return result


def _contains_task(blocks, task_id):
    return any(isinstance(b, dict) and (b.get('aiTaskId') == task_id
               or _contains_task(b.get('children', []), task_id)) for b in blocks)


def apply_reply(node, task, blocks):
    """One existing task writes one answer into one round, without changing peers."""
    from .agent_content import claim_key
    if _contains_task(node.get('details', []), task['id']):
        return node
    subject = task.get('claimSubject') or task['nodeId']
    current = [m for m in find_mentions(node) if claim_key(subject, m) == task['claimKey']]
    if len(current) != 1 or not same_source(current[0], task):
        raise ValueError('原提问或标记已改变；保留报告，等待人工合并')
    if task.get('conversationId') and (current[0].get('conversationId'), current[0].get('roundId')) != (task['conversationId'], task.get('roundId')):
        raise ValueError('原对话轮次已改变')
    result = copy.deepcopy(node)
    result['details'] = prepare_conversations(result['details'], subject, only_claims={task['claimKey']})
    matching = [m for m in find_mentions(result) if claim_key(subject, m) == task['claimKey']]
    if len(matching) != 1 or matching[0]['scopeKind'] != 'question':
        raise ValueError('找不到原对话轮次')
    mention = matching[0]
    block = result['details']
    for part in mention['path']:
        block = block[part] if isinstance(block, list) else block['children'][part]
    offset = mention['markerOffset']
    body_length = len(eligible_text(block))
    if offset > body_length:
        at = offset - body_length - 1
        block['title'] = block['title'][:at] + block['title'][at + 1:]
    else:
        def consume(value):
            nonlocal offset
            if value.get('type') in SKIP or value.get('code') or value.get('aiTaskId'):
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
    index = mention['conversationIndex']
    result['details'][index] = model.append_answer(result['details'][index], mention['roundId'],
        task['id'], task['application'], _answer_blocks(blocks))
    return result
