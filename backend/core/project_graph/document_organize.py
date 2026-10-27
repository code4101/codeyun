"""Organize personal-note entries of a native Plate body into collapse blocks.

Public contract: ``organize_entries(blocks, only=None)`` takes top-level Plate
blocks and returns an ``Organized`` result with new blocks; the input is never
modified. An entry starts at a top-level paragraph (not a Plate list item) or
``codeyun-collapse`` whose text/title starts with ``<数字>、`` or ``+、``, and
continues until the next user entry or heading, including AI replies written
into it. A reply summary (``+、`` with ``aiTaskId``) outside a user entry starts
an AI entry covering only that reply's blocks. Headings (h1–h6) start sections;
user entries (numbered or ``+、``) are numbered consecutively from 1 per
section, while AI ``+、`` replies keep their prefix and take no number. An entry with body blocks becomes one collapse: the summary paragraph
becomes the title (and is kept as the first child when it carries formatting),
the body blocks move unchanged, including images, marks, tables and IDs.
Existing entry collapses keep their ID, collapsed state and children; later
body blocks are appended. Entries containing a pending @ mention are skipped
unchanged (including @ in collapse titles) so queued agent claims stay valid. Organizing is idempotent.

``only`` restricts organizing to entries covering any of the given top-level
indices (for a local GAI write-back); it does not renumber.
"""
from __future__ import annotations

import copy
import re
from typing import Iterable, NamedTuple

from .agent_content import MENTION, eligible_text, plain_text

COLLAPSE = 'codeyun-collapse'
HEADINGS = {f'h{level}' for level in range(1, 7)}
ENTRY = re.compile(r'^\s*(\d+|\+)、')
_SIMPLE_KEYS = {'type', 'id', 'children', 'aiTaskId'}


class Organized(NamedTuple):
    blocks: list
    organized: int  # entries whose blocks changed
    skipped: list[int]  # start indices of entries left alone for pending @


def _summary(block) -> str | None:
    if not isinstance(block, dict) or block.get('listStyleType'):
        return None
    if block.get('type') == COLLAPSE:
        text = block.get('title') or ''
    elif block.get('type') == 'p':
        text = plain_text(block)
    else:
        return None
    return text if ENTRY.match(text) else None


def starts_section(block) -> bool:
    """A heading or user entry start; questions never extend across it."""
    return isinstance(block, dict) and (block.get('type') in HEADINGS or (
        _summary(block) is not None and not block.get('aiTaskId')))


def _entries(blocks) -> list[tuple[int, int]]:
    """(start, end) ranges of entries; other blocks are left outside."""
    ranges, current = [], None
    for index, block in enumerate(blocks):
        if not isinstance(block, dict) or block.get('type') in HEADINGS | {'codeyun-conversation'}:
            current = None
        elif starts_section(block):
            current = [index, index + 1, None]
            ranges.append(current)
        elif current and (current[2] is None or block.get('aiTaskId') == current[2]):
            current[1] = index + 1
        elif _summary(block) is not None:
            current = [index, index + 1, block['aiTaskId']]
            ranges.append(current)
        else:
            current = None
    return [(start, end) for start, end, _ in ranges]


def _renumber(block: dict, number: int) -> dict:
    text = (block.get('title') or '') if block.get('type') == COLLAPSE else plain_text(block)
    match = ENTRY.match(text)
    if match.group(1) == str(number):
        return block
    if block.get('type') == COLLAPSE:
        return {**block, 'title': text[:match.start(1)] + str(number) + text[match.end(1):]}
    result = copy.deepcopy(block)
    offset, remaining, inserted = match.start(1), len(match.group(1)), False

    def walk(node):
        nonlocal offset, remaining, inserted
        if isinstance(node.get('text'), str):
            value = node['text']
            if remaining and offset < len(value):
                take = min(remaining, len(value) - offset)
                node['text'] = value[:offset] + ('' if inserted else str(number)) + value[offset + take:]
                inserted, remaining, offset = True, remaining - take, 0
            elif remaining:
                offset -= len(value)
            return
        for child in node.get('children', []):
            walk(child)
    walk(result)
    return result


def _simple(block: dict) -> bool:
    return (block.get('type') == 'p' and set(block) <= _SIMPLE_KEYS
            and all(isinstance(leaf, dict) and set(leaf) == {'text'} for leaf in block.get('children', [])))


def _organize(entry: list, number: int | None) -> list:
    first = _renumber(entry[0], number) if number else entry[0]
    body = copy.deepcopy(entry[1:])
    if first.get('type') == COLLAPSE:
        return [{**copy.deepcopy(first), 'children': copy.deepcopy(first['children']) + body} if body else first]
    if not body:
        return [first]
    collapse = {'type': COLLAPSE, 'title': plain_text(first).strip(), 'collapsed': True}
    if _simple(first):
        collapse.update({key: first[key] for key in ('id', 'aiTaskId') if first.get(key)})
        collapse['children'] = body
    else:
        collapse['children'] = [copy.deepcopy(first), *body]
    return [collapse]


def organize_entries(blocks: list, only: Iterable[int] | None = None) -> Organized:
    targets = None if only is None else set(only)
    ranges = {start: end for start, end in _entries(blocks)}
    result, organized, skipped, counter, index = [], 0, [], 0, 0
    while index < len(blocks):
        block = blocks[index]
        if index not in ranges:
            if isinstance(block, dict) and block.get('type') in HEADINGS:
                counter = 0
            elif isinstance(block, dict) and block.get('type') == 'codeyun-conversation':
                counter += 1
            result.append(copy.deepcopy(block))
            index += 1
            continue
        end = ranges[index]
        entry = blocks[index:end]
        number = None
        if not entry[0].get('aiTaskId'):
            counter += 1
            number = counter
        if targets is not None and not targets.intersection(range(index, end)):
            result.extend(copy.deepcopy(entry))
        elif any(isinstance(b, dict) and not b.get('aiTaskId') and MENTION.search(eligible_text(b) + chr(10) + str(b.get('title') or '')) for b in entry):
            skipped.append(index)
            result.extend(copy.deepcopy(entry))
        else:
            replaced = _organize(entry, None if targets is not None else number)
            organized += replaced != entry
            result.extend(copy.deepcopy(replaced))
        index = end
    return Organized(result, organized, skipped)
