import json
from zipfile import ZipFile

import pytest
from sqlalchemy import create_engine, MetaData, Table, Column, Integer, String, select

from backend.maintenance.media_sync_retirement import create_archive, apply_image_retirement


def test_safe_restart_uses_supervisors_current_runtime_boundary(monkeypatch):
    import dev
    import runpy
    from pathlib import Path

    monkeypatch.setattr(dev, 'lingnet_busy_count', lambda: 0)
    script = Path(__file__).resolve().parents[2] / "scripts" / "runtime/restart_dev_when_lingnet_idle.py"
    module = runpy.run_path(str(script))
    assert module['lingnet_busy']() == 0


def test_archive_reads_back_original_bytes_and_rejects_overlapping_roots(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    file = source / '图片.bin'
    file.write_bytes(bytes(range(256)) * 4096)
    archive = tmp_path / 'backup.zip'
    assert create_archive(archive, [source], {'rows': [{'id': 1}]})['verified']
    with ZipFile(archive) as zipped:
        manifest = json.loads(zipped.read('manifest.json'))
        assert zipped.read(manifest[0]['member']) == file.read_bytes()
        assert json.loads(zipped.read('database.json')) == {'rows': [{'id': 1}]}
    with pytest.raises(ValueError, match='Overlapping'):
        create_archive(tmp_path / 'duplicate.zip', [source, file], {})


@pytest.mark.parametrize('changed', [False, True])
def test_database_purge_preserves_other_platforms_and_rolls_back_on_change(tmp_path, changed):
    url = 'sqlite:///' + str(tmp_path / 'db.sqlite')
    engine = create_engine(url)
    meta = MetaData()
    source = Table('private_media_sync_source_item', meta,
        Column('id', Integer, primary_key=True), Column('platform', String))
    old = Table('private_media_sync_profile', meta, Column('id', Integer, primary_key=True))
    meta.create_all(engine)
    with engine.begin() as conn:
        conn.execute(source.insert(), [{'id': 1, 'platform': 'pixiv'}, {'id': 2, 'platform': 'video'}, {'id': 3, 'platform': 'wechat'}])
        conn.execute(old.insert(), {'id': 1})
    plan = {'drop_tables': [old.name],
        'rows': {old.name: [{'id': 1}], source.name: [{'id': 1, 'platform': 'changed' if changed else 'pixiv'}]},
        'preserved_source_rows': [{'id': 2, 'platform': 'video'}, {'id': 3, 'platform': 'wechat'}]}
    if changed:
        with pytest.raises(RuntimeError, match='Data changed'):
            apply_image_retirement(url, plan)
        with engine.connect() as conn:
            assert len(conn.execute(select(source)).all()) == 3
            assert conn.execute(select(old)).scalar_one() == 1
    else:
        apply_image_retirement(url, plan)
        with engine.connect() as conn:
            assert [r.platform for r in conn.execute(select(source))] == ['video', 'wechat']
    engine.dispose()
