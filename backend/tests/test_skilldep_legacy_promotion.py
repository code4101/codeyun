import json
import pytest
from backend.core.skilldep_materials import finalize as f
from backend.core.skilldep_materials.md_package import finalization_record


def legacy(tmp_path, monkeypatch):
    monkeypatch.setattr(f, 'ensure_not_accepted', lambda *a: None)
    (tmp_path / 'originals/docs').mkdir(parents=True)
    (tmp_path / 'originals/docs/a.pdf').write_bytes(b'%PDF-preserved')
    f.finalize_in_place(tmp_path, 'sd-test', write={'provenance.json': b'{}'},
        records={}, scope={}, status='finalized',
        source={}, native={'originals/docs/a.pdf': 'pdf'})


def test_promote_legacy_bytes_structure_and_registration(tmp_path, monkeypatch):
    legacy(tmp_path, monkeypatch)
    before = (tmp_path / 'manifest.json').read_bytes()
    with pytest.raises(ValueError, match='data/'):
        finalization_record(tmp_path, {}, '')
    out = f.promote_legacy_originals(tmp_path)
    assert out['status'] == 'verified' and out['promoted_files'] == 1
    assert (tmp_path / 'data/docs/a.pdf').read_bytes() == b'%PDF-preserved'
    assert not (tmp_path / 'originals').exists()
    assert next((tmp_path / 'manifest-history').iterdir()).read_bytes() == before
    assert finalization_record(tmp_path, {}, '')['status'] == 'finalized'


def test_promotion_rolls_back_failed_postcheck(tmp_path, monkeypatch):
    legacy(tmp_path, monkeypatch)
    before = (tmp_path / 'manifest.json').read_bytes()
    verify = f.verify_package
    monkeypatch.setattr(f, 'verify_package', lambda p: {'status': 'corrupt'}
                        if (p / 'data').exists() else verify(p))
    with pytest.raises(ValueError, match='Promoted'):
        f.promote_legacy_originals(tmp_path)
    assert (tmp_path / 'originals/docs/a.pdf').read_bytes() == b'%PDF-preserved'
    assert (tmp_path / 'manifest.json').read_bytes() == before
