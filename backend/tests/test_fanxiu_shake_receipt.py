"""Bounded transport acknowledgements, independent of game behavior."""
import subprocess
from backend.core.fanxiu.client import mumu_control as control


def test_timeout_preserves_unknown_without_exceeding_burst(monkeypatch):
    calls = []
    def send(command, **kwargs):
        calls.append(command)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(command, 8)
        return {}
    monkeypatch.setattr(control, '_run_mumu_manager_json', send)
    monkeypatch.setattr(control.time, 'sleep', lambda _: None)
    receipt = control.shake_mumu_device(repeats=3)
    assert len(calls) == 3
    assert receipt['status'] == 'acknowledgement_unknown'
    assert receipt['unknown_indices'] == [1]
