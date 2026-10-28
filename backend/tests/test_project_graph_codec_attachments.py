"""Stage 3: PRG attachments externalized to the shared attachment store and back."""
import base64
import hashlib
import io
import zipfile

import msgpack
import pytest
from fastapi import HTTPException

from backend.core.project_graph import attachments
from backend.core.project_graph.codec import export_prg, import_prg

A = '11111111-1111-4111-8111-111111111111'
PNG = b'\x89PNG' + bytes(range(256)) * 4


def prg(extra=None):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        archive.writestr('stage.msgpack', msgpack.packb([{'_': 'TextNode', 'uuid': A, 'text': 'A', 'details': []}], use_bin_type=True))
        archive.writestr('metadata.msgpack', msgpack.packb({'version': 18}, use_bin_type=True))
        archive.writestr('attachments/22222222-2222-4222-8222-222222222222.png', PNG)
        archive.writestr('future/extension.bin', b'keep-me')
        for name, value in (extra or {}).items():
            archive.writestr(name, value)
    return out.getvalue()


def members(content):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


@pytest.fixture
def store(tmp_path, monkeypatch):
    folder = tmp_path / 'attachments'
    folder.mkdir()
    monkeypatch.setattr(attachments, 'get_attachments_dir', lambda: folder)
    monkeypatch.setattr(attachments, 'index_attachment_file_resource', lambda session, path, mime_type=None: None)
    return folder


KEY = '@attachment:22222222-2222-4222-8222-222222222222.png'


def test_externalized_import_keeps_only_a_reference_and_exports_identical_bytes(store):
    content = prg()
    objects = import_prg(content, externalize=True)
    digest = hashlib.sha256(PNG).hexdigest()
    assert objects[KEY] == {'$attachment': digest[:32] + '.png', 'sha256': digest, 'size': len(PNG), 'mime': 'image/png'}
    assert (store / (digest[:32] + '.png')).read_bytes() == PNG
    exported = members(export_prg(content, objects))
    assert exported['attachments/22222222-2222-4222-8222-222222222222.png'] == PNG
    assert exported['future/extension.bin'] == b'keep-me', 'template-only members survive'
    # Round trip: externalized and inline imports describe the same graph.
    assert import_prg(export_prg(content, objects), externalize=True) == objects
    inline = import_prg(content)
    assert base64.b64decode(inline[KEY]['value']) == PNG
    assert {k: v for k, v in inline.items() if k != KEY} == {k: v for k, v in objects.items() if k != KEY}


def test_legacy_inline_base64_still_exports_and_mixed_objects_work(store):
    content = prg()
    inline = import_prg(content)
    assert members(export_prg(content, inline))['attachments/22222222-2222-4222-8222-222222222222.png'] == PNG
    mixed = {**import_prg(content, externalize=True), '@attachment:old.png': {'value': base64.b64encode(b'old').decode()}}
    out = members(export_prg(content, mixed))
    assert out['attachments/old.png'] == b'old' and out['attachments/22222222-2222-4222-8222-222222222222.png'] == PNG


def test_missing_or_tampered_external_attachment_refuses_export(store):
    content = prg()
    objects = import_prg(content, externalize=True)
    (store / objects[KEY]['$attachment']).write_bytes(b'tampered')
    with pytest.raises(HTTPException) as tampered:
        export_prg(content, objects)
    assert tampered.value.status_code == 422
    (store / objects[KEY]['$attachment']).unlink()
    with pytest.raises(HTTPException) as missing:
        export_prg(content, objects)
    assert missing.value.status_code == 422
