"""后台调度异常恢复：保留重试上下文，避免重建造成日志输出累加。"""
from types import SimpleNamespace
from backend.core.jobs import scheduler


def test_unhandled_errors_keep_runner_and_back_off(tmp_path, monkeypatch):
    host = scheduler.BackgroundTaskRunner()
    host.lock_path = tmp_path / 'scheduler.lock'
    outcomes = [RuntimeError('same failure')] * 8 + [scheduler.Status.SUCCESS, RuntimeError('again')]
    waits, builds, closes = [], [], []

    class StopEvent:
        stopped = False

        def is_set(self):
            return self.stopped

        def wait(self, seconds):
            waits.append(seconds)
            if not outcomes:
                self.stopped = True
            return self.stopped

    host._stop_event = StopEvent()
    memory = {'retry_attempts': 0}

    def run_once():
        memory['retry_attempts'] += 1
        result = outcomes.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    tree = SimpleNamespace(run_once=run_once, close=lambda: closes.append(True))
    def build():
        builds.append(True)
        return tree
    monkeypatch.setattr(host, 'build_runner', build)
    host._run_thread()
    assert waits == [5, 10, 20, 40, 80, 160, 300, 300, 1, 5]
    assert len(builds) == 1
    assert memory['retry_attempts'] == 10
    assert closes == [True]
    assert host._runner is None
    assert host._last_error == 'again'
