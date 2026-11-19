"""Scoped OCR preview contracts using temporary paths and an inference substitute."""
from pathlib import Path
import os
import subprocess
import sys

import pytest
from fastapi import HTTPException

from backend.core.ocr import file_preview as core
from backend.core.resources import filesystem_paths


@pytest.fixture
def source(tmp_path):
    root = tmp_path / "input"
    root.mkdir()
    image = root / "synthetic.png"
    image.write_bytes(b"synthetic OCR input: inference is replaced")
    return root, image


@pytest.fixture
def inference(monkeypatch):
    calls = []
    document = {"shapes": [{"label": "测试", "points": [[1, 2], [3, 4]]}], "flags": {"retained": True}}

    def predict(path, **kwargs):
        calls.append((path, kwargs))
        return {"engine": "synthetic-paddle", "shape_type": kwargs["shape_type"],
                "shape_count": 1, "document": document}

    monkeypatch.setattr(core, "run_paddle_ocr_preview", predict)
    return calls, document, predict


@pytest.mark.parametrize("options", [None, {}, {"text_rec_score_thresh": 0.7, "custom": "preserved"}])
@pytest.mark.parametrize("shape_type", ["polygon", "rectangle"])
def test_preview_preserves_parameters_and_document(source, inference, options, shape_type):
    _, image = source
    calls, document, _ = inference
    before = image.read_bytes()
    result = core.preview_file_ocr(absolute_path=str(image), shape_type=shape_type, options=options)
    expected_options = {"shape_type": shape_type}
    if options:
        expected_options["options"] = options
    assert calls == [(image, expected_options)]
    if options:
        assert calls[0][1]["options"] is options
    assert result == {"ok": True, "root": None, "path": str(image), "absolute_path": str(image),
                      "engine": "synthetic-paddle", "shape_type": shape_type, "shape_count": 1,
                      "document": document}
    assert result["document"] is document
    assert image.read_bytes() == before
    assert list(image.parent.iterdir()) == [image]


def test_scoped_identity_and_root_escape(source, inference, monkeypatch):
    root, image = source
    calls, _, _ = inference
    monkeypatch.setattr(filesystem_paths, "list_available_roots", lambda: [{"key": "synthetic", "path": str(root)}])
    result = core.preview_file_ocr("synthetic", "./synthetic.png")
    assert result["root"] == "synthetic" and result["path"] == "synthetic.png"
    assert result["absolute_path"] == str(image)
    with pytest.raises(HTTPException) as error:
        core.preview_file_ocr("synthetic", "../outside.png")
    assert error.value.status_code == 400
    assert error.value.detail == "Path escapes the allowed root"
    assert len(calls) == 1


@pytest.mark.parametrize("case,status,detail", [
    ("missing", 404, "Path not found"),
    ("directory", 400, "Path is not a file"),
    ("relative", 400, "absolute_path must be absolute"),
])
def test_invalid_paths_never_invoke_engine(source, inference, case, status, detail):
    root, _ = source
    calls, _, _ = inference
    path = {"missing": str(root / "missing.png"), "directory": str(root), "relative": "relative.png"}[case]
    with pytest.raises(HTTPException) as error:
        core.preview_file_ocr(absolute_path=path)
    assert error.value.status_code == status and error.value.detail == detail
    assert not calls


def test_runtime_failure_preserves_input_and_recovers(source, inference, monkeypatch):
    _, image = source
    calls, _, predict = inference
    before = image.read_bytes()
    cause = core.OcrPreviewError("synthetic OCR busy")

    def fail(*args, **kwargs):
        raise cause

    monkeypatch.setattr(core, "run_paddle_ocr_preview", fail)
    with pytest.raises(HTTPException) as error:
        core.preview_file_ocr(absolute_path=str(image))
    assert error.value.status_code == 503 and error.value.detail == str(cause)
    assert error.value.__cause__ is cause
    assert image.read_bytes() == before
    monkeypatch.setattr(core, "run_paddle_ocr_preview", predict)
    assert core.preview_file_ocr(absolute_path=str(image))["ok"] is True
    assert len(calls) == 1


def test_unrelated_engine_failure_is_not_reclassified(source, inference, monkeypatch):
    _, image = source
    failure = ValueError("synthetic programmer error")

    def fail(*args, **kwargs):
        raise failure

    monkeypatch.setattr(core, "run_paddle_ocr_preview", fail)
    with pytest.raises(ValueError) as error:
        core.preview_file_ocr(absolute_path=str(image))
    assert error.value is failure


def test_fresh_import_does_not_load_http_models_or_start_runtime(tmp_path):
    script = '''
import importlib.abc,sys,threading,subprocess
from unittest.mock import patch
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  forbidden=('backend.api','paddle','paddleocr','paddlex')
  if any(fullname==name or fullname.startswith(name+'.') for name in forbidden):
   raise AssertionError('unexpected import: '+fullname)
sys.meta_path.insert(0,Guard())
with patch.object(threading.Thread,'start',side_effect=AssertionError('thread')),patch.object(subprocess,'Popen',side_effect=AssertionError('process')):
 from backend.core.ocr.file_preview import preview_file_ocr
 from backend.core.ocr import preview
 assert callable(preview_file_ocr)
 assert preview.ocr_service_manager._cleanup_thread is None
 assert preview.ocr_service_manager._total_instances==0
'''
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "CODEYUN_DATA_DIR": str(tmp_path / "data"),
             "CODEYUN_MACHINE_STATE_DIR": str(tmp_path / "machine"),
             "CODEYUN_ENV": "test", "CODEYUN_LOAD_DOTENV": "0"},
        capture_output=True, text=True, timeout=40,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stdout + result.stderr
