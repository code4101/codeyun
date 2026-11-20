"""Legacy paths must resolve to one state owner, without starting services."""
import importlib
import pytest

@pytest.mark.parametrize('legacy,canonical', [
    ('backend.core.runtime.game_window_service', 'backend.core.runtime.game_window_service'),
    ('backend.core.runtime.proxy_traffic_audit_runtime', 'backend.core.runtime.proxy_traffic_audit_runtime'),
    ('backend.core.attendance.behavior_tree_service', 'backend.core.attendance.behavior_tree_service'),
])
def test_service_compatibility_is_module_identity(legacy, canonical):
    assert importlib.import_module(legacy) is importlib.import_module(canonical)


def test_attendance_legacy_patch_reaches_domain_provider(monkeypatch):
    from backend.core.attendance import behavior_tree_service as legacy
    from backend.core.attendance import behavior_tree_service as provider
    monkeypatch.setattr(legacy, 'get_attendance_work_root', lambda: 'isolated-root')
    assert provider.get_attendance_work_root() == 'isolated-root'
