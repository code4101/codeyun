import json

import pytest

from backend.core.skilldep_materials.download import sha256_file
from backend.core.skilldep_materials.sites import posterlayout_resume as adapter


def test_trial_is_offline_and_reports_blocked(monkeypatch, tmp_path):
    monkeypatch.setenv('SKILLDEP_RESUME_TRIAL', '1')
    monkeypatch.setenv('SKILLDEP_RESUME_TRIAL_DIR', str(tmp_path))

    def unexpected_hub(**kwargs):
        pytest.fail('trial must not instantiate CodeHub')

    monkeypatch.setattr(adapter, 'CodeHubSkillDep', unexpected_hub)
    assert adapter.main() == 3
    receipt = json.loads((tmp_path / 'posterlayout_blocked.json').read_text(encoding='utf-8'))
    assert receipt['status'] == 'requires_authorization'
    assert receipt['source_requests'] == 0
    assert receipt['target_data_sample'] is False
    assert receipt['registered'] is False


def test_register_preserves_payload_and_verifies_readback(tmp_path):
    payload = tmp_path / 'snapshot.zip'
    payload.write_bytes(b'existing first-round snapshot')
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({
        'material_id': adapter.MATERIAL_ID,
        'files': [{'path': payload.name, 'size_bytes': payload.stat().st_size,
                   'sha256': sha256_file(payload)}],
    }), encoding='utf-8')

    class Hub:
        device_id = 'local-device'

        def __init__(self):
            self.puts = 0
            self.record = {
                'device_id': self.device_id, 'device_name': 'test', 'status': 'partial',
                'availability': 'windows_local', 'path': str(tmp_path),
                'size_bytes': payload.stat().st_size, 'manifest_path': str(manifest),
                'manifest_sha256': sha256_file(manifest), 'scope': {'items': 1},
                'source_url': 'https://github.com/PKU-ICST-MIPL/PosterLayout-CVPR2023',
            }

        def acquisitions(self, material_id):
            assert material_id == adapter.MATERIAL_ID
            return [self.record]

        def register(self, material_id, record):
            assert material_id == adapter.MATERIAL_ID
            self.puts += 1
            self.record = record

    hub = Hub()
    assert adapter.register_blocked(hub)['registered'] is True
    assert hub.puts == 1
    assert hub.record['status'] == 'partial'
    assert hub.record['scope']['items'] == 1
    assert f"{adapter.MAX_BYTES - payload.stat().st_size:,}" in hub.record['scope']['note']
    payload.write_bytes(b'tampered')
    with pytest.raises(ValueError, match='校验失败'):
        adapter.register_blocked(hub)
    assert hub.puts == 1
