"""Stage 10 batch migration on a temporary database and attachment directory."""
import io
import json
import zipfile

import msgpack
import pytest
from sqlmodel import Session, create_engine

from backend.core.collaboration import objects as collaboration
from backend.core.collaboration.objects import ObjectCommit, ObjectHead, ObjectValue
from backend.core.project_graph import attachments, storage_migrate
from backend.models import GraphResource, ResourceIdentity, User

A = '11111111-1111-4111-8111-111111111111'


def prg(image=b'img'):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        archive.writestr('stage.msgpack', msgpack.packb([{'_': 'TextNode', 'uuid': A, 'text': 'A', 'details': []}], use_bin_type=True))
        archive.writestr('metadata.msgpack', msgpack.packb({'version': 18}, use_bin_type=True))
        archive.writestr('attachments/a.png', image)
    return out.getvalue()


@pytest.fixture
def engine(tmp_path, monkeypatch):
    collaboration.rooms.clear()
    folder = tmp_path / 'attachments'; folder.mkdir()
    monkeypatch.setattr(attachments, 'get_attachments_dir', lambda: folder)
    monkeypatch.setattr(attachments, 'index_attachment_file_resource', lambda session, path, mime_type=None: None)
    engine = create_engine(f'sqlite:///{tmp_path / "migrate.db"}')
    for model in (User, ResourceIdentity, GraphResource, ObjectHead, ObjectValue, ObjectCommit):
        model.__table__.create(engine)
    with Session(engine) as db:
        db.add(User(id=1, username='u', hashed_password=''))
        for gid, content in [(1, prg(b'one')), (2, b'not a zip'), (3, prg(b'three')), (4, b'')]:
            db.add(GraphResource(id=gid, owner_id=1, kind='document', title=f'g{gid}', content=content, revision=1 if content else 0))
        db.add(GraphResource(id=5, owner_id=1, kind='document', title='gone', content=prg(), deleted=True))
        db.commit()
    yield engine
    engine.dispose()
    collaboration.rooms.clear()


def heads(engine):
    with Session(engine) as db:
        return sorted(gid for gid in range(1, 6) if db.get(ObjectHead, gid))


def test_dry_run_writes_nothing(engine, tmp_path):
    report = storage_migrate.run(engine, dry_run=True, report_path=tmp_path / 'r.json')
    assert report['summary'] == {'skipped': 1, 'would-fail': 1, 'would-migrate': 2}
    assert heads(engine) == [] and not list((tmp_path / 'attachments').iterdir())
    assert json.loads((tmp_path / 'r.json').read_text(encoding='utf-8'))['dryRun'] is True


def test_limit_resume_failures_and_idempotence(engine, tmp_path):
    path = tmp_path / 'report.json'
    first = storage_migrate.run(engine, limit=1, report_path=path)
    assert first['graphs'] == {'1': first['graphs']['1']} and first['graphs']['1']['status'] == 'migrated'
    assert heads(engine) == [1]
    resumed = storage_migrate.run(engine, resume=True, report_path=path)
    statuses = {gid: row['status'] for gid, row in resumed['graphs'].items()}
    assert statuses == {'1': 'migrated', '2': 'failed', '3': 'migrated', '4': 'skipped'}, 'a failure does not stop the run'
    assert resumed['graphs']['2']['code'] == 422
    assert heads(engine) == [1, 3], 'the deleted and the broken graph stay untouched'
    with Session(engine) as db:
        assert db.get(GraphResource, 3).revision == 2 and db.get(GraphResource, 2).revision == 1
    again = storage_migrate.run(engine, only=[1, 3], report_path=tmp_path / 'again.json')
    assert {row['status'] for row in again['graphs'].values()} == {'already'}
