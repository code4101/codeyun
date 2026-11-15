"""data:image bodies are stored once as attachments and referenced by URL."""
import base64
import json

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.core.resources import inline_images

PNG = b'\x89PNG\r\n\x1a\n' + b'x' * 64
DATA_URL = 'data:image/png;base64,' + base64.b64encode(PNG).decode()


@pytest.fixture
def session():
    # conftest isolates the attachment store per test.
    engine = create_engine('sqlite://')
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def test_nested_data_image_becomes_attachment_url_and_is_deduplicated(session):
    blocks = [{'type': 'codeyun-collapse', 'children': [{'type': 'img', 'url': DATA_URL, 'children': [{'text': ''}]}]},
              {'type': 'img', 'url': DATA_URL, 'children': [{'text': ''}]},
              {'type': 'img', 'url': 'https://example.com/a.png', 'children': [{'text': ''}]}]
    value, replaced = inline_images.externalize_blocks(session, blocks)
    assert replaced == 2
    first, second = value[0]['children'][0]['url'], value[1]['url']
    assert first == second and first.startswith('/static/attachments/') and first.endswith('.png')
    assert value[2]['url'] == 'https://example.com/a.png'
    [stored] = [p for p in inline_images.get_attachments_dir().iterdir() if p.is_file()]
    assert stored.read_bytes() == PNG and 'data:' not in json.dumps(value)


def test_plate_envelope_without_images_is_untouched_and_bad_data_is_kept(session):
    plain = json.dumps({'schema': 'codeyun.plate', 'version': 1, 'value': [{'type': 'p', 'children': [{'text': 'x'}]}]})
    assert inline_images.externalize_plate_content(session, plain) is plain
    broken = json.dumps({'schema': 'codeyun.plate', 'version': 1,
                         'value': [{'type': 'img', 'url': 'data:image/png;base64,@@@', 'children': [{'text': ''}]}]})
    assert inline_images.externalize_plate_content(session, broken) == broken


def test_new_plate_document_stores_images_by_url(session, monkeypatch):
    from backend.core.notes import documents as note_docs
    from backend.models import User
    user = User(id=1, username='u', hashed_password='x', is_active=True)
    session.add(user); session.commit()
    content = note_docs.plate_envelope([{'type': 'img', 'url': DATA_URL, 'children': [{'text': ''}]}])
    note = note_docs.build_plate_note_doc(session, user, title='T', content=content)
    session.commit()
    url = note_docs.plate_value(note)[0]['url']
    assert url.startswith('/static/attachments/') and 'base64' not in note.content


def test_only_server_side_writers_rewrite_images():
    from backend.core.notes import documents as note_docs
    assert note_docs.EXTERNALIZE_IMAGE_SOURCES == {'agent', 'task_answer'}


def test_agent_document_write_stores_images_by_url_but_editor_saves_are_untouched(session):
    from backend.core.notes import documents as note_docs
    from backend.models import User
    user = User(id=1, username='u', hashed_password='x', is_active=True, is_superuser=True)
    session.add(user); session.commit()
    note = note_docs.build_plate_note_doc(session, user, title='T')
    session.commit(); session.refresh(note)
    content = note_docs.plate_envelope([{'type': 'img', 'url': DATA_URL, 'children': [{'text': ''}]}])
    request = note_docs.NoteDocUpdateRequest(base_version=note.version, content=content)
    note = note_docs.apply_note_doc_update(session, note, request, user, source_kind='agent')
    url = note_docs.plate_value(note)[0]['url']
    assert url.startswith('/static/attachments/') and 'base64' not in note.content
    # Editor ("user") saves keep the client's exact body (the editor itself uploads images).
    request = note_docs.NoteDocUpdateRequest(base_version=note.version, content=content)
    note = note_docs.apply_note_doc_update(session, note, request, user)
    assert note_docs.plate_value(note)[0]['url'] == DATA_URL
