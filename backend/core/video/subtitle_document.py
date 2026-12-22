"""Owner-scoped structured subtitle documents.

The source transcript is a timeline of immutable cues. A personal document stores
text overlays, paragraph blocks referencing stable cue IDs, and untimed Markdown
cells. Document operations cannot clone or rewrite a cue's media timestamps.
"""
from __future__ import annotations

from bisect import bisect_left
from copy import deepcopy
import hashlib
import json
import math
import re
import uuid

SCHEMA = 'video-study-subtitle-document/v1'
BLOCK_KINDS = {'paragraph', 'heading'}
_COMMAND_ACTIONS = {
    'set_block_text', 'set_cue_text', 'split_block', 'join_blocks',
    'move_block', 'set_block_kind', 'reset_blocks',
    'insert_markdown', 'set_markdown', 'delete_markdown',
}
_TRANSITION = re.compile(
    r'^(那(?:么|所以|我|接下来)|但(?:是)?|不过|然而|其实|所以|总之|换句话说|'
    r'另一方面|接下来|首先|其次|最后|相比之下|给不了解|一是|二是)'
)
_TERMINAL = re.compile(r'[。！？!?…]["”’」』）】》\]]*\s*$')


def _json_copy(value):
    return deepcopy(value)


def _clean_fragments(value) -> list[dict]:
    result = []
    for item in value or []:
        try:
            row = {
                'from': max(0, int(item['from'])),
                'to': max(0, int(item['to'])),
                'start': float(item['start']),
                'end': float(item['end']),
            }
        except (KeyError, TypeError, ValueError):
            continue
        if row['to'] > row['from'] and math.isfinite(row['start']) and math.isfinite(row['end']):
            result.append(row)
    return result


def source_digest(segments: list[dict]) -> str:
    """Hash the fact layer without including personal text overlays."""
    facts = []
    for segment in segments:
        facts.append({
            'start': float(segment.get('start', 0)),
            'end': float(segment.get('end', 0)),
            'text': str(segment.get('text', '')),
            'fragments': _clean_fragments(segment.get('fragments')),
        })
    return hashlib.sha256(json.dumps(facts, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def _cue(index: int, segment: dict) -> dict:
    text = str(segment.get('text', ''))
    fragments = _clean_fragments(segment.get('fragments'))
    facts = {key: _json_copy(value) for key, value in segment.items()
             if key not in {'text', 'fragments', 'cueId'}}
    return {
        'id': f'cue-{index + 1:04d}',
        'start': float(segment.get('start', 0)),
        'end': float(segment.get('end', 0)),
        'text': text,
        'sourceText': text,
        'sourceFragments': fragments,
        'fragments': deepcopy(fragments),
        'facts': facts,
    }


def _default_groups(cues: list[dict]) -> list[list[str]]:
    """Combine natural cues into readable paragraphs without cutting mid-sentence."""
    if not cues:
        return []
    groups: list[list[str]] = []
    first = 0
    while first < len(cues):
        chars = 0
        chosen = first
        for end in range(first, len(cues)):
            current = cues[end]
            chars += len(current['text'].strip())
            nxt = cues[end + 1] if end + 1 < len(cues) else None
            duration = current['end'] - cues[first]['start']
            gap = nxt['start'] - current['end'] if nxt else 0
            complete = bool(_TERMINAL.search(current['text'].strip()))
            shift = bool(nxt and _TRANSITION.match(nxt['text'].strip()))
            chosen = end
            if nxt is None:
                break
            if chars >= 190 or duration >= 45 or gap >= 2.5:
                break
            if shift and chars >= 24 and (complete or chars >= 35):
                break
            if chars >= 45 and (
                    (complete and (chars >= 75 or shift or gap >= 1.2))
                    or chars >= 120 or duration >= 28 or gap >= 1.5):
                break
        groups.append([cue['id'] for cue in cues[first:chosen + 1]])
        first = chosen + 1
    return groups


def new_document(segments: list[dict]) -> dict:
    cues = [_cue(index, segment) for index, segment in enumerate(segments)]
    return {
        'schema': SCHEMA,
        'sourceDigest': source_digest(segments),
        'cues': cues,
        'blocks': [
            {'id': f'block-{index + 1:04d}', 'kind': 'paragraph', 'cueIds': cue_ids}
            for index, cue_ids in enumerate(_default_groups(cues))
        ],
    }


def _validate(document: dict) -> None:
    if document.get('schema') != SCHEMA:
        raise ValueError('字幕文档版本不兼容')
    cues = document.get('cues')
    blocks = document.get('blocks')
    if not isinstance(cues, list) or not isinstance(blocks, list):
        raise ValueError('字幕文档结构不合法')
    cue_ids: list[str] = []
    for cue in cues:
        cue_id = cue.get('id')
        if not isinstance(cue_id, str) or not cue_id:
            raise ValueError('字幕句子缺少稳定 ID')
        cue_ids.append(cue_id)
        start, end = cue.get('start'), cue.get('end')
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
            raise ValueError('字幕时间不合法')
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end < start:
            raise ValueError('字幕时间不合法')
        if not isinstance(cue.get('text'), str) or len(cue['text']) > 5000:
            raise ValueError('字幕文本不合法')
    if len(cue_ids) != len(set(cue_ids)):
        raise ValueError('字幕句子 ID 重复')
    if cues and not blocks:
        raise ValueError('字幕段落不能全部删除')
    seen: list[str] = []
    for block in blocks:
        if block.get('kind') == 'markdown':
            if block.get('cueIds') != [] or not _valid_markdown(block.get('text')):
                raise ValueError('Markdown 块内容不合法')
            continue
        if block.get('kind') not in BLOCK_KINDS:
            raise ValueError('字幕段落类型不合法')
        ids = block.get('cueIds')
        if not isinstance(ids, list) or not ids:
            raise ValueError('字幕段落不能为空')
        seen.extend(ids)
    if len(seen) != len(set(seen)) or set(seen) != set(cue_ids):
        raise ValueError('字幕段落必须完整且唯一引用全部句子')


def load_saved(saved: dict | None, segments: list[dict]) -> tuple[int, dict]:
    """Load v1, migrate legacy text-only revisions, and rebind changed source facts."""
    if isinstance(saved, dict) and saved.get('schema') == SCHEMA:
        document = _json_copy(saved)
        revision = int(document.pop('revision', 0))
        if document.get('sourceDigest') != source_digest(segments):
            document = _rebase(document, segments)
        _validate(document)
        return revision, document
    document = new_document(segments)
    revision = int(saved.get('revision', 0)) if isinstance(saved, dict) else 0
    legacy = saved.get('segments') if isinstance(saved, dict) else None
    if isinstance(legacy, list) and len(legacy) == len(document['cues']):
        for cue, old in zip(document['cues'], legacy):
            text = old.get('text') if isinstance(old, dict) else None
            if isinstance(text, str) and len(text) <= 5000:
                cue['text'] = text
                cue['fragments'] = [] if text != cue['sourceText'] else deepcopy(cue['sourceFragments'])
    _validate(document)
    return revision, document


def _valid_markdown(text) -> bool:
    return isinstance(text, str) and bool(text.strip()) and len(text) <= 50000


def _restore_markdown(old: dict, fresh: dict) -> None:
    """After regrouping, restore notes before the next speech boundary on the timeline."""
    old_times = {cue['id']: cue['start'] for cue in old['cues']}
    fresh_times = {cue['id']: cue['start'] for cue in fresh['cues']}
    blocks = fresh['blocks']
    starts = [fresh_times[block['cueIds'][0]] for block in blocks]
    notes: dict[int, list[dict]] = {}
    boundary = len(blocks)
    for block in reversed(old['blocks']):
        if block['kind'] == 'markdown':
            notes.setdefault(boundary, []).append(deepcopy(block))
        else:
            start = old_times[block['cueIds'][0]]
            index = bisect_left(starts, start)
            if index and (index == len(starts) or start - starts[index - 1] <= starts[index] - start):
                index -= 1
            boundary = index
    fresh['blocks'] = [cell for index in range(len(blocks) + 1)
                       for cell in [*reversed(notes.get(index, [])), *blocks[index:index + 1]]]


def _rebase(old: dict, segments: list[dict]) -> dict:
    """Keep personal wording where cue identity remains usable after source changes."""
    fresh = new_document(segments)
    old_cues = old.get('cues') if isinstance(old.get('cues'), list) else []
    for index, cue in enumerate(fresh['cues']):
        match = next((row for row in old_cues if row.get('id') == cue['id']), None)
        if match is None and index < len(old_cues):
            match = old_cues[index]
        if (isinstance(match, dict) and isinstance(match.get('text'), str) and len(match['text']) <= 5000
                and match.get('text') != match.get('sourceText')):
            cue['text'] = match['text']
            cue['fragments'] = [] if cue['text'] != cue['sourceText'] else deepcopy(cue['sourceFragments'])
    if len(old_cues) == len(fresh['cues']):
        old_blocks = old.get('blocks') if isinstance(old.get('blocks'), list) else []
        if old_blocks and all(set(block.get('cueIds') or []) <= {x['id'] for x in fresh['cues']}
                              for block in old_blocks):
            fresh['blocks'] = _json_copy(old_blocks)
            return fresh
    _restore_markdown(old, fresh)
    return fresh


def apply_texts(document: dict, texts: list[str]) -> dict:
    result = _json_copy(document)
    if len(texts) != len(result['cues']) or any(not isinstance(text, str) or len(text) > 5000 for text in texts):
        raise ValueError('字幕数量或文本长度不合法')
    for cue, text in zip(result['cues'], texts):
        cue['text'] = text
        cue['fragments'] = (deepcopy(cue['sourceFragments']) if text == cue['sourceText'] else [])
    _validate(result)
    return result


def _single_change(old: str, new: str) -> tuple[int, int, str]:
    prefix = 0
    limit = min(len(old), len(new))
    while prefix < limit and old[prefix] == new[prefix]:
        prefix += 1
    suffix = 0
    while (suffix < len(old) - prefix and suffix < len(new) - prefix
           and old[len(old) - suffix - 1] == new[len(new) - suffix - 1]):
        suffix += 1
    return prefix, len(old) - suffix, new[prefix:len(new) - suffix]


def _partition(value: str, weights: list[int]) -> list[str]:
    if not weights:
        return []
    total = sum(weights)
    if total <= 0:
        weights = [1] * len(weights)
        total = len(weights)
    result: list[str] = []
    used = 0
    for index, weight in enumerate(weights):
        if index == len(weights) - 1:
            end = len(value)
        else:
            end = used + round(len(value) * weight / total)
        result.append(value[used:end])
        used = end
    return result


def _replace_block_text(document: dict, block_id: str, new_text: str) -> None:
    block = next((item for item in document['blocks'] if item['id'] == block_id), None)
    if block is None:
        raise ValueError('字幕段落不存在')
    cue_map = {cue['id']: cue for cue in document['cues']}
    cues = [cue_map[cue_id] for cue_id in block['cueIds']]
    old_text = ''.join(cue['text'] for cue in cues)
    if new_text == old_text:
        return
    start, end, replacement = _single_change(old_text, new_text)
    starts: list[int] = []
    offset = 0
    for cue in cues:
        starts.append(offset)
        offset += len(cue['text'])
    affected: list[tuple[int, int, int]] = []
    if start == end:
        cue_index = next((i for i, cue in enumerate(cues) if starts[i] <= start < starts[i] + len(cue['text'])),
                         len(cues) - 1 if cues else -1)
        if cue_index >= 0:
            local = start - starts[cue_index]
            affected = [(cue_index, local, local)]
    else:
        for index, cue in enumerate(cues):
            cue_start, cue_end = starts[index], starts[index] + len(cue['text'])
            if start < cue_end and end > cue_start:
                affected.append((index, max(start, cue_start) - cue_start, min(end, cue_end) - cue_start))
    if not affected:
        affected = [(index, 0, len(cue['text'])) for index, cue in enumerate(cues)]
    weights = [max(1, upper - lower) for _, lower, upper in affected]
    pieces = _partition(replacement, weights)
    for (index, lower, upper), piece in zip(affected, pieces):
        cue = cues[index]
        cue['text'] = cue['text'][:lower] + piece + cue['text'][upper:]
        cue['fragments'] = deepcopy(cue['sourceFragments']) if cue['text'] == cue['sourceText'] else []
    if ''.join(cue['text'] for cue in cues) != new_text:
        pieces = _partition(new_text, [max(1, len(cue['text'])) for cue in cues])
        for cue, piece in zip(cues, pieces):
            cue['text'] = piece
            cue['fragments'] = deepcopy(cue['sourceFragments']) if piece == cue['sourceText'] else []


def _new_block_id(document: dict) -> str:
    ids = {block['id'] for block in document['blocks']}
    while True:
        candidate = 'block-' + uuid.uuid4().hex[:10]
        if candidate not in ids:
            return candidate


def _find_block(document: dict, block_id: str) -> dict:
    block = next((item for item in document['blocks'] if item['id'] == block_id), None)
    if block is None:
        raise ValueError('字幕段落不存在')
    return block


def _require_kind(block: dict, markdown: bool) -> None:
    if (block['kind'] == 'markdown') != markdown:
        raise ValueError('此操作不适用于该单元类型')


def apply_command(document: dict, command: dict) -> dict:
    action = command.get('action')
    if action not in _COMMAND_ACTIONS:
        raise ValueError('不支持的字幕编辑操作')
    result = _json_copy(document)
    block_id = str(command.get('block_id') or '')
    text = command.get('text')
    if text is not None and (not isinstance(text, str) or len(text) > 50000):
        raise ValueError('字幕段落文本不合法')

    if action == 'set_block_text':
        if text is None:
            raise ValueError('缺少段落文本')
        _require_kind(_find_block(result, block_id), markdown=False)
        _replace_block_text(result, block_id, text)
    elif action == 'set_cue_text':
        cue_id = str(command.get('cue_id') or '')
        cue = next((item for item in result['cues'] if item['id'] == cue_id), None)
        if cue is None or text is None:
            raise ValueError('字幕句子不存在或缺少文本')
        if len(text) > 5000:
            raise ValueError('字幕句子文本过长')
        cue['text'] = text
        cue['fragments'] = deepcopy(cue['sourceFragments']) if text == cue['sourceText'] else []
    elif action == 'split_block':
        block = _find_block(result, block_id)
        _require_kind(block, markdown=False)
        if text is not None:
            _replace_block_text(result, block_id, text)
        before_cue_id = str(command.get('cue_id') or '')
        try:
            split_at = block['cueIds'].index(before_cue_id)
        except ValueError as exc:
            raise ValueError('拆段位置必须位于当前段落内') from exc
        if split_at <= 0 or split_at >= len(block['cueIds']):
            raise ValueError('拆段两侧都必须保留句子')
        tail = block['cueIds'][split_at:]
        block['cueIds'] = block['cueIds'][:split_at]
        index = result['blocks'].index(block)
        result['blocks'].insert(index + 1, {
            'id': _new_block_id(result), 'kind': block['kind'], 'cueIds': tail,
        })
    elif action == 'join_blocks':
        source = _find_block(result, block_id)
        target = _find_block(result, str(command.get('target_block_id') or ''))
        _require_kind(source, markdown=False)
        _require_kind(target, markdown=False)
        source_index = result['blocks'].index(source)
        target_index = result['blocks'].index(target)
        if target_index + 1 != source_index:
            raise ValueError('只能与相邻的上一段合并')
        if text is not None:
            _replace_block_text(result, source['id'], text)
        target['cueIds'].extend(source['cueIds'])
        result['blocks'].remove(source)
    elif action == 'move_block':
        block = _find_block(result, block_id)
        before_id = command.get('before_block_id')
        result['blocks'].remove(block)
        if before_id:
            target = _find_block(result, str(before_id))
            result['blocks'].insert(result['blocks'].index(target), block)
        else:
            result['blocks'].append(block)
    elif action == 'set_block_kind':
        kind = command.get('kind')
        if kind not in BLOCK_KINDS:
            raise ValueError('字幕段落类型不合法')
        block = _find_block(result, block_id)
        _require_kind(block, markdown=False)
        block['kind'] = kind
    elif action == 'insert_markdown':
        if not _valid_markdown(text):
            raise ValueError('请输入 Markdown 内容')
        before_id = command.get('before_block_id')
        blocks = result['blocks']
        index = blocks.index(_find_block(result, before_id)) if before_id else len(blocks)
        blocks.insert(index, {'id': 'note-' + uuid.uuid4().hex, 'kind': 'markdown', 'cueIds': [], 'text': text})
    elif action in {'set_markdown', 'delete_markdown'}:
        block = _find_block(result, block_id)
        _require_kind(block, markdown=True)
        if action == 'delete_markdown':
            result['blocks'].remove(block)
        elif _valid_markdown(text):
            block['text'] = text
        else:
            raise ValueError('请输入 Markdown 内容')
    elif action == 'reset_blocks':
        cue_ids = [cue['id'] for cue in result['cues']]
        result['blocks'] = [
            {'id': f'block-{index + 1:04d}', 'kind': 'paragraph', 'cueIds': ids}
            for index, ids in enumerate(_default_groups(result['cues']))
        ]
        if len(cue_ids) != sum(len(block['cueIds']) for block in result['blocks']):
            raise ValueError('恢复自动分段失败')
        _restore_markdown(document, result)
    _validate(result)
    return result


def public_payload(document: dict, revision: int) -> dict:
    segments = []
    for cue in document['cues']:
        row = _json_copy(cue.get('facts') or {})
        row.update({
            'start': cue['start'], 'end': cue['end'], 'text': cue['text'],
        })
        if cue['fragments'] and cue['text'] == cue['sourceText']:
            row['fragments'] = deepcopy(cue['fragments'])
        segments.append(row)
    return {
        'revision': int(revision),
        'segments': segments,
        'document': {
            'schema': SCHEMA,
            'sourceDigest': document['sourceDigest'],
            'cues': [{'id': cue['id'], 'start': cue['start'], 'end': cue['end']}
                     for cue in document['cues']],
            'blocks': _json_copy(document['blocks']),
        },
    }
