from __future__ import annotations

import struct
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core.access.auth import get_current_user_from_token
from backend.models import User
from backend.standard.pbz import memory
from backend.standard.pbz import service as service_module
from backend.standard.pbz.memory import (
    HEALTH_BASE_OFFSET,
    HEALTH_CURRENT_OFFSET,
    HEALTH_MAX_BASE_OFFSET,
    HEALTH_MAX_CURRENT_OFFSET,
    HEALTH_MAX_LV1_SLOT,
    LEVEL_SLOT,
    SHIELD_SLOT,
    SHIELD_MAX_SLOT,
    ATTACK_SLOT,
    ATTACK_LV1_SLOT,
    ATTR_BASE_DELTA,
    ATTR_CURRENT_DELTA,
    SNAPSHOT_SIZE,
    compute_regen_health,
    parse_object,
)
from backend.standard.pbz.router import router
from backend.standard.pbz.service import PbzService

BASE_ADDRESS = 0x100000800


def _make_object(*, health: float = 60.0, health_max: float = 200.0, level: float = 12.0,
                 attack: float = 55.0, vtable: int = 0x140123456) -> bytes:
    raw = bytearray(SNAPSHOT_SIZE)
    struct.pack_into("<Q", raw, 0x00, vtable)
    struct.pack_into("<Q", raw, 0x10, 0x7FF4DDFA36E8)
    struct.pack_into("<Q", raw, 0x20, 0x0)
    struct.pack_into("<f", raw, LEVEL_SLOT + ATTR_BASE_DELTA, level)
    struct.pack_into("<f", raw, LEVEL_SLOT + ATTR_CURRENT_DELTA, level)
    struct.pack_into("<f", raw, HEALTH_BASE_OFFSET, health_max)
    struct.pack_into("<f", raw, HEALTH_CURRENT_OFFSET, health)
    struct.pack_into("<f", raw, HEALTH_MAX_BASE_OFFSET, health_max)
    struct.pack_into("<f", raw, HEALTH_MAX_CURRENT_OFFSET, health_max)
    struct.pack_into("<f", raw, HEALTH_MAX_LV1_SLOT + ATTR_BASE_DELTA, health_max / 2)
    struct.pack_into("<f", raw, HEALTH_MAX_LV1_SLOT + ATTR_CURRENT_DELTA, health_max / 2)
    struct.pack_into("<f", raw, SHIELD_SLOT + ATTR_BASE_DELTA, 30.0)
    struct.pack_into("<f", raw, SHIELD_SLOT + ATTR_CURRENT_DELTA, 12.0)
    struct.pack_into("<f", raw, SHIELD_MAX_SLOT + ATTR_BASE_DELTA, 30.0)
    struct.pack_into("<f", raw, SHIELD_MAX_SLOT + ATTR_CURRENT_DELTA, 30.0)
    struct.pack_into("<f", raw, ATTACK_SLOT + ATTR_BASE_DELTA, attack)
    struct.pack_into("<f", raw, ATTACK_SLOT + ATTR_CURRENT_DELTA, attack)
    struct.pack_into("<f", raw, ATTACK_LV1_SLOT + ATTR_BASE_DELTA, 10.0)
    struct.pack_into("<f", raw, ATTACK_LV1_SLOT + ATTR_CURRENT_DELTA, 10.0)
    return bytes(raw)


def test_parse_object_validates_header_and_reads_current_values() -> None:
    parsed = parse_object(BASE_ADDRESS, _make_object())

    assert parsed is not None
    state, snapshot = parsed
    assert state.health == 60.0
    assert state.health_max == 200.0
    assert snapshot["address"] == hex(BASE_ADDRESS)
    assert snapshot["level"] == 12.0
    assert snapshot["shield"] == 12.0
    assert snapshot["attack"] == 55.0
    assert parse_object(BASE_ADDRESS, _make_object(vtable=0x1234)) is None


def test_scan_block_finds_aligned_objects_only() -> None:
    buffer = bytearray(0x2000)
    buffer[0x800:0x900] = _make_object()
    buffer[0x1000:0x1100] = _make_object(vtable=0x1234)

    found = memory._scan_block(0x100000000, bytes(buffer))

    assert found == [0x100000800]


def test_compute_regen_health_adds_one_percent_and_clamps() -> None:
    assert compute_regen_health(100.0, 200.0, 1.0) == 102.0
    assert compute_regen_health(199.5, 200.0, 1.0) == 200.0
    assert compute_regen_health(200.0, 200.0, 1.0) == 200.0
    assert compute_regen_health(250.0, 200.0, 1.0) == 250.0
    assert compute_regen_health(50.0, 0.0, 1.0) == 50.0


class _FakeMemory:
    writable = True

    def __init__(self, data: bytearray) -> None:
        self.data = data

    def __call__(self, pid: int, *, writable: bool = True) -> "_FakeMemory":
        # set_regen/worker call ProcessMemory(pid, writable=...) directly.
        return _FakeMemory(self.data)

    def __enter__(self) -> "_FakeMemory":
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def close(self) -> None:
        return None

    def read(self, address: int, size: int) -> bytes | None:
        if address != BASE_ADDRESS or size > SNAPSHOT_SIZE:
            return None
        return bytes(self.data[:SNAPSHOT_SIZE])

    def write(self, address: int, data: bytes) -> bool:
        offset = address - BASE_ADDRESS
        if offset < 0 or offset + len(data) > SNAPSHOT_SIZE:
            return False
        self.data[offset:offset + len(data)] = data
        return True


def test_service_worker_regenerates_and_stops(monkeypatch) -> None:
    fake = _FakeMemory(bytearray(_make_object(health=100.0, health_max=200.0)))
    process = {"pid": 4242, "name": "PBZ.exe", "exe": "PBZ.exe", "create_time": 1.0, "memory_mb": 100}
    monkeypatch.setattr(service_module, "find_game_process", lambda: process)
    monkeypatch.setattr(service_module, "process_is_alive", lambda *_args: True)
    monkeypatch.setattr(service_module, "ProcessMemory", fake)

    svc = PbzService()
    try:
        status = svc.set_regen(True, address=hex(BASE_ADDRESS), percent=1.0, interval_ms=10)
        assert status["enabled"] is True
        deadline = time.time() + 2.0
        while time.time() < deadline:
            state, _ = memory.parse_object(BASE_ADDRESS, bytes(fake.data))
            if state.health > 120.0:
                break
            time.sleep(0.01)
        state, _ = memory.parse_object(BASE_ADDRESS, bytes(fake.data))
        assert state.health > 120.0
        assert state.health <= 200.0
        disabled = svc.disable()
        assert disabled["enabled"] is False
        assert svc._worker is None or not svc._worker.is_alive()
    finally:
        svc.shutdown()


def test_pick_protagonist_selects_highest_health_max() -> None:
    candidates = [
        {"address": "0x2000", "health_max": 120.0, "level": 10.0},
        {"address": "0x1000", "health_max": 360.0, "level": 4.0},
        {"address": "0x3000", "health_max": 120.0, "level": 10.0},
    ]
    chosen = memory.pick_protagonist(candidates)
    assert chosen is not None and chosen["address"] == "0x1000"
    assert memory.pick_protagonist([]) is None


def test_service_scans_and_targets_protagonist_automatically(monkeypatch) -> None:
    fake = _FakeMemory(bytearray(_make_object(health=100.0, health_max=200.0)))
    process = {"pid": 4242, "name": "PBZ.exe", "exe": "PBZ.exe", "create_time": 1.0, "memory_mb": 100}
    snapshot = memory.read_snapshot(fake, BASE_ADDRESS)
    assert snapshot is not None
    monkeypatch.setattr(service_module, "find_game_process", lambda: process)
    monkeypatch.setattr(service_module, "process_is_alive", lambda *_args: True)
    monkeypatch.setattr(service_module, "ProcessMemory", fake)
    monkeypatch.setattr(service_module, "scan_candidates", lambda _mem: [snapshot])

    svc = PbzService()
    try:
        status = svc.set_regen(True, percent=1.0, interval_ms=10)
        assert status["enabled"] is True
        assert status["target"] == hex(BASE_ADDRESS)
    finally:
        svc.disable()
        svc.shutdown()


def _admin() -> User:
    return User(id=1, username="admin", hashed_password="x", is_active=True, is_superuser=True)


def _user() -> User:
    return User(id=2, username="user", hashed_password="x", is_active=True, is_superuser=False)


def test_pbz_routes_require_owner() -> None:
    app = FastAPI()
    app.include_router(router, prefix="/api/pbz")
    client = TestClient(app)

    assert client.get("/api/pbz/status").status_code == 401
    app.dependency_overrides[get_current_user_from_token] = _user
    assert client.get("/api/pbz/status").status_code == 403
    app.dependency_overrides[get_current_user_from_token] = _admin
    payload = client.get("/api/pbz/status").json()
    assert set(payload) >= {"process", "enabled", "target", "candidates", "percent", "interval_ms"}
