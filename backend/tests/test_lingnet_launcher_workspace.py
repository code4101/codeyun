from hashlib import sha256
import json

import pytest

from scripts.runtime.run_lingnet import apply_workspace_identity, workspace_directory


def test_registered_workspace_survives_data_directory_rename(tmp_path):
    data = tmp_path / 'installation'
    active = data / 'prepared' / 'workspace'
    active.mkdir(parents=True)
    (active / 'native.sqlite').touch()
    (data / 'workspace').mkdir()
    (data / 'takeover.json').touch()
    with pytest.raises(ValueError):
        workspace_directory(data, {})
    selected = {'LINGNET_DATA_DIR': 'prepared/workspace'}
    assert workspace_directory(data, selected).samefile(active)
    renamed = data.rename(tmp_path / 'renamed')
    assert workspace_directory(renamed, selected).samefile(renamed / 'prepared/workspace')
    assert workspace_directory(tmp_path / 'new-installation', {}) == tmp_path / 'new-installation/workspace'


def test_sealed_workspace_keeps_its_registered_host_and_node(tmp_path):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    (workspace / 'legacy-hosted-takeover.json').touch()
    identity = tmp_path / 'node.json'
    raw = json.dumps({'identity': {'nodeId': 'demo', 'token': 'fixture'}}).encode()
    identity.write_bytes(raw)
    with pytest.raises(ValueError):
        apply_workspace_identity(tmp_path, workspace, {})
    installed = {'LINGNET_LEGACY_HOSTED_TAKEOVER': '1', 'LINGNET_ACL_REHEARSAL_ISSUER': 'codeyun',
                 'LINGNET_LEGACY_TERMINAL_HANDOFF': '1', 'LINGNET_NODE_ID': 'demo',
                 'LINGNET_NODE_IDENTITY_FILE': identity.name, 'LINGNET_NODE_IDENTITY_SHA256': sha256(raw).hexdigest()}
    env = installed.copy()
    apply_workspace_identity(tmp_path, workspace, env)
    assert env['LINGNET_NODE_TOKEN'] == 'fixture'
    assert env['LINGNET_LEGACY_HOSTED_TAKEOVER'] == env['LINGNET_LEGACY_TERMINAL_HANDOFF'] == '1'
    with pytest.raises(ValueError):
        apply_workspace_identity(tmp_path, workspace, {**installed, 'LINGNET_NODE_ID': 'other'})
    identity.write_bytes(raw + b' ')
    with pytest.raises(ValueError):
        apply_workspace_identity(tmp_path, workspace, installed.copy())
