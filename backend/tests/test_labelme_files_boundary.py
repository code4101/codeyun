"""Labelme file semantics exercised only in isolated temporary datasets."""
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from backend.core.resources import labelme_files as core


def prepare(tmp_path, **kwargs):
    tmp_path.mkdir(parents=True, exist_ok=True)
    image = tmp_path / 'source.jpg'
    image.write_bytes(b'synthetic image')
    request = core.LabelmeRenameRequest(absolute_path=str(image), target_relative_path='renamed', **kwargs)
    return image, request


@pytest.mark.parametrize('relative', ['', '../escape.jpg', 'a/../../escape.jpg', '/absolute.jpg', 'folder/', 'other.png'])
def test_invalid_target_leaves_source_untouched(tmp_path, relative):
    source, req = prepare(tmp_path / 'input')
    req.target_relative_path = relative
    with pytest.raises(HTTPException) as error:
        core.rename_labelme_annotation_pair(req)
    assert error.value.status_code == 400
    assert source.read_bytes() == b'synthetic image'
    assert list(source.parent.iterdir()) == [source]


@pytest.mark.parametrize('text', ['invalid-json', '[]'])
def test_invalid_annotation_is_rejected_before_image_move(tmp_path, text):
    source, req = prepare(tmp_path)
    source.with_suffix('.json').write_text(text, encoding='utf-8')
    with pytest.raises(HTTPException) as error:
        core.rename_labelme_annotation_pair(req)
    assert error.value.status_code == 400
    assert source.exists() and not (tmp_path / 'renamed.jpg').exists()


def test_same_name_updates_json_without_moving_image(tmp_path, monkeypatch):
    source, req = prepare(tmp_path)
    req.target_relative_path = source.name
    annotation = source.with_suffix('.json')
    annotation.write_text(json.dumps({'imagePath': 'wrong', 'shapes': [1], 'custom': 'kept'}), encoding='utf-8')
    monkeypatch.setattr(core.os, 'replace', lambda *a: pytest.fail('same path must not move'))
    result = core.rename_labelme_annotation_pair(req)
    assert not result['json_moved'] and result['json_updated'] and not result['overwritten']
    assert json.loads(annotation.read_text(encoding='utf-8')) == {'imagePath': source.name, 'shapes': [1], 'custom': 'kept'}
    assert source.exists()


def test_no_annotation_uses_source_directory_and_extension(tmp_path):
    source, req = prepare(tmp_path)
    result = core.rename_labelme_annotation_pair(req)
    target = tmp_path / 'renamed.jpg'
    assert target.read_bytes() == b'synthetic image' and not source.exists()
    assert result['target_relative_path'] == target.name
    assert not result['json_moved'] and not result['json_updated']
    assert result['target_json_absolute_path'] == ''


@pytest.mark.parametrize('failure,status', [(PermissionError('synthetic locked'),403), (OSError('synthetic io'),500)])
def test_image_move_failure_preserves_input_and_next_call_recovers(tmp_path, monkeypatch, failure, status):
    source, req = prepare(tmp_path)
    original = core.os.replace
    def fail(*a): raise failure
    monkeypatch.setattr(core.os, 'replace', fail)
    with pytest.raises(HTTPException) as error:
        core.rename_labelme_annotation_pair(req)
    assert error.value.status_code == status and source.exists()
    monkeypatch.setattr(core.os, 'replace', original)
    assert core.rename_labelme_annotation_pair(req)['ok']


def test_json_write_failure_retains_original_partial_change_semantics(tmp_path, monkeypatch):
    source, req = prepare(tmp_path)
    old_json = source.with_suffix('.json')
    old_json.write_text('{"imagePath":"source.jpg","shapes":[]}', encoding='utf-8')
    target_json = tmp_path / 'renamed.json'
    original = Path.write_text
    def fail_target(path, *args, **kwargs):
        if path == target_json: raise OSError('synthetic annotation write failure')
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'write_text', fail_target)
    with pytest.raises(HTTPException) as error:
        core.rename_labelme_annotation_pair(req)
    assert error.value.status_code == 500
    assert not source.exists() and (tmp_path / 'renamed.jpg').exists()
    assert old_json.exists() and not target_json.exists()
    # A separate request remains usable; the old operation promises no rollback.
    monkeypatch.setattr(Path, 'write_text', original)
    follow = core.LabelmeRenameRequest(absolute_path=str(tmp_path/'renamed.jpg'), target_relative_path='next.jpg')
    assert core.rename_labelme_annotation_pair(follow)['ok']
    assert old_json.exists()
