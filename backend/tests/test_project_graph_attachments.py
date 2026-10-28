"""Stage 2: PG attachments reuse the shared content-addressed attachment store."""
import hashlib

import pytest
from fastapi import HTTPException
from sqlmodel import Session, create_engine

from backend.core.project_graph import attachments
from backend.models import AppSetting, GraphResource, ResourceAccessGrant, ResourceIdentity, User


@pytest.fixture
def store(tmp_path, monkeypatch):
    folder = tmp_path / 'attachments'
    folder.mkdir()
    indexed = []
    monkeypatch.setattr(attachments, 'get_attachments_dir', lambda: folder)
    monkeypatch.setattr(attachments, 'index_attachment_file_resource',
                        lambda session, path, mime_type=None: indexed.append((path.name, mime_type)))
    return folder, indexed


def test_put_is_content_addressed_and_shared_with_upload_naming(store):
    folder, indexed = store
    data = b'\x89PNG' + bytes(100)
    first = attachments.put(None, data, 'photo.PNG')
    again = attachments.put(None, data, 'other.png')
    digest = hashlib.sha256(data).hexdigest()
    assert first == again == {'$attachment': digest[:32] + '.png', 'sha256': digest, 'size': 104, 'mime': 'image/png'}
    assert [p.name for p in folder.iterdir()] == [digest[:32] + '.png'], 'one file, same naming as inline_images'
    assert attachments.url(first) == f'/static/attachments/{digest[:32]}.png'
    assert indexed[0] == (digest[:32] + '.png', 'image/png')
    assert attachments.get(first) == data
    assert attachments.put(None, b'x', 'a.jpeg')['$attachment'].endswith('.jpg')
    assert attachments.put(None, b'y', 'no-extension')['mime'] == 'application/octet-stream'


def test_get_rejects_bad_references_and_tampered_bytes(store):
    folder, _ = store
    reference = attachments.put(None, b'original', 'a.svg')
    (folder / reference['$attachment']).write_bytes(b'tampered')
    with pytest.raises(attachments.AttachmentError, match='不一致'):
        attachments.get(reference)
    for bad in ['../secret.png', {'$attachment': 'x.png'}, {'$attachment': '0' * 32 + '.png'}]:
        with pytest.raises(attachments.AttachmentError):
            attachments.get(bad)
    with pytest.raises(attachments.AttachmentError):
        attachments.put(None, b'', 'a.png')


def test_reading_through_a_graph_requires_its_role(store, tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "acl.db"}')
    for model in (User, AppSetting, ResourceIdentity, GraphResource, ResourceAccessGrant):
        model.__table__.create(engine)
    with Session(engine) as db:
        owner, stranger = User(id=1, username='o', hashed_password=''), User(id=2, username='s', hashed_password='')
        db.add_all([owner, stranger, GraphResource(id=10, owner_id=1, kind='document', title='g')])
        db.commit()
        reference = attachments.put(db, b'graph-image', 'a.png')
        assert attachments.get_for_graph(db, db.get(User, 1), 10, reference) == b'graph-image'
        with pytest.raises(HTTPException) as denied:
            attachments.get_for_graph(db, db.get(User, 2), 10, reference)
        assert denied.value.status_code == 404
    engine.dispose()
