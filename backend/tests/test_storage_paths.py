from backend.maintenance.storage_paths import rewrite_storage_paths, relocate_storage_references
from backend.models import DeviceFile
from sqlmodel import create_engine, Session
import pytest


def test_prefix_boundaries_and_json_spelling():
    mapping = {r'F:\data\media': r'D:\data\media'}
    value = {r'f:\data\media\x': ['F:/data/media/a', r'F:\data\media-old\x',
                                 r'{"p":"F:\\data\\media\\a"}']}
    result = rewrite_storage_paths(value, mapping)
    assert result == {r'D:\data\media\x': ['D:/data/media/a', r'F:\data\media-old\x',
                                        r'{"p":"D:\\data\\media\\a"}']}
    assert rewrite_storage_paths(result, mapping) == result
    assert rewrite_storage_paths('?p=F%3A%5Cdata%5Cmedia%5Ca', mapping) == '?p=D%3A%5Cdata%5Cmedia%5Ca'
    with pytest.raises(ValueError, match='Path-keyed'):
        rewrite_storage_paths({r'F:\data\media': 1, r'D:\data\media': 2}, mapping)


def test_relocation_preserves_identity(tmp_path):
    engine = create_engine('sqlite://')
    DeviceFile.__table__.create(engine)
    with Session(engine) as session:
        session.add(DeviceFile(id=7, device_id='local', absolute_path=r'F:\data\media\a', weight=9))
        session.commit()
    mapping = {r'F:\data\media': str(tmp_path)}
    assert relocate_storage_references(engine, mapping)['rows'] == 1
    with Session(engine) as session:
        assert session.get(DeviceFile, 7).absolute_path.startswith('F:')
    relocate_storage_references(engine, mapping, apply=True, journal_path=tmp_path / 'undo.json')
    with Session(engine) as session:
        record = session.get(DeviceFile, 7)
        assert record.weight == 9
        assert record.absolute_path == str(tmp_path / 'a')
    assert relocate_storage_references(engine, mapping)['rows'] == 0


def test_identity_collision_stops_before_writes(tmp_path):
    engine = create_engine('sqlite://')
    DeviceFile.__table__.create(engine)
    with Session(engine) as session:
        session.add_all([DeviceFile(id=i, device_id='local', absolute_path=f'{drive}:\\media\\a')
                         for i, drive in [(1, 'E'), (2, 'F')]])
        session.commit()
    mapping = {r'E:\media': str(tmp_path), r'F:\media': str(tmp_path)}
    assert relocate_storage_references(engine, mapping)['identity_conflicts'] == 1
    with pytest.raises(ValueError, match='conflicting media identities'):
        relocate_storage_references(engine, mapping, apply=True, journal_path=tmp_path / 'undo.json')
    with Session(engine) as session:
        assert session.get(DeviceFile, 1).absolute_path == r'E:\media\a'
    assert not (tmp_path / 'undo.json').exists()


def test_source_reclamation_retains_working_junction(tmp_path):
    from backend.maintenance.storage_migration import _replace_source_with_junction, validate_storage_group
    source, target = tmp_path / 'data' / 'm-source', tmp_path / 'data' / 'm-target'
    source.mkdir(parents=True)
    target.mkdir()
    (source / 'content.txt').write_text('verified')
    (target / 'content.txt').write_text('verified')
    validate_storage_group({'sources': [str(source)], 'target': str(target)})
    _replace_source_with_junction(source, target, tmp_path / 'reclaim.ps1')
    assert source.is_junction()
    assert source.resolve() == target.resolve()
    assert (source / 'content.txt').read_text() == 'verified'
    assert not list(source.parent.glob('*.migrated-*'))


def test_migration_status_lock_does_not_abort_copy(tmp_path, monkeypatch):
    import json
    from sqlalchemy.exc import OperationalError
    from backend.maintenance import storage_migration as module

    class Context:
        run_id = 'lock-test'
        locked = True

        def heartbeat(self, **progress):
            if self.locked:
                raise OperationalError('UPDATE status', {}, Exception('database is locked'))
            self.progress = progress

    monkeypatch.setattr(module, 'codeyun_temp_root', lambda *args: tmp_path)
    original = Context()
    context = module._MigrationContext(original)
    context.heartbeat(stage='copy')
    assert json.loads((tmp_path / 'heartbeat-fallback.json').read_text())['stage'] == 'copy'
    original.locked = False
    context.heartbeat(stage='verify')
    assert original.progress == {'stage': 'verify'}
