import json

from backend.core.skilldep_materials.ledger import SiteLedger, atomic_write_bytes, remote_id_from_url


def test_remote_id_from_url():
    assert remote_id_from_url('https://www.digitaling.com/projects/123456.html') == '123456'
    assert remote_id_from_url('https://x.com/a/b.pdf?v=1') == 'a/b.pdf?v=1'


def test_items_lifecycle_and_reuse(tmp_path):
    led = SiteLedger('digitaling.com', state_dir=tmp_path / '_state')
    assert led.db_path == tmp_path / '_state' / 'digitaling.com.sqlite'
    led.upsert_discovered(['1', ('2', 'https://digitaling.com/2'), '3'], material_id='sd-a')
    assert [r['remote_id'] for r in led.pending()] == ['1', '2', '3']
    f = atomic_write_bytes(tmp_path / 'a' / 'one.bin', b'x')
    assert not (tmp_path / 'a' / 'one.bin.part').exists()
    led.mark_done('1', f, 'h1', material_id='sd-a')
    led.mark_error('2', 'boom')
    led.upsert_discovered(['1', '2'], material_id='sd-b')  # no reset
    assert led.get('1')['status'] == 'done' and led.get('2')['status'] == 'error'
    assert {r['remote_id'] for r in led.pending()} == {'2', '3'}
    assert len(led.pending(limit=1)) == 1
    assert led.is_done('1') and led.reusable_path('1') == f
    assert led.get('1')['material_id'] == 'sd-a'
    f.unlink()
    assert not led.is_done('1')
    assert '1' in {r['remote_id'] for r in led.pending()}


def test_source_state(tmp_path):
    led = SiteLedger('digitaling.com', state_dir=tmp_path)
    assert led.source_state('list:cases') is None
    led.save_source_state('list:cases', page=3, total_pages=10)
    s = led.source_state('list:cases')
    assert (s['page'], s['total_pages'], s['analyzed']) == (3, 10, 0) and s['last_analyzed_at']
    led.save_source_state('list:cases', page=10)
    assert led.source_state('list:cases')['analyzed'] == 1


def test_import_existing(tmp_path):
    pkg = tmp_path / 'pkg_sd-1'
    (pkg / 'evidence').mkdir(parents=True)
    (pkg / 'data' / 'files').mkdir(parents=True)
    (pkg / 'data' / 'files' / 'a.pdf').write_bytes(b'a')
    (pkg / 'data' / 'moved.pdf').write_bytes(b'bb')
    import hashlib
    sha_b = hashlib.sha256(b'bb').hexdigest()
    (pkg / 'evidence' / 'download-manifest.json').write_text(json.dumps({
        'material_id': 'sd-1',
        'files': [
            {'url': 'https://www.digitaling.com/f/1001.pdf', 'path': 'files/a.pdf', 'sha256': 'x'},
            {'url': 'https://digitaling.com/f/1002', 'path': 'files/gone.pdf', 'size_bytes': 2, 'sha256': sha_b},
            {'url': 'https://digitaling.com/f/1003', 'path': 'files/lost.pdf', 'sha256': 'none'},
            {'url': 'https://other.org/f/9', 'path': 'files/a.pdf'},
        ],
    }), encoding='utf-8')
    led = SiteLedger('digitaling.com', state_dir=tmp_path / '_state')
    stats = led.import_existing(pkg)
    assert stats == {'imported': 2, 'skipped_other_site': 1, 'missing': 1}
    assert led.reusable_path('1001') == pkg / 'data' / 'files' / 'a.pdf'
    assert led.reusable_path('1002') == pkg / 'data' / 'moved.pdf'
    assert led.get('1001')['material_id'] == 'sd-1'
    assert led.get('1003') is None
