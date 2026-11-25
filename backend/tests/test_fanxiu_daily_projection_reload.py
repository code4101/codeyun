"""Pure projection generation/ownership contracts; no Kernel or game actions."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
import pytest
from backend.core.fanxiu.activity import daily_activity_report as api
from backend.core.fanxiu.activity.daily_activity_report import build_daily_activity_report as imported_report
from backend.core.services.local_functions import LocalFunctions

SOURCE = "backend/core/fanxiu/activity/daily_activity_projection.py"

@pytest.fixture
def projection(tmp_path, monkeypatch):
    path = tmp_path / SOURCE
    path.parent.mkdir(parents=True)
    original = (Path(__file__).resolve().parents[2] / SOURCE).read_text(encoding="utf-8")
    path.write_text(original, encoding="utf-8")
    loader = LocalFunctions(SOURCE, {name: getattr(api, name) for name in api._projection.contracts}, root=tmp_path)
    loader.snapshot()
    monkeypatch.setattr(api, "_projection", loader)
    return loader, path, original


def test_alias_failure_and_recovery(projection):
    loader, path, original = projection
    old = imported_report({}, {})
    changed = original.replace('每日发现计划未就绪', '新版未就绪')
    path.write_text(changed, encoding="utf-8")
    assert imported_report({}, {})["reason"] == "新版未就绪"
    path.write_text('invalid !!!', encoding="utf-8")
    assert imported_report({}, {})["reason"] == "新版未就绪"
    assert loader.describe()["state"] == "rejected"
    path.write_text(changed.replace('business_date: date | None = None,', 'business_date: date | None = None, extra=None,'), encoding="utf-8")
    assert imported_report({}, {})["reason"] == "新版未就绪"
    assert "contract" in loader.describe()["error"]
    path.write_text(original, encoding="utf-8")
    assert imported_report({}, {}) == old


def test_inflight_generation_and_no_execution_replay(projection):
    loader, path, original = projection
    entered, release = threading.Event(), threading.Event()
    calls = []
    class Plan(dict):
        def get(self, key, default=None):
            if key == "status":
                calls.append(key)
                entered.set()
                assert release.wait(5)
            return super().get(key, default)
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(imported_report, Plan(), {})
        try:
            assert entered.wait(3)
            path.write_text(original.replace('每日发现计划未就绪', '新版未就绪'), encoding="utf-8")
            assert imported_report({}, {})["reason"] == "新版未就绪"
        finally:
            release.set()
        assert pending.result()["reason"] == "每日发现计划未就绪"
    assert calls == ["status"]
    class Broken(dict):
        def get(self, key, default=None):
            calls.append(key)
            raise RuntimeError("input failure")
    before = len(calls)
    with pytest.raises(RuntimeError, match="input failure"):
        imported_report(Broken(), {})
    assert len(calls) == before + 1


def test_projection_only_excluded_from_process_fingerprints(tmp_path, monkeypatch):
    import dev
    from backend.core.fanxiu.behavior_tree import code_signature as signatures
    for attr, relative in (("_REPO_ROOT", ""), ("_FANXIU_SOURCE_ROOT", "backend/core/fanxiu"),
                           ("_AGENT_SOURCE_ROOT", "backend/core/agents"), ("_AI_SOURCE_ROOT", "backend/core/ai"),
                           ("_OCR_SOURCE_ROOT", "backend/core/ocr"), ("_OCR_SERVICE", "backend/core/runtime/ocr_service.py")):
        monkeypatch.setattr(signatures, attr, tmp_path / relative)
    source = tmp_path / SOURCE
    source.parent.mkdir(parents=True)
    source.write_text("version = 1")
    hashes = lambda: (signatures.fanxiu_behavior_tree_code_signature(), signatures.fanxiu_scheduler_code_signature())
    old = hashes()
    source.write_text("version = 2")
    assert hashes() == old
    assert not dev.is_backend_watch_path(str(tmp_path), str(source))
    facade = source.with_name("daily_activity_report.py")
    facade.write_text("version = 1")
    assert hashes() != old
    assert dev.is_backend_watch_path(str(tmp_path), str(facade))
