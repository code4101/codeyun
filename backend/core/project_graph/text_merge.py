"""Three-way merge of Plate trees and authored text, without flattening formatting.

Sequence alignment uses unchanged paragraphs/leaves as anchors. Independent text
spans combine; an overlapping edit is reported at its leaf path. New paragraphs
inserted at the same boundary are both retained in a deterministic order.
"""
from __future__ import annotations

import json
from difflib import SequenceMatcher


def merge_sequence(base, mine, theirs, path, conflicts, merge_child):
    """Merge strings or ordered rich-text lists using base-relative edit spans.

    ``merge_child`` is the provider's recursive field merge, so formatting,
    table cells and nested block children use the same conflict semantics.
    """
    text = isinstance(base, str)
    def tokens(values):
        return values if text else [json.dumps(value, ensure_ascii=False, sort_keys=True) for value in values]
    def edits(values):
        matcher = SequenceMatcher(None, tokens(base), tokens(values), autojunk=False)
        return [(i, j, values[a:b]) for op, i, j, a, b in matcher.get_opcodes() if op != 'equal']
    left, right = edits(mine), edits(theirs)
    combined = list(left)
    for start, end, replacement in right:
        overlaps = [(i, edit) for i, edit in enumerate(combined)
                    if (start < edit[1] and edit[0] < end)
                    or (start == end == edit[0] == edit[1])
                    or (start == end and edit[0] < start < edit[1])
                    or (edit[0] == edit[1] and start < edit[0] < end)]
        if not overlaps:
            combined.append((start, end, replacement))
            continue
        if len(overlaps) == 1:
            index, (a, b, local) = overlaps[0]
            if (start, end, replacement) == (a, b, local):
                continue
            if not text and start == end == a == b:
                combined[index] = (start, end, [*local, *replacement])
                continue
            if not text and start == a and end == b and len(local) == len(replacement) == end - start:
                combined[index] = (start, end, [merge_child(base[start + n], l, r,
                    f'{path}/{start + n}', conflicts) for n, (l, r) in enumerate(zip(local, replacement))])
                continue
        conflicts.append(path)
        return theirs
    output, cursor = [], 0
    # An insertion at the start of a replacement comes first; at its end, last.
    for start, end, replacement in sorted(combined, key=lambda edit: (edit[0], edit[1])):
        output.extend(base[cursor:start])
        output.extend(replacement)
        cursor = end
    output.extend(base[cursor:])
    return ''.join(output) if text else output
