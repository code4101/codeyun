from backend.maintenance.storage_paths import rewrite_storage_paths, relocate_storage_references
from backend.models import DeviceFile
from sqlmodel import create_engine, Session


def test_prefix_boundaries_and_json_spelling():
    mapping = {r'F:\data\media': r'D:\data\media'}
    value = {r'f:\data\media\x': ['F:/data/media/a', r'F:\data\media-old\x',
                                 r'{"p":"F:\\data\\media\\a"}']}
    result = rewrite_storage_paths(value, mapping)
    assert result == {r'D:\data\media\x': ['D:/data/media/a', r'F:\data\media-old\x',
                                        r'{"p":"D:\\data\\media\\a"}']}
    assert rewrite_storage_paths(result, mapping) == result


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
