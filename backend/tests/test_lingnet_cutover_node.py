from __future__ import annotations

import json

import httpx
import pytest

from backend.core.runtime import lingnet_cutover_node as node


@pytest.mark.parametrize('accepting', [False, True])
def test_stage_original_node_and_roster_and_verify_before_launch(tmp_path, monkeypatch, accepting):
    candidate = tmp_path / 'candidate'
    (candidate / 'workspace').mkdir(parents=True)
    source_token = 'test-original-node-token-' + 'a' * 32
    peer_token = 'test-original-peer-token-' + 'b' * 32
    expected_peer = {'id': 'paired-id', 'name': 'paired device', 'node_id': 'paired-node',
                     'url': 'https://peer.example.test/api/device-agent', 'token': peer_token, 'notes': 'old note'}
    origin = 'http://127.0.0.1:18772'
    requests = []
    checks = []
    client = httpx.Client

    def legacy(request):
        requests.append(request.url.path)
        assert request.headers['authorization'] == 'Bearer owner-fixture'
        if request.url.path.endswith('/node'):
            return httpx.Response(200, json={'display_name': 'original device',
                'endpoint': 'https://node.example.test/api/lingnet',
                'config': {'node_id': 'original-node', 'token': source_token, 'enabled': accepting, 'device_role': 'original role',
                           'share_files': False, 'runtime': 'codex', 'model': 'gpt-5.5', 'cwd': str(tmp_path),
                           'timeout_seconds': 90, 'role': 'secretary', 'role_notes': 'role fixture'}})
        # Health fields are not part of the pair identity.
        return httpx.Response(200, json=[{**expected_peer, 'checked_at': len(requests)}])

    monkeypatch.setattr(node.httpx, 'Client', lambda **kwargs: client(transport=httpx.MockTransport(legacy), **kwargs))

    def recovery(command, path, store, local):
        assert command == 'stage-legacy-peers'
        assert json.loads(path.read_text(encoding='utf-8')) == [expected_peer]
        assert local == 'original-node'
        store.mkdir()
        (store / node.PEER_DIRECTORY_FILE).write_bytes(b'isolated staged roster')
        return {'peers': 1, 'withIdentity': 1}

    proof = node.stage_node_handoff(candidate, origin, 'owner-fixture', 'original-node', recovery=recovery,
                                   check_holds=lambda: checks.append('held'))
    assert set(proof) == {'sha256', 'peers', 'withIdentity', 'enabled'}
    assert len(requests) == 4 and len(checks) == 3
    prepared = {'verification': {'sourceNode': 'original-node'}, 'nodeHandoff': proof}
    settings = node.node_launch_settings(candidate, prepared, verify_roster=True)
    assert settings['LINGNET2_NODE_TOKEN'] == source_token
    assert settings['LINGNET2_NODE_NAME'] == 'original device'
    assert settings['LINGNET2_NODE_DEVICE_ROLE'] == 'original role'
    assert settings['LINGNET2_PEER_PUBLIC_URL'] == 'https://node.example.test/api/lingnet'
    assert settings['LINGNET2_PEER_DIRECTORY'] == '1'
    assert settings['LINGNET2_PEER_RECEPTION_ENABLED'] == ('1' if accepting else '0')
    assert settings['LINGNET2_PEER_SHARE_ENABLED'] == '0'
    assert settings['LINGNET2_PEER_DEFAULT_RUNTIME'] == 'codex'
    assert settings['LINGNET2_PEER_DEFAULT_MODEL'] == 'gpt-5.5'
    assert settings['LINGNET2_PEER_WORKDIR'] == str(tmp_path)
    assert settings['LINGNET2_PEER_IDLE_SECONDS'] == '90'
    assert settings['LINGNET2_PEER_ROLE'] == 'secretary'
    assert settings['LINGNET2_PEER_ROLE_NOTES'] == 'role fixture'
    assert not list(candidate.glob('node-handoff-*'))
    (candidate / 'workspace' / node.PEER_DIRECTORY_FILE).write_bytes(b'changed roster')
    with pytest.raises(ValueError, match='通讯录'):
        node.node_launch_settings(candidate, prepared, verify_roster=True)
    # A roster is writable once the final cutover has opened its sole writer.
    assert node.node_launch_settings(candidate, prepared, verify_roster=False) == settings
    (candidate / node.NODE_HANDOFF_FILE).write_text('{}', encoding='utf-8')
    with pytest.raises(ValueError, match='验封摘要'):
        node.node_launch_settings(candidate, prepared, verify_roster=False)


def test_stage_rejects_roster_changes_and_leaves_no_partial_candidate(tmp_path, monkeypatch):
    candidate = tmp_path / 'candidate'
    (candidate / 'workspace').mkdir(parents=True)
    checks = 0

    def legacy(_client, path, _limit):
        nonlocal checks
        if path.endswith('/node'):
            return {'display_name': 'fixture', 'config': {'node_id': 'source', 'token': 'x' * 40, 'enabled': True}}
        checks += 1
        return [{'id': 'peer', 'node_id': 'other', 'name': str(checks), 'token': 'y' * 40,
                 'url': 'https://peer.example.test/api/lingnet'}]

    def recovery(command, path, store, local):
        store.mkdir()
        (store / node.PEER_DIRECTORY_FILE).write_bytes(b'fixture')
        return {'peers': 1, 'withIdentity': 1}

    monkeypatch.setattr(node, '_json_from_legacy', legacy)
    with pytest.raises(RuntimeError, match='配对记录'):
        node.stage_node_handoff(candidate, 'http://127.0.0.1:18772', 'owner', 'source',
                                recovery=recovery, check_holds=lambda: None)
    assert not list((candidate / 'workspace').iterdir())
    assert not (candidate / node.NODE_HANDOFF_FILE).exists()

