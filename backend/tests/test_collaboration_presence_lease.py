"""Presence carries the body a peer is writing; agent edits wait out a person's lease."""
import inspect

from backend.core.collaboration.objects import ObjectRoom, Peer


def test_peer_public_carries_details_of():
    peer = Peer(socket=None, user_id=1, name='安', role='editor')
    assert peer.public()['detailsOf'] is None
    peer.details_of = 'node-1'
    assert peer.public()['detailsOf'] == 'node-1'


def test_holder_reports_another_peers_lease_with_time_left():
    room = ObjectRoom(1, provider=None)
    person, agent = Peer(socket=None, user_id=1, name='安', role='editor'), Peer(socket=None, user_id=1, name='Agent', role='editor')
    room.peers[person.id] = person
    room.acquire(person, ['n1'])
    name, left = room.holder('n1', agent)
    assert name == '安' and 0 < left <= 15
    assert room.holder('n1', person) is None, 'own lease is not a wait'
    assert room.holder('n2', agent) is None


def test_agent_commit_waits_then_names_the_editor():
    from backend.api.routes.project_graph import project_graph_agent_view as view
    assert view.LEASE_WAIT_SECONDS == 20.0
    source = inspect.getsource(view.commit_objects)
    assert "正在编辑节点" in source and 'asyncio.sleep(min(max(busy.remaining, 0.2), LEASE_POLL_SECONDS, left))' in source
    assert view.LEASE_POLL_SECONDS <= 0.5, 'a lease released on pointer-up ends the wait within half a second'
    assert 'raise _Leased(' in inspect.getsource(view._commit_objects)


def test_peers_are_named_by_alias_not_real_name():
    from backend.core.collaboration import socket
    source = inspect.getsource(socket)
    assert 'Peer(socket, user.id, user.username, role)' in source and 'nickname' not in source
