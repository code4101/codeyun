"""Three-way merge of ordinary (non-collaborative) PRG archives for stale autosaves.

Objects merge by stable UUID through the public codec; dicts merge field by field
recursively. Plate paragraphs and text merge by base-relative edit spans.
Scalars and other lists changed incompatibly on both sides, and deletion
against edit, are conflicts and nothing is written. Order lists merge by identity,
node times reconcile (createdAt earliest, updatedAt latest). ZIP members unknown
to the codec merge as whole members, so unrelated server state is never dropped.
"""
from __future__ import annotations

import io
import zipfile

from fastapi import HTTPException

from backend.core.project_graph.codec import MEMBERS, export_prg, import_prg
from backend.core.project_graph.gallery import member_key
from backend.core.project_graph.text_merge import merge_sequence
from backend.core.project_graph.document_refs import details_kind, reinlined_nodes


def is_reference_value(details) -> bool:
    """Whether a details value is (or tries to be) a document reference."""
    if details is MISSING:
        return False
    try:
        return details_kind(details) in {'linked', 'unresolved'}
    except ValueError:
        return True

MISSING = object()
TIMES = {'createdAt': min, 'updatedAt': max}
MAX_REPORTED = 5


class MergeConflict(Exception):
    def __init__(self, paths: list[str]):
        self.paths = paths
        shown = '；'.join(paths[:MAX_REPORTED]) + (f' 等 {len(paths)} 处' if len(paths) > MAX_REPORTED else '')
        super().__init__(f'自动合并冲突：双方修改了同一处，当前草稿已保留，请处理具体冲突：{shown}')


def managed(name: str) -> bool:
    """Members materialized from objects by export_prg; everything else is opaque."""
    try:
        gallery = member_key(name)
    except ValueError:
        gallery = None
    return (name in set(MEMBERS.values()) | {'stage.msgpack', 'README.md'}
            or name.startswith('attachments/') or bool(gallery))


def unknown_members(content: bytes) -> dict[str, tuple[zipfile.ZipInfo, bytes]]:
    if not content:
        return {}
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {info.filename: (info, archive.read(info.filename))
                for info in archive.infolist() if not managed(info.filename)}


def objects_of(content: bytes) -> dict[str, dict]:
    return import_prg(content) if content else {'@order': {'value': []}}


def merge_order(base, mine, theirs, path, conflicts):
    """Merge identity lists: deletions from either side, additions after their predecessor."""
    if any(not isinstance(v, list) or len(v) != len(set(map(repr, v))) for v in (base, mine, theirs)):
        conflicts.append(path)
        return theirs
    old = set(base)
    removed = (old - set(mine)) | (old - set(theirs))
    kept = lambda order: [item for item in order if item in old and item not in removed]
    mine_kept, theirs_kept, base_kept = kept(mine), kept(theirs), kept(base)
    if mine_kept == base_kept or mine_kept == theirs_kept:
        result = theirs_kept
    elif theirs_kept == base_kept:
        result = mine_kept
    else:
        conflicts.append(path + ' 顺序')
        return theirs
    present = set(result)
    for side in (theirs, mine):
        for index, item in enumerate(side):
            if item in old or item in present:
                continue
            anchor = next((p for p in reversed(side[:index]) if p in present), None)
            result.insert(result.index(anchor) + 1 if anchor is not None else 0, item)
            present.add(item)
    return result


def merge_value(base, mine, theirs, path, conflicts, key=''):
    if mine == theirs:
        return mine
    if mine == base:
        return theirs
    if theirs == base:
        return mine
    if key in TIMES and type(mine) is int and type(theirs) is int:
        return TIMES[key](mine, theirs)
    if key == 'details' and any(is_reference_value(v) for v in (base, mine, theirs)):
        # A reference is an identity, not text: never splice body blocks into it.
        conflicts.append(path + ' 正文已转为独立文档引用，旧正文编辑未合并')
        return theirs
    if key == '@order' and all(isinstance(v, dict) and set(v) == {'value'} for v in (mine, theirs)) \
            and (base is MISSING or isinstance(base, dict) and set(base) == {'value'}):
        old = [] if base is MISSING else base['value']
        return {'value': merge_order(old, mine['value'], theirs['value'], path, conflicts)}
    if isinstance(mine, dict) and isinstance(theirs, dict) and (base is MISSING or isinstance(base, dict)):
        old = {} if base is MISSING else base
        result = {}
        for name in dict.fromkeys([*theirs, *mine]):
            value = merge_value(old.get(name, MISSING), mine.get(name, MISSING), theirs.get(name, MISSING),
                                f'{path}/{name}', conflicts, name)
            if value is not MISSING:
                result[name] = value
        return result
    if (all(isinstance(v, list) for v in (base, mine, theirs)) and '/details' in path) \
            or (all(isinstance(v, str) for v in (base, mine, theirs))
                and (path.endswith('/text') or path.startswith('/@readme/'))):
        return merge_sequence(base, mine, theirs, path, conflicts,
                              lambda b, m, t, p, c: merge_value(b, m, t, p, c, p.rsplit('/', 1)[-1]))
    if MISSING in (mine, theirs):
        conflicts.append(path + ' 删除与修改冲突')
    else:
        conflicts.append(path)
    return theirs


def merge_members(base, mine, theirs, conflicts):
    result = {}
    for name in dict.fromkeys([*theirs, *mine]):
        pick = lambda side: side.get(name, (None, MISSING))
        b, m, t = pick(base)[1], pick(mine)[1], pick(theirs)[1]
        if m == t or m == b:
            chosen = theirs.get(name)
        elif t == b:
            chosen = mine.get(name)
        else:
            conflicts.append(f'ZIP 成员 {name}' + (' 删除与修改冲突' if MISSING in (m, t) else ''))
            continue
        if chosen is not None:
            result[name] = chosen
    return result


def merge_prg(base: bytes, mine: bytes, theirs: bytes) -> bytes | None:
    """Return merged PRG bytes, or None if the result equals theirs (nothing to write).

    Raises MergeConflict when concurrent edits are incompatible. Malformed input
    raises the codec's HTTPException unchanged.
    """
    conflicts: list[str] = []
    base_objects, mine_objects, theirs_objects = objects_of(base), objects_of(mine), objects_of(theirs)
    objects = merge_value(base_objects, mine_objects, theirs_objects, '', conflicts)
    theirs_members = unknown_members(theirs)
    members = merge_members(unknown_members(base), unknown_members(mine), theirs_members, conflicts)
    if not conflicts and isinstance(objects, dict):
        conflicts += [f'/{path}/details 正文已转为独立文档引用，不能写回内联正文'
                      for path in reinlined_nodes(theirs_objects, objects)]
    if conflicts:
        def describe(path):
            identity = path.split('/')[1] if path.startswith('/') else ''
            node = mine_objects.get(identity) or theirs_objects.get(identity) or base_objects.get(identity)
            title = node.get('text') if node and not identity.startswith('@') else None
            return f'节点「{str(title)[:60]}」{path}' if title else path
        raise MergeConflict([describe(path) for path in conflicts])
    if objects == theirs_objects and members.keys() == theirs_members.keys() \
            and all(members[name][1] == theirs_members[name][1] for name in members):
        return None
    template = io.BytesIO()
    with zipfile.ZipFile(template, 'w', zipfile.ZIP_DEFLATED) as archive:
        for info, data in members.values():
            archive.writestr(info, data)
    try:
        return export_prg(template.getvalue(), objects)
    except HTTPException as exc:
        # Individually valid edits can combine into an invalid graph (e.g. a new edge
        # to a node the other side deleted); that is a conflict, not bad input.
        raise MergeConflict([f'合并结果无效：{exc.detail}']) from exc
