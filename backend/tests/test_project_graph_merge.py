import base64
import io
import zipfile

import msgpack
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

import backend.core.project_graph.files as files_api
from backend.api.routes.project_graph.project_graph import router
from backend.core.access.auth import get_current_active_user
from backend.core.collaboration.objects import ObjectCommit, ObjectHead, ObjectValue
from backend.core.project_graph.codec import import_prg
from backend.core.project_graph.merge import MergeConflict, merge_prg
from backend.db import get_session
from backend.models import AppSetting, GraphResource, ResourceAccessGrant, ResourceIdentity, User


def node(uuid, text, t=1000, **extra):
    return {'_': 'TextNode', 'uuid': uuid, 'text': text, 'createdAt': 1000, 'updatedAt': t, **extra}


def edge(uuid, source, target, t=1000):
    return {'_': 'LineEdge', 'uuid': uuid, 'source': source, 'target': target, 'createdAt': 1000, 'updatedAt': t}


def archive(stage, metadata=None, extra=None):
    """Native-like PRG; edges hold full source/target objects encoded as '$' paths."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('stage.msgpack', msgpack.packb(stage, use_bin_type=True))
        z.writestr('metadata.msgpack', msgpack.packb(metadata or {'version': '2.0.0'}, use_bin_type=True))
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return out.getvalue()


def stage_of(*items):
    """Lay out nodes first, then edges whose endpoints become path references."""
    positions = {item['uuid']: index for index, item in enumerate(items)}
    resolved = []
    for item in items:
        if 'source' in item:
            item = {**item, 'source': {'$': f"/{positions[item['source']]}"},
                    'target': {'$': f"/{positions[item['target']]}"}}
        resolved.append(item)
    return resolved


def members(content):
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        return {name: z.read(name) for name in z.namelist()}


BASE = archive(stage_of(node('a', 'A'), node('b', 'B'), edge('e', 'a', 'b')),
               extra={'thumbnail.png': b'thumb', 'future/notes.bin': b'v1'})


def test_independent_nodes_and_properties_merge_with_latest_times():
    mine = archive(stage_of(node('a', 'A mine', 3000), node('b', 'B'), edge('e', 'a', 'b')),
                   extra={'thumbnail.png': b'thumb', 'future/notes.bin': b'v1'})
    theirs = archive(stage_of(node('a', 'A', 2000, color=[1, 2, 3, 1]), node('b', 'B theirs', 2000), edge('e', 'a', 'b')),
                     extra={'thumbnail.png': b'thumb', 'future/notes.bin': b'v1'})
    objects = import_prg(merge_prg(BASE, mine, theirs))
    assert objects['a']['text'] == 'A mine' and objects['a']['color'] == [1, 2, 3, 1]
    assert objects['a']['updatedAt'] == 3000 and objects['a']['createdAt'] == 1000
    assert objects['b']['text'] == 'B theirs'
    assert objects['e']['source'] == {'$graphRef': 'a'}


def test_order_independent_additions_keep_both_near_their_predecessors():
    mine = archive(stage_of(node('a', 'A'), node('m', 'M'), node('b', 'B'), edge('e', 'a', 'b')))
    theirs = archive(stage_of(node('a', 'A'), node('b', 'B'), edge('e', 'a', 'b'), node('t', 'T'), edge('f', 't', 'a')))
    objects = import_prg(merge_prg(BASE, mine, theirs))
    assert objects['@order']['value'] == ['a', 'm', 'b', 'e', 't', 'f']
    assert objects['f']['target'] == {'$graphRef': 'a'}


def test_one_sided_reorder_survives_other_side_addition():
    mine = archive(stage_of(node('b', 'B'), node('a', 'A'), edge('e', 'a', 'b')))
    theirs = archive(stage_of(node('a', 'A'), node('b', 'B'), edge('e', 'a', 'b'), node('t', 'T')))
    assert import_prg(merge_prg(BASE, mine, theirs))['@order']['value'] == ['b', 'a', 'e', 't']
    other = archive(stage_of(node('a', 'A'), edge('e', 'a', 'b'), node('b', 'B')))
    with pytest.raises(MergeConflict, match='顺序'):
        merge_prg(BASE, mine, other)


def test_same_scalar_and_list_concurrent_updates_conflict():
    mine = archive(stage_of(node('a', 'mine', 3000), node('b', 'B'), edge('e', 'a', 'b')))
    theirs = archive(stage_of(node('a', 'theirs', 2000), node('b', 'B'), edge('e', 'a', 'b')))
    with pytest.raises(MergeConflict, match='/a/text'):
        merge_prg(BASE, mine, theirs)
    mine = archive(stage_of(node('a', 'A', color=[1]), node('b', 'B'), edge('e', 'a', 'b')))
    theirs = archive(stage_of(node('a', 'A', color=[2]), node('b', 'B'), edge('e', 'a', 'b')))
    with pytest.raises(MergeConflict, match='/a/color'):
        merge_prg(BASE, mine, theirs)


def test_deletion_conflicts_with_edit_but_merges_with_untouched_state():
    deleted = archive(stage_of(node('b', 'B')))  # mine deletes a and its edge e
    edited = archive(stage_of(node('a', 'A edited', 2000), node('b', 'B'), edge('e', 'a', 'b')))
    with pytest.raises(MergeConflict, match='删除与修改冲突'):
        merge_prg(BASE, deleted, edited)
    untouched = archive(stage_of(node('a', 'A'), node('b', 'B theirs', 2000), edge('e', 'a', 'b')))
    objects = import_prg(merge_prg(BASE, deleted, untouched))
    assert set(objects) == {'b', '@order', '@metadata'} and objects['b']['text'] == 'B theirs'
    # An edge added against a node the other side deleted cannot form a valid graph.
    dangling = archive(stage_of(node('a', 'A'), node('b', 'B'), edge('e', 'a', 'b'), edge('g', 'b', 'a')))
    with pytest.raises(MergeConflict, match='合并结果无效'):
        merge_prg(BASE, deleted, dangling)


def test_metadata_and_unknown_members_merge_at_member_level():
    mine = archive(stage_of(node('a', 'A mine', 2000), node('b', 'B'), edge('e', 'a', 'b')),
                   metadata={'version': '2.0.0', 'mine': True},
                   extra={'thumbnail.png': b'thumb', 'future/notes.bin': b'v1', 'future/mine.bin': b'm'})
    theirs = archive(stage_of(node('a', 'A'), node('b', 'B'), edge('e', 'a', 'b')),
                     metadata={'version': '2.0.0', 'theirs': True},
                     extra={'future/notes.bin': b'v2', 'attachments/pic.png': b'png'})
    result = merge_prg(BASE, mine, theirs)
    stored = members(result)
    assert 'thumbnail.png' not in stored  # deleted by theirs, untouched by mine
    assert stored['future/notes.bin'] == b'v2' and stored['future/mine.bin'] == b'm'
    assert stored['attachments/pic.png'] == b'png'
    assert msgpack.unpackb(stored['metadata.msgpack']) == {'version': '2.0.0', 'mine': True, 'theirs': True}
    unrelated = stage_of(node('a', 'A'), node('b', 'B'), edge('e', 'a', 'b'))
    with pytest.raises(MergeConflict, match='future/notes.bin'):
        merge_prg(BASE, archive(unrelated, extra={'thumbnail.png': b'thumb', 'future/notes.bin': b'v3'}),
                  archive(unrelated, extra={'thumbnail.png': b'thumb', 'future/notes.bin': b'v4'}))
    with pytest.raises(MergeConflict, match='thumbnail.png 删除与修改冲突'):
        merge_prg(BASE, archive(unrelated, extra={'future/notes.bin': b'v1'}),
                  archive(unrelated, extra={'thumbnail.png': b'new', 'future/notes.bin': b'v1'}))


def test_submitted_edits_already_present_need_no_write():
    theirs = archive(stage_of(node('a', 'A'), node('b', 'B', 2000), edge('e', 'a', 'b')),
                     extra={'thumbnail.png': b'thumb', 'future/notes.bin': b'v1'})
    assert merge_prg(BASE, BASE, theirs) is None
    assert merge_prg(BASE, theirs, theirs) is None


# --- API integration -------------------------------------------------------

def b64(content):
    return base64.b64encode(content).decode()


@pytest.fixture
def library(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "pg.db"}', connect_args={'check_same_thread': False})
    for model in [User, ResourceIdentity, ResourceAccessGrant, AppSetting, GraphResource, ObjectHead, ObjectValue, ObjectCommit]:
        model.__table__.create(engine)
    app = FastAPI()
    app.include_router(router, prefix='/files')
    def sessions():
        with Session(engine) as s:
            yield s
    app.dependency_overrides[get_session] = sessions
    app.dependency_overrides[get_current_active_user] = lambda: User(id=1, username='test', hashed_password='')
    with TestClient(app) as client:
        rid = client.post('/files', json={'title': 'merge', 'content': b64(BASE)}).json()['id']
        yield client, engine, rid
    engine.dispose()


def stored(engine, rid):
    with Session(engine) as s:
        row = s.get(GraphResource, rid)
        return row.revision, row.content


def test_api_merges_stale_save_and_returns_canonical_content(library):
    c, engine, rid = library
    theirs = archive(stage_of(node('a', 'A'), node('b', 'B theirs', 2000), edge('e', 'a', 'b')),
                     extra={'thumbnail.png': b'thumb', 'future/notes.bin': b'v1'})
    assert c.put(f'/files/{rid}/content', json={'content': b64(theirs), 'expectedRevision': 1}).json() \
        .keys().isdisjoint({'content', 'merged'})
    mine = archive(stage_of(node('a', 'A mine', 3000), node('b', 'B'), edge('e', 'a', 'b')),
                   extra={'thumbnail.png': b'thumb', 'future/notes.bin': b'v1'})
    # Legacy requests without baseContent keep strict CAS.
    assert c.put(f'/files/{rid}/content', json={'content': b64(mine), 'expectedRevision': 1}).status_code == 409
    reply = c.put(f'/files/{rid}/content', json={'content': b64(mine), 'expectedRevision': 1, 'baseContent': b64(BASE)})
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body['merged'] is True and body['revision'] == 3
    revision, content = stored(engine, rid)
    assert revision == 3 and base64.b64decode(body['content']) == content
    objects = import_prg(content)
    assert objects['a']['text'] == 'A mine' and objects['b']['text'] == 'B theirs'
    assert members(content)['thumbnail.png'] == b'thumb'
    # The returned bytes are a valid base for the next save from the same client.
    again = c.put(f'/files/{rid}/content', json={'content': body['content'], 'expectedRevision': 3})
    assert again.status_code == 200 and 'content' not in again.json()


def test_api_conflict_and_invalid_base_write_nothing(library):
    c, engine, rid = library
    theirs = archive(stage_of(node('a', 'theirs', 2000), node('b', 'B'), edge('e', 'a', 'b')))
    c.put(f'/files/{rid}/content', json={'content': b64(theirs), 'expectedRevision': 1})
    before = stored(engine, rid)
    mine = archive(stage_of(node('a', 'mine', 3000), node('b', 'B'), edge('e', 'a', 'b')))
    reply = c.put(f'/files/{rid}/content', json={'content': b64(mine), 'expectedRevision': 1, 'baseContent': b64(BASE)})
    assert reply.status_code == 409 and '自动合并冲突' in reply.json()['detail'] and '/a/text' in reply.json()['detail']
    # A base claiming a revision not older than the stored one cannot be merged.
    assert c.put(f'/files/{rid}/content', json={'content': b64(mine), 'expectedRevision': 7,
        'baseContent': b64(BASE)}).status_code == 409
    assert c.put(f'/files/{rid}/content', json={'content': b64(mine), 'expectedRevision': 1,
        'baseContent': b64(b'not a zip')}).status_code == 422
    assert stored(engine, rid) == before


def test_api_object_stored_graph_writes_objects_and_merges_by_field(library):
    """An object-stored graph: an ordinary PUT commits to the object store (not the
    PRG column); with a base it merges field by field, only one field changed
    differently on both sides is a 409 that names the field."""
    from backend.core.project_graph.collaboration import read_objects
    c, engine, rid = library
    with Session(engine) as s:
        s.add(ObjectHead(resource_id=rid)); s.commit()
    before = stored(engine, rid)
    reply = c.put(f'/files/{rid}/content', json={'content': b64(BASE), 'expectedRevision': 1})
    assert reply.status_code == 200, reply.text
    assert stored(engine, rid)[1] == before[1], 'the PRG column is untouched'
    theirs = archive(stage_of(node('a', 'A'), node('b', 'B theirs'), edge('e', 'a', 'b')))
    revision = reply.json()['revision']
    reply = c.put(f'/files/{rid}/content', json={'content': b64(theirs), 'expectedRevision': revision})
    assert reply.status_code == 200, reply.text
    mine = archive(stage_of(node('a', 'A mine'), node('b', 'B'), edge('e', 'a', 'b')))
    reply = c.put(f'/files/{rid}/content', json={'content': b64(mine), 'expectedRevision': 0, 'baseContent': b64(BASE)})
    assert reply.status_code == 200, reply.text
    with Session(engine) as s:
        objects = read_objects(s, rid)
    assert objects['a']['text'] == 'A mine' and objects['b']['text'] == 'B theirs'
    clash = archive(stage_of(node('a', 'A'), node('b', 'B clash'), edge('e', 'a', 'b')))
    reply = c.put(f'/files/{rid}/content', json={'content': b64(clash), 'expectedRevision': 0, 'baseContent': b64(BASE)})
    assert reply.status_code == 409 and '字段 text' in reply.json()['detail']
    with Session(engine) as s:
        assert read_objects(s, rid)['b']['text'] == 'B theirs'



def test_api_cas_retries_against_concurrent_writer_then_gives_up(library, monkeypatch):
    c, engine, rid = library
    theirs = archive(stage_of(node('a', 'A'), node('b', 'B theirs', 2000), edge('e', 'a', 'b')))
    c.put(f'/files/{rid}/content', json={'content': b64(theirs), 'expectedRevision': 1})
    real, calls = files_api.merge_prg, []
    interloper = archive(stage_of(node('a', 'A'), node('b', 'B theirs', 2000), edge('e', 'a', 'b'), node('x', 'X')))

    def racing(base, mine, latest, races):
        calls.append(latest)
        if len(calls) <= races:  # Another writer commits between our read and our CAS update.
            with Session(engine) as s:
                row = s.get(GraphResource, rid)
                row.content, row.revision = interloper, row.revision + 1
                s.add(row); s.commit()
        return real(base, mine, latest)

    mine = archive(stage_of(node('a', 'A mine', 3000), node('b', 'B'), edge('e', 'a', 'b')))
    body = {'content': b64(mine), 'expectedRevision': 1, 'baseContent': b64(BASE)}
    monkeypatch.setattr(files_api, 'merge_prg', lambda *a: racing(*a, races=1))
    reply = c.put(f'/files/{rid}/content', json=body)
    assert reply.status_code == 200 and len(calls) == 2
    objects = import_prg(stored(engine, rid)[1])
    assert objects['a']['text'] == 'A mine' and 'x' in objects  # retry merged the interloper's node
    calls.clear()
    monkeypatch.setattr(files_api, 'merge_prg', lambda *a: racing(*a, races=99))
    second = archive(stage_of(node('a', 'A'), node('b', 'B'), edge('e', 'a', 'b'), node('y', 'Y')))
    reply = c.put(f'/files/{rid}/content', json=body | {'content': b64(second)})
    assert reply.status_code == 409 and len(calls) == files_api.MERGE_ATTEMPTS
    assert stored(engine, rid)[1] == interloper  # never overwrote the concurrent writer
