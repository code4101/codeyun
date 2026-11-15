"""Explicit graph HTTP group keeps host sockets, leases and in-flight edits."""
import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
import pytest
from backend.tests.test_project_graph_collaboration import api, prepare, headers, join, lock, receive, A
from backend.core.collaboration.objects import rooms
from backend.core.project_graph import edits
from backend.core.runtime import project_graph as host
from backend.core.services.reload_policy import locally_reloadable

pytestmark = pytest.mark.parametrize("api", [True], indirect=True)


def test_all_sources_atomic_failure_recovery_and_live_socket(api, monkeypatch):
    client, tokens = api
    module = client.app.state.graph_reload
    originals = [p.read_text(encoding="utf-8") for p in module.paths]
    def forbidden(*args, **kwargs):
        raise AssertionError("HTTP update started recovery")
    monkeypatch.setattr(host, "scheduler_loop", forbidden)
    rid, objects = prepare(client, tokens)
    schema = client.app.openapi()
    with client.websocket_connect(f"/files/{rid}/collaboration/socket") as socket:
        peer = join(socket, tokens[1])["peerId"]
        lease = lock(socket, A)
        room = rooms[rid]
        for i, (path, original) in enumerate(zip(module.paths, originals)):
            assert locally_reloadable(module.spec.sources[i])
            path.write_text(original + f"""
@router.get("/__reload/probe/{i}")
def generation_{i}():
    return 2
""", encoding="utf-8")
        # A failed last peer must not publish any of the earlier peers.
        module.paths[-1].write_text("invalid !!!", encoding="utf-8")
        module.refresh()
        assert module.describe()["state"] == "rejected"
        assert all(client.get(f"/files/__reload/probe/{i}").status_code != 200 for i in range(5))
        assert client.app.openapi() == schema
        module.paths[-1].write_text(originals[-1] + """
@router.get("/__reload/probe/4")
def generation_4():
    return 2
""", encoding="utf-8")
        module.refresh()
        assert module.describe()["state"] == "active"
        assert all(client.get(f"/files/__reload/probe/{i}").json() == 2 for i in range(5))
        assert rooms[rid] is room and peer in room.peers
        command = dict(type="commit", id="saved", mutationId="same-generation",
                       tokens=lease, changes=[dict(id=A, before=objects[A], after={**objects[A], "text":"after reload"})])
        socket.send_json(command)
        assert receive(socket, "commit", "saved")["revision"] == 1
        socket.send_json(command)
        assert receive(socket, "commit", "saved")["revision"] == 1
        assert client.get(f"/files/{rid}/collaboration", headers=headers(tokens,4)).status_code == 404
        for path, original in zip(module.paths, originals):
            path.write_text(original, encoding="utf-8")
        module.refresh()
        assert client.app.openapi() == schema and peer in room.peers


def test_inflight_edit_finishes_once(api, monkeypatch):
    client, tokens = api
    rid, _ = prepare(client,tokens)
    module = client.app.state.graph_reload
    entered = threading.Event()
    release = threading.Event()
    calls = []
    original = edits.commit_objects
    async def blocked(*args, **kwargs):
        calls.append(1)
        entered.set()
        assert await asyncio.to_thread(release.wait,5)
        return await original(*args,**kwargs)
    monkeypatch.setattr(edits,"commit_objects",blocked)
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(client.post,f"/files/{rid}/ops",
                              headers=headers(tokens),json={"ops":[{"op":"update_node","id":A,"patch":{"title":"updated"}}],"opId":"inflight"})
        try:
            assert entered.wait(3)
            module.paths[0].write_text(module.paths[0].read_text(encoding="utf-8")+"""
# new HTTP generation
""",encoding="utf-8")
            module.refresh()
            assert module.describe()["state"] == "active"
        finally:
            release.set()
        response = pending.result()
        assert response.status_code == 200, response.text
    assert calls == [1]
