import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from backend.core.messaging import wechat_social as api


def test_scene_failure_retains_original_frames_with_bounded_slots(tmp_path, monkeypatch):
    from backend.core import temp_paths
    monkeypatch.setattr(temp_paths, 'codeyun_temp_root', lambda *a: tmp_path)
    frame = SimpleNamespace(image=np.zeros((100, 200, 3), dtype=np.uint8),
        hwnd=1, title='公众号搜索', cls='WeChat', main=True)
    for tick in range(20):
        error = RuntimeError('missing result')
        error.frames = [frame] * 10
        monkeypatch.setattr(api.time, 'time', lambda: tick)
        path = api.retain_scene_failure(error, 'official-read')
        saved = json.loads(Path(path).read_text(encoding='utf-8'))
        assert len(saved['frames']) == 4 and saved['error'] == 'missing result'
    assert len(list(tmp_path.glob('slot-*'))) == 8
    assert len(list(tmp_path.rglob('*.jpg'))) == 32


def test_exception_without_scene_does_not_create_artifacts():
    assert api.retain_scene_failure(RuntimeError('native error'), 'read') is None
