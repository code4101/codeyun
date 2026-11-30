from hashlib import sha256
import json

import pytest

from backend.core.runtime.lingnet2_supplier_profiles import (
    FILENAME, FORMAT, supplier_profile_settings, supplier_profiles,
)
from backend.core.runtime.lingnet_cutover import candidate_launch_settings, hold_marker


def test_registered_candidate_reloads_the_same_supplier_homes_and_model_catalog(tmp_path):
    runtime_home = tmp_path / 'native-dsh'
    runtime_home.mkdir()
    executable = tmp_path / 'dsh.js'
    executable.touch()
    runtime = {'LINGNET2_DSH_HOME': str(runtime_home), 'LINGNET2_DSH_EXECUTABLE': str(executable),
               'LINGNET2_DSH_MODEL': 'existing-model', 'LINGNET2_DSH_ENV_DEEPSEEK_API_KEY': 'existing-test-key'}
    directory = tmp_path / 'prepared'
    workspace = directory / 'workspace'
    workspace.mkdir(parents=True)
    (workspace / 'legacy-hosted-takeover.json').write_bytes(b'{}')
    (directory / 'combinations.json').write_bytes(b'{}')
    evidence = {'sourceDigest': 'a' * 64, 'source': {'dsh': {'routes': {'deepseek-test': ['old-vendor']}}}}
    profile = supplier_profiles(evidence, runtime, [{'id': 'old-vendor', 'label': '原供应'}],
                                {'dsh': {'deepseek-test': ['max']}})
    profile_file = directory / FILENAME
    profile_bytes = json.dumps(profile).encode()
    assert b'existing-test-key' not in profile_bytes
    profile_file.write_bytes(profile_bytes)
    additions, mapping = supplier_profile_settings(profile, runtime, directory, create=True)
    prefix = 'LINGNET2_DSH_SUPPLIER_' + mapping['dsh']['old-vendor'].upper()
    assert additions[prefix + '_LEGACY_RESOURCE'] == 'old-vendor'
    assert additions[prefix + '_MODEL'] == 'deepseek-test'
    assert json.loads(additions[prefix + '_MODEL_EFFORTS']) == {'deepseek-test': ['max']}
    assert prefix + '_ENV_DEEPSEEK_API_KEY' not in additions
    assert 'LINGNET2_DSH_MODEL' not in additions

    seal = {
        'format': 'codeyun-lingnet-cutover-prepared-v1', 'holds': {'legacy': '1' * 32, 'native': '2' * 32},
        'instances': {'legacy': '3' * 32, 'native': '4' * 32}, 'legacyCopyId': '5' * 32,
        'nativeBackupSha256': '6' * 64, 'candidateManifestSha256': sha256(b'{}').hexdigest(),
        'combinationSha256': sha256(b'{}').hexdigest(), 'supplierProfilesSha256': sha256(profile_bytes).hexdigest(),
        'verification': {'verified': True, 'issuer': 'codeyun', 'goals': {'count': 0},
                         'existingNativeBackupSha256': '6' * 64, 'completeDirectory': True,
                         'stoppedDeliveryMatches': True, 'stoppedSourceMatches': True, 'stoppedPrivateScopeComplete': True,
                         'sourceNode': 'supplier-test', 'stoppedTerminalOutboxMatches': True,
                         'terminalOutbox': {'node': 'supplier-test', 'copyId': '5' * 32, 'sha256': 'a' * 64,
                                            'items': 0, 'waitingReview': 0}},
    }
    seal_bytes = json.dumps(seal).encode()
    (directory / 'prepared.json').write_bytes(seal_bytes)
    selection = {'format': 'codeyun-lingnet-cutover-selection-v1', 'state': 'standby', 'prepared': str(directory),
                 'preparedSha256': sha256(seal_bytes).hexdigest(), 'workspace': '7' * 64, 'candidateHoldId': '8' * 32}
    selection_file = tmp_path / 'lingnet2' / 'takeover.json'
    selection_file.parent.mkdir()
    selection_file.write_text(json.dumps(selection), encoding='utf-8')
    hold_marker('candidate', tmp_path).write_text(selection['candidateHoldId'], encoding='ascii')
    assert candidate_launch_settings(tmp_path, runtime) == (
        workspace, {**additions, 'LINGNET2_MANAGED_SUPPLIERS': '1',
                    'LINGNET2_MANAGED_SUPPLIER_HOME': str(directory / 'supplier-home'),
                    'LINGNET2_COMBINATION_FILE': str(directory / 'combinations.json')},
    )
    with pytest.raises(ValueError, match='授权目录与验封'):
        candidate_launch_settings(tmp_path, {**runtime, 'LINGNET2_DSH_HOME': str(tmp_path)})
    profile_file.write_bytes(profile_bytes + b'\n')
    with pytest.raises(ValueError, match='供应候选与已验封'):
        candidate_launch_settings(tmp_path, runtime)


def test_primary_supplier_keeps_the_first_generation_label(monkeypatch, tmp_path):
    codex_home = tmp_path / 'native-codex'
    codex_home.mkdir()
    executable = tmp_path / 'codex.js'
    executable.touch()
    runtime = {'LINGNET2_CODEX_HOME': str(codex_home), 'LINGNET2_CODEX_EXECUTABLE': str(executable),
               'LINGNET2_CODEX_MODEL': 'gpt-6.2-astra'}
    monkeypatch.setattr('backend.core.runtime.lingnet2_supplier_profiles.same_codex_account', lambda *_: True)
    plan = {'format': FORMAT, 'sourceDigest': 'a' * 64, 'harnesses': {'codex': {
        'home': str(codex_home), 'executable': str(executable), 'profiles': [{
            'id': 'default', 'resource': 'account:codex', 'label': 'ChatGPT 账号',
            'models': ['gpt-6.2-astra'], 'efforts': {}}]}}}
    additions, mapping = supplier_profile_settings(plan, runtime, tmp_path / 'prepared', create=True)
    assert mapping['codex'] == {'account:codex': 'default'}
    assert additions['LINGNET2_CODEX_LABEL'] == 'ChatGPT 账号'
