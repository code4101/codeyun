"""A cold health request must not load Paddle or probe the GPU."""
from backend.core.ocr import preview


def test_status_only_projects_cached_runtime_diagnostics(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('health request attempted a runtime probe')
    monkeypatch.setattr(preview, 'get_ocr_runtime_diagnostics', forbidden)
    manager = preview.PaddleOcrServiceManager()
    first = manager.get_status()
    assert first['state'] == 'cold'
    assert first['runtime']['diagnostics_pending'] is True
    manager._runtime_diagnostics = {'device': 'gpu:0', 'paddle_available': True}
    assert manager.get_status()['runtime'] == {'device': 'gpu:0', 'paddle_available': True}
