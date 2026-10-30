"""A second, non-PG provider proves the shared protocol has no graph dependency.

This is a disposable paragraph document, not a migration of production notes.
It uses real CodeYun tokens and the existing resource grant authority.
"""
from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlmodel import SQLModel, Field, Session, create_engine

from backend.core.access.auth import create_user_access_token
from backend.core.resources.catalog import resource_role
from backend.core.collaboration.objects import ObjectHead, ObjectValue, ObjectCommit, ObjectRoom, rooms, snapshot
from backend.core.collaboration.socket import serve_socket
from backend.models import User, ResourceAccessGrant


class ParagraphFixture(SQLModel, table=True):
    id: int = Field(primary_key=True)
    revision: int = 0


class ParagraphProvider:
    def role(self, session, resource_id, user):
        role = resource_role(session, 'note', resource_id, 1, user)
        if not session.get(ParagraphFixture, resource_id) or role == 'deny':
            raise HTTPException(404, '文档不存在')
        return role

    def validate(self, objects, changes):
        if any(not isinstance(value.get('text'), str) for value in objects.values()):
            raise HTTPException(422, '段落需要文本')

    def touch(self, session, resource_id):
        session.execute(update(ParagraphFixture).where(ParagraphFixture.id == resource_id).values(
            revision=ParagraphFixture.revision + 1))


def receive(ws, kind, identity=None):
    for _ in range(50):
        value = ws.receive_json()
        if value['type'] == kind and (identity is None or value.get('id') == identity):
            return value
    raise AssertionError(f'missing {kind}')


def test_paragraph_provider_atomicity_document_isolation_and_cold_recovery(tmp_path):
    database = f'sqlite:///{tmp_path / "paragraph.db"}'
    engine = create_engine(database, connect_args={'check_same_thread': False})
    for model in (ParagraphFixture, ObjectHead, ObjectValue, ObjectCommit, User, ResourceAccessGrant):
        model.__table__.create(engine)
    with Session(engine) as db:
        owner = User(id=1, username='paragraph-owner', hashed_password='')
        db.add(owner)
        for rid in (9001, 9002):
            db.add(ParagraphFixture(id=rid))
            db.add(ObjectHead(resource_id=rid))
            db.add(ObjectValue(resource_id=rid, object_id='paragraph-1', value={'text': 'original'}))
        db.commit()
        token = create_user_access_token(owner)
    app = FastAPI()
    provider = ParagraphProvider()
    @app.websocket('/documents/{rid}')
    async def socket(ws: WebSocket, rid: int):
        with Session(engine) as db:
            await serve_socket(ws, rid, db, rooms.setdefault(rid, ObjectRoom(rid, provider)))
    with TestClient(app) as client:
        with client.websocket_connect('/documents/9001') as one, client.websocket_connect('/documents/9002') as two:
            for ws in (one, two):
                ws.send_json({'type': 'auth', 'token': token})
                receive(ws, 'joined')
                ws.send_json({'type': 'acquire', 'id': 'lease', 'objects': ['paragraph-1']})
            lease = receive(one, 'locked')['tokens']
            assert receive(two, 'locked')['tokens'] != lease  # Same object ID, different document.
            command = dict(type='commit', id='write', mutationId='receipt', tokens=lease,
                changes=[dict(id='paragraph-1', before={'text': 'original'}, after={'text': 'saved'})])
            # A provider rejection must change neither object/cache nor resource revision.
            one.send_json({**command, 'changes': [dict(id='paragraph-1', before={'text': 'original'}, after={'text': 42})]})
            assert receive(one, 'error', 'write')['code'] == 422
            one.send_json(command)
            assert receive(one, 'commit', 'write')['revision'] == 1
            one.send_json({**command, 'mutationId': 'stale'})
            assert receive(one, 'error', 'write')['code'] == 409
            # A field patch is pushed as a patch (only the changed fields) but stored as a whole change.
            one.send_json(dict(type='commit', id='patch', mutationId='p1', tokens=lease, changes=[
                {'id': 'paragraph-1', 'patch': {'text': 'patched'}, 'unset': [], 'base': {'text': 'saved'}}]))
            pushed = receive(one, 'commit', 'patch')
            assert pushed['revision'] == 2 and pushed['changes'] == [
                {'id': 'paragraph-1', 'patch': {'text': 'patched'}, 'unset': [], 'base': {'text': 'saved'}}]
    # Close every DB connection and recreate both engine and room authority.
    engine.dispose()
    rooms.clear()
    engine = create_engine(database, connect_args={'check_same_thread': False})
    with Session(engine) as db:
        assert snapshot(db, 9001)['objects'] == {'paragraph-1': {'text': 'patched'}}
        stored = db.get(ObjectCommit, (9001, 'p1')).changes
        assert stored == [{'id': 'paragraph-1', 'before': {'text': 'saved'}, 'after': {'text': 'patched'}}], 'replay and filters keep whole changes'
        assert snapshot(db, 9002)['objects'] == {'paragraph-1': {'text': 'original'}}
        assert db.get(ParagraphFixture, 9001).revision == 2
    with TestClient(app) as client, client.websocket_connect('/documents/9001') as ws:
        ws.send_json({'type': 'auth', 'token': token, 'pendingMutationIds': ['receipt']})
        joined = receive(ws, 'joined')
        assert joined['accepted'] == ['receipt']
        ws.send_json({'type': 'acquire', 'id': 'lease', 'objects': ['paragraph-1']})
        assert receive(ws, 'locked')['tokens'] != lease
        # A retry after cold recovery resolves the receipt without a second write.
        ws.send_json(command)
        assert receive(ws, 'commit', 'write')['revision'] == 1
    engine.dispose()
    rooms.clear()


def test_field_patch_checks_only_the_touched_fields():
    import pytest
    from fastapi import HTTPException
    from backend.core.collaboration.objects import apply_field_patch
    current = {'text': 'A', 'location': [5, 5], 'color': 1}
    # Dragging submits only the location; a concurrent title edit elsewhere does not conflict.
    moved = apply_field_patch({**current, 'text': 'A2'}, {'id': 'n', 'patch': {'location': [9, 9]}, 'base': {'location': [5, 5]}})
    assert moved['after'] == {'text': 'A2', 'location': [9, 9], 'color': 1}
    renamed = apply_field_patch(current, {'id': 'n', 'patch': {'text': 'B'}, 'base': {'text': 'A'}, 'unset': []})
    assert renamed['after']['text'] == 'B' and renamed['before'] == current
    assert 'color' not in apply_field_patch(current, {'id': 'n', 'unset': ['color'], 'patch': {}, 'base': {'color': 1}})['after']
    with pytest.raises(HTTPException, match='字段 location'):
        apply_field_patch(current, {'id': 'n', 'patch': {'location': [1, 1]}, 'base': {'location': [0, 0]}})
    with pytest.raises(HTTPException, match='缺少原值'):
        apply_field_patch(current, {'id': 'n', 'patch': {'text': 'B'}, 'base': {}})
    with pytest.raises(HTTPException, match='已被删除'):
        apply_field_patch(None, {'id': 'n', 'patch': {'text': 'B'}, 'base': {'text': 'A'}})


def test_agent_edits_are_pushed_as_field_patches():
    from backend.core.collaboration.objects import apply_field_patch, as_field_patch
    before = {'text': 'A', 'location': [0, 0], 'updatedAt': 1}
    after = {'text': 'B', 'location': [0, 0], 'updatedAt': 2}
    wire = as_field_patch({'id': 'n', 'before': before, 'after': after})
    assert wire == {'id': 'n', 'patch': {'text': 'B', 'updatedAt': 2}, 'unset': [], 'base': {'text': 'A', 'updatedAt': 1}}
    assert apply_field_patch(before, wire)['after'] == after
    created = {'id': 'm', 'before': None, 'after': {'text': 'M'}}
    assert as_field_patch(created) is created
    reordered = {'id': 'n', 'before': before, 'after': dict(reversed(list(before.items())))}
    assert as_field_patch(reordered) is reordered
