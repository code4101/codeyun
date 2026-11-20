"""Document-reference boundaries: reserved marker invariants, stale re-inlining,
portable/plain import identity safety, and pre-promotion body exposure."""
import base64
import io
import json
import time
import zipfile

import msgpack
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from backend.api.routes.notes.note_docs import router as note_docs_router
from backend.api.routes.project_graph.project_graph import router as files_router
from backend.core.access.auth import get_current_active_user, get_optional_current_user_from_token
from backend.core.collaboration import objects as collaboration
from backend.core.project_graph import document_refs as refs
from backend.core.project_graph.codec import export_prg, import_prg
from backend.core.project_graph.collaboration import GraphProvider
from backend.core.project_graph.merge import MergeConflict, merge_prg
from backend.db import get_session
from backend.models import GraphResource, NoteNode, User

A = '11111111-1111-4111-8111-111111111111'
B = '22222222-2222-4222-8222-222222222222'
SECRET = 'TOP-SECRET-INLINE-BODY'


def para(text):
    return [{'type': 'p', 'children': [{'text': text}]}]


def node(uuid, details, text='节点'):
    return {'_': 'TextNode', 'uuid': uuid, 'text': text, 'details': details, 'createdAt': 1000, 'updatedAt': 1000}


def archive(nodes, extra=None):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as z:
        z.writestr('stage.msgpack', msgpack.packb(nodes, use_bin_type=True))
        for name, value in (extra or {}).items():
            z.writestr(name, value)
    return output.getvalue()


def objects_archive(details_by_node):
    template = archive([])
    objects = {uuid: node(uuid, details) for uuid, details in details_by_node.items()}
    return export_prg(template, {**objects, '@order': {'value': list(details_by_node)}})


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def stage_text(content: bytes) -> str:
    """Decompressed, decoded stage of a PRG, for body-leak assertions."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        return json.dumps(msgpack.unpackb(z.read('stage.msgpack'), raw=False), ensure_ascii=False)


@pytest.fixture
def api(tmp_path):
    collaboration.rooms.clear()
    engine = create_engine(f'sqlite:///{tmp_path / "boundaries.db"}', connect_args={'check_same_thread': False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([User(id=i, username=f'user{i}', hashed_password='', is_active=True) for i in (1, 2, 3)])
        db.commit()
    app = FastAPI()
    app.include_router(files_router, prefix='/files')
    app.include_router(note_docs_router, prefix='/note-docs')
    who = {'id': 1}

    def sessions():
        with Session(engine) as db:
            yield db

    def current():
        with Session(engine) as db:
            return db.get(User, who['id'])
    app.dependency_overrides[get_session] = sessions
    app.dependency_overrides[get_current_active_user] = current
    app.dependency_overrides[get_optional_current_user_from_token] = current
    with TestClient(app) as client:
        yield client, who, engine
    engine.dispose()


def create_graph(client, content, title='图'):
    response = client.post('/files', json={'title': title, 'content': b64(content)})
    assert response.status_code == 200, response.text
    return response.json()['id']


def read_graph(client, gid):
    response = client.get(f'/files/{gid}')
    assert response.status_code == 200, response.text
    data = response.json()
    return data, base64.b64decode(data['content'])


def promote(client, gid, node_id=A):
    response = client.post(f'/files/{gid}/nodes/{node_id}/document', json={'action': 'promote'})
    assert response.status_code == 200, response.text
    return response.json()['documentId']


# --- A. reserved marker contract -------------------------------------------------

def test_reference_forms_and_reserved_marker_validation():
    linked, unresolved = refs.ref_details('7'), refs.unresolved_details('7')
    assert unresolved == [{'type': refs.REF_TYPE, 'resource': 'note', 'unresolved': True,
                           'originId': '7', 'children': [{'text': ''}]}]
    assert [refs.details_kind(v) for v in ([], None, para('x'), linked, unresolved, refs.unresolved_details())] \
        == ['none', 'none', 'inline', 'linked', 'unresolved', 'unresolved']
    n = node(A, unresolved)
    assert (refs.document_ref(n), refs.inline_details(n), refs.node_state(n), refs.unresolved_origin(n)) \
        == (None, None, 'unresolved', '7')
    bad = [linked + para('mixed'), para('x') + linked,
           [{'type': 'p', 'children': [linked[0]]}],
           [{**linked[0], 'id': '07'}], [{**linked[0], 'id': 7}], [{**linked[0], 'extra': 1}],
           [{**unresolved[0], 'id': '7'}], [{**linked[0], 'resource': 'sheet'}]]
    for details in bad:
        with pytest.raises(ValueError):
            refs.details_kind(details)
        assert refs.node_state(node(A, details)) == 'invalid' and refs.document_ref(node(A, details)) is None
        with pytest.raises(HTTPException) as exc:
            objects_archive({A: details})
        assert exc.value.status_code == 422
    # Valid forms round-trip through the codec unchanged.
    objects = import_prg(objects_archive({A: linked, B: unresolved}))
    assert objects[A]['details'] == linked and objects[B]['details'] == unresolved


def test_stale_inline_edit_and_undo_past_promotion_conflict_in_merge():
    base, theirs = objects_archive({A: para('original')}), objects_archive({A: refs.ref_details('12345')})
    with pytest.raises(MergeConflict):  # The measured bug: used to merge into [ref, paragraph].
        merge_prg(base, objects_archive({A: para('original') + para('old tab')}), theirs)
    with pytest.raises(MergeConflict):  # Undo of the promotion restoring the inline body.
        merge_prg(theirs, objects_archive({A: para('original')}), theirs)
    # A stale tab that did not touch the body keeps the reference; detach (→ none) stays allowed.
    untouched = merge_prg(base, objects_archive({A: para('original'), B: []}), theirs)
    assert import_prg(untouched)[A]['details'] == refs.ref_details('12345')
    detached = merge_prg(theirs, objects_archive({A: []}), theirs)
    assert import_prg(detached)[A]['details'] == []


def test_collaboration_commit_cannot_reinline_or_mix_reference():
    linked = node(A, refs.ref_details('5'))
    provider = GraphProvider()
    for after, status in ((node(A, para(SECRET)), 409), (node(A, refs.ref_details('5') + para('x')), 422)):
        objects = {A: after, '@order': {'value': [A]}}
        with pytest.raises(HTTPException) as exc:
            provider.validate(objects, [{'id': A, 'before': linked, 'after': after}])
        assert exc.value.status_code == status
    provider.validate({A: node(A, []), '@order': {'value': [A]}}, [{'id': A, 'before': linked, 'after': node(A, [])}])


def test_ordinary_save_rejects_reinline_and_keeps_server_reference(api):
    client, _, _ = api
    gid = create_graph(client, objects_archive({A: para(SECRET)}))
    before, old_bytes = read_graph(client, gid)
    document_id = promote(client, gid)
    after, _ = read_graph(client, gid)
    stale = objects_archive({A: para(SECRET) + para('old tab edit')})
    response = client.put(f'/files/{gid}/content', json={'content': b64(stale), 'expectedRevision': before['revision'],
                                                          'baseContent': b64(old_bytes)})
    assert response.status_code == 409, response.text
    undo = objects_archive({A: para(SECRET)})
    response = client.put(f'/files/{gid}/content', json={'content': b64(undo), 'expectedRevision': after['revision']})
    assert response.status_code == 409 and response.json()['detail']['nodes'] == [A]
    mixed = archive([node(A, refs.ref_details(document_id) + para('x'))])  # Raw bytes, bypassing export_prg.
    response = client.put(f'/files/{gid}/content', json={'content': b64(mixed), 'expectedRevision': after['revision']})
    assert response.status_code == 422
    current, content = read_graph(client, gid)
    assert current['revision'] == after['revision']
    assert refs.document_ref(import_prg(content)[A]) == document_id
    # Ordinary legacy inline graphs and edits of other nodes keep working.
    response = client.put(f'/files/{gid}/content', json={'content': b64(objects_archive(
        {A: refs.ref_details(document_id), B: para('new inline')})), 'expectedRevision': current['revision']})
    assert response.status_code == 200, response.text


def test_deleted_document_leaves_a_valid_dangling_reference(api):
    client, _, engine = api
    gid = create_graph(client, objects_archive({A: para('body')}))
    document_id = promote(client, gid)
    with Session(engine) as db:
        note = db.exec(select(NoteNode).where(NoteNode.numeric_id == int(document_id))).one()
        note.deleted_at = time.time()
        db.add(note)
        db.commit()
    info = client.get(f'/files/{gid}/nodes/{A}/document').json()
    assert info['state'] == 'linked' and info['document']['available'] is False
    current, _ = read_graph(client, gid)
    response = client.put(f'/files/{gid}/content', json={'content': b64(objects_archive(
        {A: refs.ref_details(document_id), B: para('x')})), 'expectedRevision': current['revision']})
    assert response.status_code == 200, response.text


# --- B. import identity safety ---------------------------------------------------

def portable(details_by_node, documents, unavailable=()):
    content = objects_archive(details_by_node)
    return refs.replace_members(content, {refs.PORTABLE_MEMBER: refs.portable_manifest(documents, list(unavailable))})


def plate(text):
    return json.dumps({'schema': 'codeyun.plate', 'version': 1, 'value': para(text)}, ensure_ascii=False)


def test_portable_import_never_binds_unmapped_foreign_ids(api):
    client, _, _ = api
    local = client.post('/note-docs/', json={'title': 'MY PRIVATE LOCAL DOC'}).json()
    local_id = str(local['numeric_id'] if local.get('numeric_id') else local['id'])
    gid = create_graph(client, portable({A: refs.ref_details(local_id)}, {}, [local_id]), 'foreign')
    _, content = read_graph(client, gid)
    assert import_prg(content)[A]['details'] == refs.unresolved_details(local_id)
    info = client.get(f'/files/{gid}/nodes/{A}/document').json()
    assert info == {'nodeId': A, 'state': 'unresolved', 'document': None, 'originId': local_id}
    assert refs.PORTABLE_MEMBER not in zipfile.ZipFile(io.BytesIO(client.get(f'/files/{gid}/original').content)).namelist()


def test_portable_snapshot_becomes_one_new_shared_document_and_rejects_aliases(api):
    client, _, engine = api
    data = portable({A: refs.ref_details('900'), B: refs.ref_details('900')},
                    {'900': {'title': '快照', 'format_type': 'plate', 'content': plate('snapshot body')}})
    gid = create_graph(client, data, 'shared')
    objects = import_prg(read_graph(client, gid)[1])
    new_id = refs.document_ref(objects[A])
    assert new_id and new_id != '900' and refs.document_ref(objects[B]) == new_id
    with Session(engine) as db:
        assert len(db.exec(select(NoteNode)).all()) == 1
    alias = portable({A: refs.ref_details('900')},
                     {'0900': {'title': 'x', 'format_type': 'plate', 'content': plate('x')}})
    assert client.post('/files', json={'title': 'alias', 'content': b64(alias)}).status_code == 422


def test_plain_upload_never_binds_even_an_owned_readable_local_document(api):
    client, _, _ = api
    local = client.post('/note-docs/', json={'title': 'MY OWN LOCAL DOC'}).json()
    local_id = str(local['numeric_id'] if local.get('numeric_id') else local['id'])
    assert client.get(f'/note-docs/{local_id}').status_code == 200  # Owned and readable by the importer.
    gid = create_graph(client, objects_archive({A: refs.ref_details(local_id), B: para('inline kept')}), 'foreign plain')
    objects = import_prg(read_graph(client, gid)[1])
    assert objects[A]['details'] == refs.unresolved_details(local_id)
    assert objects[B]['details'] == para('inline kept')
    assert client.get(f'/files/{gid}/nodes/{A}/document').json()['document'] is None


def server_copy(client, source_id, title, parent_id=0, **extra):
    return client.post('/files', json={'title': title, 'sourceId': source_id, 'parentId': parent_id, **extra})


@pytest.mark.parametrize('collaborative', [False, True])
def test_server_copy_keeps_exact_document_identity(api, collaborative):
    client, who, _ = api
    gid = create_graph(client, objects_archive({A: para('body'), B: para('other')}))
    if collaborative:
        revision = read_graph(client, gid)[0]['revision']
        assert client.post(f'/files/{gid}/collaboration', json={'expectedRevision': revision}).status_code == 200
    document_id = promote(client, gid)  # Collaborative: lives only in object rows, not entry.content.
    folder = client.post('/files', json={'title': '目标', 'kind': 'folder'}).json()['id']
    response = server_copy(client, gid, '副本', folder)
    assert response.status_code == 200, response.text
    copied = response.json()
    assert (copied['title'], copied['parentId'], copied['collaborative'] if 'collaborative' in copied else False)         == ('副本', folder, False)
    objects = import_prg(read_graph(client, copied['id'])[1])
    assert refs.document_ref(objects[A]) == document_id and objects[B]['details'] == para('other')
    # A grantee without document access (denied on the document itself) may copy the graph,
    # but gets only the reference.
    assert client.put(f'/files/{gid}/access', json={'userId': 2, 'role': 'viewer'}).status_code == 200
    assert client.put(f'/note-docs/{document_id}/access', json={'grants': [{'subject_type': 'user', 'subject_user_id': 2, 'role': 'deny'}]}).status_code == 200
    who['id'] = 2
    theirs = server_copy(client, gid, '他人副本')
    assert theirs.status_code == 200, theirs.text
    assert refs.document_ref(import_prg(read_graph(client, theirs.json()['id'])[1])[A]) == document_id
    assert client.get(f'/files/{theirs.json()["id"]}/nodes/{A}/document').json()['document']['available'] is False
    assert 'body' not in stage_text(client.get(f'/files/{theirs.json()["id"]}/original').content)


def test_server_copy_requires_readable_document_source_and_no_upload(api):
    client, who, engine = api
    gid = create_graph(client, objects_archive({A: para('body')}))
    folder = client.post('/files', json={'title': '夹', 'kind': 'folder'}).json()['id']
    assert server_copy(client, gid, 'x', content=b64(objects_archive({A: para('forged')}))).status_code == 422
    assert server_copy(client, gid, 'x', original=b64(objects_archive({A: para('forged')}))).status_code == 422
    assert server_copy(client, folder, 'x').status_code == 422
    assert server_copy(client, 999999, 'x').status_code == 404
    who['id'] = 3  # No grant on the source.
    assert server_copy(client, gid, 'x').status_code == 404
    who['id'] = 1
    promote(client, gid)
    with Session(engine) as db:
        before = (len(db.exec(select(GraphResource)).all()), len(db.exec(select(NoteNode)).all()))
    assert server_copy(client, gid, '图').status_code == 409  # Same name as the source in the same folder.
    with Session(engine) as db:
        assert (len(db.exec(select(GraphResource)).all()), len(db.exec(select(NoteNode)).all())) == before


def test_explorer_copy_still_keeps_references(api):
    client, _, _ = api
    gid = create_graph(client, objects_archive({A: para('body')}))
    document_id = promote(client, gid)
    copied = client.post('/files/operations', json={'action': 'copy', 'ids': [gid], 'parentId': 0})
    assert copied.status_code == 200, copied.text
    objects = import_prg(read_graph(client, copied.json()['entries'][0]['id'])[1])
    assert refs.document_ref(objects[A]) == document_id


# --- C. pre-promotion bodies vs later graph grantees -------------------------------

def test_new_grantee_cannot_recover_promoted_body_via_original_or_copy(api):
    client, who, _ = api
    gid = create_graph(client, objects_archive({A: para(SECRET)}))
    promote(client, gid)
    assert SECRET in stage_text(client.get(f'/files/{gid}/original').content)  # Owner backup preserved.
    assert client.put(f'/files/{gid}/access', json={'userId': 2, 'role': 'viewer'}).status_code == 200
    who['id'] = 2
    assert SECRET not in stage_text(read_graph(client, gid)[1])
    assert client.get(f'/files/{gid}/original').status_code == 404
    copied = client.post('/files/operations', json={'action': 'copy', 'ids': [gid], 'parentId': 0})
    assert copied.status_code == 200, copied.text
    copy_id = copied.json()['entries'][0]['id']
    assert SECRET not in stage_text(client.get(f'/files/{copy_id}/original').content)
    assert SECRET not in stage_text(read_graph(client, copy_id)[1])


def test_new_grantee_cannot_replay_pre_promotion_collaboration_history(api):
    client, who, _ = api
    gid = create_graph(client, objects_archive({A: para(SECRET)}))
    revision = read_graph(client, gid)[0]['revision']
    assert client.post(f'/files/{gid}/collaboration', json={'expectedRevision': revision}).status_code == 200
    promote(client, gid)
    owner_log = client.get(f'/files/{gid}/collaboration', params={'after': 0}).json()
    assert any(SECRET in json.dumps(op['changes'], ensure_ascii=False) for op in owner_log['operations'])
    head = owner_log['revision']
    assert client.put(f'/files/{gid}/access', json={'userId': 2, 'role': 'editor'}).status_code == 200
    who['id'] = 2
    assert client.get(f'/files/{gid}/collaboration', params={'after': 0}).status_code == 409
    snapshot = client.get(f'/files/{gid}/collaboration').json()
    assert SECRET not in json.dumps(snapshot['objects'], ensure_ascii=False)
    assert client.get(f'/files/{gid}/collaboration', params={'after': head}).json()['operations'] == []
