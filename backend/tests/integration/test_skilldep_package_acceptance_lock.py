"""Real lock contention must queue acceptance without losing registry entries."""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from filelock import FileLock

from scripts.resources.skilldep_accept_netdisk_package import acceptance_registry_lock


def test_acceptor_waits_for_existing_registry_owner(tmp_path):
    started, entered = Event(), Event()

    def acceptor():
        started.set()
        with acceptance_registry_lock(tmp_path):
            entered.set()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with FileLock(str(tmp_path / "package-acceptance.lock"), timeout=0):
            future = pool.submit(acceptor)
            assert started.wait(2)
            assert not entered.wait(0.2)
            assert not future.done(), "lock contention must wait instead of failing"
        future.result(timeout=3)
    assert entered.is_set()


def test_serial_publication_preserves_entries_and_releases_after_error(tmp_path):
    registry = tmp_path / "completed.json"
    registry.write_text("{}")
    with pytest.raises(ValueError, match="publication failed"):
        with acceptance_registry_lock(tmp_path):
            raise ValueError("publication failed")

    def publish(mid):
        with acceptance_registry_lock(tmp_path):
            value = json.loads(registry.read_text())
            value[mid] = {"operation_id": mid}
            registry.write_text(json.dumps(value))

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(publish, ["original-a", "original-b", "original-c"]))
    assert set(json.loads(registry.read_text())) == {
        "original-a", "original-b", "original-c"
    }
