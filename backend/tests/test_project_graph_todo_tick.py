"""Todo scheduler tick end to end on a temporary graph: load → decide → write back → status."""
import asyncio
import io
import zipfile
from datetime import datetime, timedelta, timezone

import msgpack
import pytest
from sqlmodel import Session, create_engine

from backend.core.collaboration import objects as collaboration
from backend.core.collaboration.objects import ObjectCommit, ObjectHead, ObjectValue
from backend.core.project_graph import todo_loop
from backend.core.project_graph.codec import import_prg
from backend.models import AppSetting, GraphResource, ResourceAccessGrant, ResourceIdentity, User

TZ = timezone(timedelta(hours=8))
NOW = datetime(2026, 10, 29, 22, 5, tzinfo=TZ)
CORE, MOMENTS, OFFICIAL, EDGE = (f'{i}{i}{i}{i}{i}{i}{i}{i}-{i}{i}{i}{i}-4{i}{i}{i}-8{i}{i}{i}-{i * 12}' for i in range(1, 5))
WINDOW = {'start': '22:00', 'end': '02:00'}


def node(uuid, text, todo):
    return {'_': 'TextNode', 'uuid': uuid, 'text': text, 'details': [], 'todo': todo, 'createdAt': 1, 'updatedAt': 1,
            'collisionBox': {'_': 'CollisionBox', 'shapes': [{'_': 'Rectangle', 'location': {'_': 'Vector', 'x': 0, 'y': 0},
                                                             'size': {'_': 'Vector', 'x': 100, 'y': 40}}]}}


def prg():
    due = '2026-10-29T22:00:00+08:00'
    stage = [node(CORE, '核心收发', {'status': 'doing', 'device': 'mf', 'nextTime': None, 'window': None, 'priority': 0}),
             node(MOMENTS, '朋友圈', {'status': 'todo', 'device': 'mf', 'nextTime': due, 'window': WINDOW, 'priority': 1}),
             node(OFFICIAL, '公众号', {'status': 'todo', 'device': 'mac', 'nextTime': due, 'window': WINDOW, 'priority': 0}),
             {'_': 'LineEdge', 'uuid': EDGE, 'text': '前置', 'associationList': [{'$': '/0'}, {'$': '/1'}], 'createdAt': 1, 'updatedAt': 1}]
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        archive.writestr('stage.msgpack', msgpack.packb(stage, use_bin_type=True))
        archive.writestr('metadata.msgpack', msgpack.packb({'version': 18}, use_bin_type=True))
    return out.getvalue()


@pytest.fixture
def graph(tmp_path, monkeypatch):
    collaboration.rooms.clear()
    engine = create_engine(f'sqlite:///{tmp_path / "tick.db"}')
    for model in (User, AppSetting, ResourceIdentity, GraphResource, ResourceAccessGrant, ObjectHead, ObjectValue, ObjectCommit):
        model.__table__.create(engine)
    with Session(engine) as db:
        db.add(User(id=1, username='owner', hashed_password=''))
        db.add(GraphResource(id=77, owner_id=1, kind='document', title='待办图', content=prg(), revision=1))
        db.commit()
    import backend.db
    monkeypatch.setattr(backend.db, 'engine', engine)
    monkeypatch.setenv('CODEYUN_TODO_GRAPHS', '77')
    monkeypatch.delenv('CODEYUN_TODO_SCHEDULER_LIVE', raising=False)
    yield engine
    engine.dispose()
    collaboration.rooms.clear()


def stored(engine):
    with Session(engine) as db:
        return import_prg(db.get(GraphResource, 77).content)


def test_dry_run_tick_postpones_waiting_todos_and_withholds_dispatch(graph, monkeypatch):
    sent = []
    monkeypatch.setattr(todo_loop, 'dispatch', lambda graph_id, decision: sent.append(decision['id']))
    status = asyncio.run(todo_loop.tick(NOW))
    objects = stored(graph)
    # 朋友圈 waits for 核心收发 (doing): postponed to the next full hour even in dry run.
    assert objects[MOMENTS]['todo']['nextTime'] == '2026-10-29T23:00:00+08:00'
    assert objects[MOMENTS]['todoLog'][-1].endswith('顺延到 23:00：前置未完成（核心收发）')
    # 公众号 has no prerequisite: its dispatch is only logged.
    assert objects[OFFICIAL]['todo']['status'] == 'todo' and '[dry-run] 派发给 mac' in objects[OFFICIAL]['todoLog'][-1]
    assert sent == [] and status['dryRun'] is True and status['ok'] is True
    assert status['counts'] == {'postpone': 1, 'dispatch': 1} and status['graphs']['77']['due'] == 2
    # The next tick: 朋友圈 is no longer due; the withheld dispatch refreshes its single log line.
    asyncio.run(todo_loop.tick(NOW + timedelta(minutes=5)))
    objects = stored(graph)
    assert len(objects[MOMENTS]['todoLog']) == 1 and len(objects[OFFICIAL]['todoLog']) == 1


def test_live_tick_dispatches_and_marks_doing(graph, monkeypatch):
    sent = []
    monkeypatch.setenv('CODEYUN_TODO_SCHEDULER_LIVE', '1')
    monkeypatch.setattr(todo_loop, 'dispatch', lambda graph_id, decision: sent.append((graph_id, decision['id'], decision['device'])))
    status = asyncio.run(todo_loop.tick(NOW))
    objects = stored(graph)
    assert sent == [(77, OFFICIAL, 'mac')]
    assert objects[OFFICIAL]['todo']['status'] == 'doing' and objects[OFFICIAL]['todo']['nextTime'] is None
    assert status['dryRun'] is False and status['counts'] == {'postpone': 1, 'dispatch': 1}
