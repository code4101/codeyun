"""Existing HTML/Markdown documents are linkable, editable and portable verbatim."""
import base64
import json

import pytest
from sqlmodel import Session

from backend.api.routes.notes.notes import build_note_node
from backend.core.project_graph import document_refs as refs
from backend.models import NoteNode, User
from backend.schemas import NoteCreate
from backend.tests.test_project_graph_documents import A, B, api, b64, graph, notes, objects_of, text_node  # noqa: F401

HTML = '<h2>星图日记</h2><p><strong>加粗</strong> <em>斜体</em> <a href="https://example.com">链接</a></p><ul><li>一</li></ul>'
MARKDOWN = '# 标题\n\n- **列表** 项\n\n```python\nprint("x")\n```\n'


def existing_note(engine, owner_id, format_type, content, title):
    """A note created the way the Star-diary notes library creates them."""
    with Session(engine) as db:
        note = build_note_node(NoteCreate(title=title, format_type=format_type, content=content), owner_id, db)
        db.add(note)
        db.commit()
        return str(note.numeric_id)


@pytest.mark.parametrize('format_type,content', [('html', HTML), ('markdown', MARKDOWN)])
def test_existing_document_is_linked_read_and_updated_in_its_own_format(api, format_type, content):
    client, _, engine = api
    doc_id = existing_note(engine, 1, format_type, content, '已有文档')
    rid = graph(client, [text_node(A, []), text_node(B, [])])
    for node in (A, B):
        response = client.post(f'/files/{rid}/nodes/{node}/document', json={'action': 'link', 'documentId': doc_id})
        assert response.status_code == 200, response.text
        assert response.json()['document']['formatType'] == format_type
    assert set(refs.graph_refs(objects_of(client, rid)).values()) == {doc_id}
    detail = client.get(f'/note-docs/{doc_id}').json()
    assert (detail['format_type'], detail['content']) == (format_type, content)
    edited = content + ('<p>追加</p>' if format_type == 'html' else '\n追加\n')
    updated = client.put(f'/note-docs/{doc_id}', json={'content': edited, 'base_version': detail['version'],
                                                       'expected_fields': {'content': content}})
    assert updated.status_code == 200 and (updated.json()['format_type'], updated.json()['content']) == (format_type, edited)
    with Session(engine) as db:
        assert db.get(NoteNode, doc_id).format_type == format_type


def test_portable_export_restores_html_and_markdown_bytes_as_new_owned_documents(api):
    client, who, engine = api
    html_id = existing_note(engine, 1, 'html', HTML, 'HTML 文档')
    md_id = existing_note(engine, 1, 'markdown', MARKDOWN, 'MD 文档')
    rid = graph(client, [text_node(A, []), text_node(B, [])])
    client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'link', 'documentId': html_id})
    client.post(f'/files/{rid}/nodes/{B}/document', json={'action': 'link', 'documentId': md_id})
    portable = client.get(f'/files/{rid}/portable').content
    manifest = refs.read_portable_manifest(portable)
    assert {k: (v['format_type'], v['content']) for k, v in manifest['documents'].items()} == {
        html_id: ('html', HTML), md_id: ('markdown', MARKDOWN)}
    who['id'] = 2
    imported = client.post('/files', json={'title': '导入', 'content': b64(portable)}).json()
    objects = objects_of(client, imported['id'])
    new_html, new_md = refs.document_ref(objects[A]), refs.document_ref(objects[B])
    assert {new_html, new_md}.isdisjoint({html_id, md_id})
    for new_id, format_type, content in ((new_html, 'html', HTML), (new_md, 'markdown', MARKDOWN)):
        detail = client.get(f'/note-docs/{new_id}').json()
        assert (detail['format_type'], detail['content'], detail['access']['role']) == (format_type, content, 'manager')
        assert detail['note_form'] == 'document'
    assert client.get(f'/note-docs/{html_id}').status_code == 403


def test_denied_html_document_is_not_exported_and_invalid_snapshots_are_rejected(api):
    client, who, engine = api
    secret = existing_note(engine, 2, 'html', '<p><strong>机密 HTML</strong></p>', '他人')
    rid = graph(client, [text_node(A, [])])
    assert client.post(f'/files/{rid}/nodes/{A}/document', json={'action': 'link', 'documentId': secret}).status_code == 404
    with Session(engine) as db:
        # Even a pre-existing reference to a denied document exports no body.
        from backend.models import GraphResource
        from backend.core.project_graph.codec import export_prg, import_prg
        entry = db.get(GraphResource, rid)
        objects = import_prg(entry.content)
        objects[A] = {**objects[A], 'details': refs.ref_details(secret)}
        entry.content = export_prg(entry.content, objects)
        db.add(entry)
        db.commit()
    exported = client.get(f'/files/{rid}/portable')
    manifest = refs.read_portable_manifest(exported.content)
    assert manifest['documents'] == {} and manifest['unavailable'] == [secret]
    # A snapshot whose format is unknown, or whose Plate body is invalid, is refused.
    for snapshot in ({'title': 'x', 'format_type': 'docx', 'content': 'x'},
                     {'title': 'x', 'format_type': 'plate', 'content': '<p>not plate</p>'}):
        forged = refs.replace_members(base64.b64decode(b64(exported.content)), {
            refs.PORTABLE_MEMBER: json.dumps({'schema': refs.PORTABLE_SCHEMA, 'version': 1,
                                              'documents': {secret: snapshot}, 'unavailable': []}).encode()})
        assert client.post('/files', json={'title': 'bad-' + snapshot['format_type'], 'content': b64(forged)}).status_code == 422


def test_independent_create_supports_explicit_format(api):
    client, _, _ = api
    doc = client.post('/note-docs/', json={'title': 'HTML', 'format_type': 'html', 'content': HTML}).json()
    assert (doc['format_type'], doc['content'], doc['note_form']) == ('html', HTML, 'document')
    assert client.post('/note-docs/', json={'title': 'bad', 'format_type': 'plate', 'content': '<p>x</p>'}).status_code == 422


def test_provider_update_enforces_editor_access_on_the_first_attempt(api):
    from fastapi import HTTPException
    from backend.core.notes import documents as note_docs
    _, _, engine = api
    doc_id = existing_note(engine, 1, 'html', HTML, '仅所有者')
    with Session(engine) as db:
        stranger, note = db.get(User, 2), note_docs.get_note_doc(db, doc_id)
        with pytest.raises(HTTPException) as denied:
            note_docs.apply_note_doc_update(db, note, note_docs.NoteDocUpdateRequest(content='<p>x</p>'), stranger)
        assert denied.value.status_code == 403
    with Session(engine) as db:
        assert db.get(NoteNode, doc_id).content == HTML
