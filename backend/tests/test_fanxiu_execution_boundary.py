"""Process/import ownership only; never starts Kernel or executes gameplay."""
import os
import subprocess
import sys


def test_web_control_does_not_load_gameplay():
    code = '''
import sys, threading
import backend.app
from backend.api.routes.fanxiu.fanxiu import _BEHAVIOR_TREE_EXECUTOR
before = {t.ident for t in threading.enumerate()}
runner = _BEHAVIOR_TREE_EXECUTOR.resolve()
assert runner.supports_gameplay is False
from backend.core.fanxiu.data_annotation.navigation_planning import plan_scene_navigation
plan_scene_navigation([], 1, 2)
assert isinstance(runner.status(), dict)
assert {t.ident for t in threading.enumerate()} == before
assert 'backend.core.fanxiu.data_annotation.task_executor' not in sys.modules
assert 'backend.core.fanxiu.data_annotation.tasks.prayer_soul_upgrade' not in sys.modules
'''
    result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                            timeout=60, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    assert result.returncode == 0, result.stdout + result.stderr


def test_explicit_kernel_promotes_control_once(monkeypatch):
    from backend.core.fanxiu.behavior_tree import kernel_scheduler as scheduler
    from backend.core.fanxiu.data_annotation.runner import create_behavior_tree_control
    from backend.core.fanxiu.data_annotation.behavior_tree_executor import BehaviorTreeExecutor, BehaviorTreeSupport
    monkeypatch.setattr(scheduler, '_BEHAVIOR_TREE_EXECUTOR', create_behavior_tree_control())
    control = scheduler.get_behavior_tree_executor()
    assert not control.supports_gameplay
    runner = scheduler.ensure_kernel_execution_runner()
    assert isinstance(runner, BehaviorTreeExecutor)
    assert runner.supports_gameplay
    assert BehaviorTreeExecutor.status is BehaviorTreeSupport.status
    assert callable(runner._execute_prayer_daily_resource_task)
    assert scheduler.ensure_kernel_execution_runner() is runner
    assert scheduler.get_behavior_tree_executor() is runner


def test_kernel_preserves_registered_runner(monkeypatch):
    from backend.core.fanxiu.behavior_tree import kernel_scheduler as scheduler
    registered = object()
    monkeypatch.setattr(scheduler, '_BEHAVIOR_TREE_EXECUTOR', registered)
    assert scheduler.ensure_kernel_execution_runner() is registered


def test_only_audited_kernel_source_leaves_web_watch(tmp_path, monkeypatch):
    import dev
    from backend.core.fanxiu.behavior_tree import code_signature as signatures
    relative = 'backend/core/fanxiu/data_annotation/tasks/prayer_soul_upgrade.py'
    source = tmp_path / relative
    source.parent.mkdir(parents=True)
    source.write_text('version = 1')
    monkeypatch.setattr(signatures, '_REPO_ROOT', tmp_path)
    monkeypatch.setattr(signatures, '_FANXIU_SOURCE_ROOT', tmp_path / 'backend/core/fanxiu')
    monkeypatch.setattr(signatures, '_AGENT_SOURCE_ROOT', tmp_path / 'backend/core/agents')
    monkeypatch.setattr(signatures, '_AI_SOURCE_ROOT', tmp_path / 'backend/core/ai')
    old = signatures.fanxiu_behavior_tree_code_signature()
    old_dispatcher = signatures.fanxiu_scheduler_code_signature()
    source.write_text('version = 2')
    assert signatures.fanxiu_behavior_tree_code_signature() != old
    assert signatures.fanxiu_scheduler_code_signature() != old_dispatcher
    assert not dev.is_backend_watch_path(str(tmp_path), str(source))
    assert str(source) not in set(dev.iter_backend_watch_files(str(tmp_path)))
    for path in ['tasks/resource_daily_contract.py', 'tasks/prayer_daily_resource.py',
                 'behavior_tree_executor.py', 'runner.py', 'kernel_scheduler_control.py']:
        assert dev.is_backend_watch_path(str(tmp_path), str(source.parent.parent / path))

