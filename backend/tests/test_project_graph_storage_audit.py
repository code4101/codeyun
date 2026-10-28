"""Stage 1 audit on temporary graphs only (isolated SQLite)."""
import io
import zipfile

import msgpack
import pytest
from sqlmodel import Session, create_engine, select

from backend.core.collaboration.objects import ObjectHead, ObjectValue, ObjectCommit
from backend.core.project_graph import storage_audit
from backend.core.project_graph.codec import import_prg
from backend.models import GraphResource

A = '11111111-1111-4111-8111-111111111111'


def prg(attachments=None, extra=None):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        archive.writestr('stage.msgpack', msgpack.packb([{'_': 'TextNode', 'uuid': A, 'text': 'A', 'details': []}], use_bin_type=True))
        archive.writestr('metadata.msgpack', msgpack.packb({'version': 18}, use_bin_type=True))
        for name, data in (attachments or {}).items():
            archive.writestr('attachments/' + name, data)
        for name, data in (extra or {}).items():
            archive.writestr(name, data)
    return out.getvalue()


@pytest.fixture
def db(tmp_path):
    engine = create_engine(f'sqlite:///{tmp_path / "audit.db"}')
    for model in (GraphResource, ObjectHead, ObjectValue, ObjectCommit):
        model.__table__.create(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def add(session, rid, content):
    session.add(GraphResource(id=rid, owner_id=1, kind='document', title='g', name_key=f'g{rid}', content=content, revision=1))
    session.commit()


def snapshot(session):
    return [(row.id, row.revision, row.content) for row in session.exec(select(GraphResource)).all()]


def test_small_oversized_and_unknown_member_graphs(db, monkeypatch):
    monkeypatch.setattr(storage_audit, 'MAX_BYTES', 50_000)
    add(db, 1, prg())
    add(db, 2, prg(attachments={'big.png': b'\x89PNG' + bytes(60_000)}))
    add(db, 3, prg(extra={'future/extension.bin': b'keep-me'}))
    report = storage_audit.audit(db)
    rows = {row['id']: row for row in report['graphs']}
    assert rows[1]['roundTrip'] == 'ok' and rows[1]['migratable'] and not rows[1]['overLimitInline']
    assert rows[2]['attachmentCount'] == 1 and rows[2]['attachmentBytes'] == 60_004
    assert rows[2]['overLimitInline'] is True and rows[2]['overLimitExternal'] is False, 'externalizing makes it fit'
    assert rows[2]['objectBytesInline'] > 80_000 > rows[2]['objectBytesExternal']
    assert rows[3]['templateOnlyMembers'] == ['future/extension.bin'] and rows[3]['roundTrip'] == 'ok'
    assert report['summary'] == {'graphs': 3, 'migrated': 0, 'overLimitInline': 1, 'overLimitExternal': 0,
                                 'roundTripProblems': 0, 'withTemplateOnlyMembers': 1, 'migratable': 3}
    assert '\troundTrip=ok\t' in storage_audit.format_row(rows[1])


def test_migrated_broken_and_read_only(db):
    content = prg()
    add(db, 4, content)
    db.add(ObjectHead(resource_id=4))
    db.add_all([ObjectValue(resource_id=4, object_id=k, value=v) for k, v in import_prg(content).items()])
    db.commit()
    add(db, 5, b'not a zip')
    before = snapshot(db)
    rows = {row['id']: row for row in storage_audit.audit(db)['graphs']}
    assert rows[4]['migrated'] is True and rows[4]['roundTrip'] == 'ok'
    assert rows[5]['roundTrip'] == 'error' and rows[5]['migratable'] is False
    assert snapshot(db) == before, 'the audit never writes'
    assert [row['id'] for row in storage_audit.audit(db, only=4)['graphs']] == [4]
