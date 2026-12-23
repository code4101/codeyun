"""Stateful health-regeneration coordinator for Phantom Blade Zero."""

from __future__ import annotations

import atexit
import threading
import time
from typing import Any

from .memory import (
    GameNotRunningError,
    MemoryAccessError,
    ProcessMemory,
    compute_regen_health,
    find_game_process,
    launch_game,
    pick_protagonist,
    process_is_alive,
    read_object,
    read_snapshot,
    scan_candidates,
    write_health_current,
)

DEFAULT_PERCENT = 1.0
DEFAULT_INTERVAL_MS = 100
MAX_CONSECUTIVE_INVALID = 10


def parse_address(value: str | int | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("无效的角色地址")
    if isinstance(value, int):
        address = value
    else:
        text = str(value).strip()
        if not text:
            return None
        try:
            address = int(text, 0)
        except ValueError as error:
            raise ValueError("无效的角色地址") from error
    if address <= 0 or address >= 0x800000000000 or (address & 7):
        raise ValueError("无效的角色地址")
    return address


class PbzService:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._enabled = False
        self._target_address: int | None = None
        self._target_snapshot: dict | None = None
        self._candidates: list[dict] = []
        self._last_scan_at: float | None = None
        self._last_tick_at: float | None = None
        self._ticks = 0
        self._last_error: str | None = None
        self._percent = DEFAULT_PERCENT
        self._interval_ms = DEFAULT_INTERVAL_MS
        self._worker: threading.Thread | None = None
        self._stop_event: threading.Event | None = None
        self._worker_pid: int | None = None
        self._worker_create_time: float | None = None

    def launch(self) -> dict:
        result = launch_game()
        return {**result, "status": self.status()}

    def status(self) -> dict:
        process = find_game_process()
        self._sync_process(process)
        with self._lock:
            address = self._target_address
            enabled = self._enabled
        if address is not None and process is not None and not enabled:
            try:
                with ProcessMemory(process["pid"], writable=False) as mem:
                    snapshot = read_snapshot(mem, address)
            except MemoryAccessError:
                snapshot = None
            if snapshot is not None:
                with self._lock:
                    if self._target_address == address:
                        self._target_snapshot = snapshot
        with self._lock:
            return self._payload_locked(process)

    def scan(self) -> dict:
        process = find_game_process()
        if process is None:
            raise GameNotRunningError("游戏未运行，请先启动游戏")
        with self._lock:
            target_address = self._target_address
        with ProcessMemory(process["pid"], writable=False) as mem:
            candidates = scan_candidates(mem)
            target_snapshot = (
                read_snapshot(mem, target_address)
                if target_address is not None
                else None
            )
        stop_event: threading.Event | None = None
        with self._lock:
            self._candidates = candidates
            self._last_scan_at = time.time()
            if target_address is not None:
                if target_snapshot is not None:
                    self._target_snapshot = target_snapshot
                else:
                    self._target_address = None
                    self._target_snapshot = None
                    if self._enabled:
                        self._enabled = False
                        self._last_error = "原目标已失效，已停止生命回复"
                        stop_event = self._stop_event
            elif not self._enabled:
                protagonist = pick_protagonist(candidates)
                if protagonist is not None:
                    self._target_address = parse_address(protagonist["address"])
                    self._target_snapshot = protagonist
        if stop_event is not None:
            stop_event.set()
        return self.status()

    def select_target(self, address: str | int) -> dict:
        target = parse_address(address)
        if target is None:
            raise ValueError("无效的角色地址")
        process = find_game_process()
        if process is None:
            raise GameNotRunningError("游戏未运行，请先启动游戏")
        with ProcessMemory(process["pid"], writable=False) as mem:
            parsed = read_object(mem, target)
        if parsed is None:
            raise ValueError("该地址不是当前有效的角色属性对象")
        with self._lock:
            self._target_address = target
            self._target_snapshot = parsed[1]
            self._last_error = None
        return self.status()

    def set_regen(
        self,
        enabled: bool,
        address: str | int | None = None,
        percent: float | None = None,
        interval_ms: int | None = None,
    ) -> dict:
        if not enabled:
            return self.disable()
        process = find_game_process()
        if process is None:
            raise GameNotRunningError("游戏未运行，请先启动游戏")
        target = parse_address(address)
        if percent is not None and not (0.0 < float(percent) <= 100.0):
            raise ValueError("回复百分比需在 0–100 之间")
        if interval_ms is not None and not (10 <= int(interval_ms) <= 60000):
            raise ValueError("间隔需在 10–60000 毫秒之间")
        with self._lock:
            if target is not None:
                self._target_address = target
            target_address = self._target_address
        with ProcessMemory(process["pid"], writable=True) as mem:
            if not mem.writable:
                raise MemoryAccessError("无法写入游戏进程，请检查权限")
            if target_address is None:
                with self._lock:
                    candidates = list(self._candidates)
                if not candidates:
                    candidates = scan_candidates(mem)
                    with self._lock:
                        self._candidates = candidates
                        self._last_scan_at = time.time()
                protagonist = pick_protagonist(candidates)
                if protagonist is None:
                    raise ValueError("未找到主角属性，请进入游戏场景后重试")
                target_address = parse_address(protagonist["address"])
            parsed = read_object(mem, target_address)
            if parsed is None and target is None:
                # Cached target may have expired after a scene change; retarget once.
                with self._lock:
                    if self._target_address == target_address:
                        self._target_address = None
                        self._target_snapshot = None
                candidates = scan_candidates(mem)
                with self._lock:
                    self._candidates = candidates
                    self._last_scan_at = time.time()
                protagonist = pick_protagonist(candidates)
                if protagonist is not None:
                    target_address = parse_address(protagonist["address"])
                    parsed = read_object(mem, target_address)
                    if parsed is None:
                        target_address = None
            if parsed is None:
                with self._lock:
                    if self._target_address == target_address:
                        self._target_address = None
                        self._target_snapshot = None
                raise ValueError("未找到主角属性，请进入游戏场景后重试")
        with self._lock:
            if percent is not None:
                self._percent = float(percent)
            if interval_ms is not None:
                self._interval_ms = int(interval_ms)
            self._target_address = target_address
            self._target_snapshot = parsed[1]
            self._enabled = True
            self._last_error = None
            self._worker_pid = process["pid"]
            self._worker_create_time = process.get("create_time")
            stale_worker = (
                self._worker is None
                or not self._worker.is_alive()
                or (self._stop_event is not None and self._stop_event.is_set())
            )
            if stale_worker:
                stop = threading.Event()
                self._stop_event = stop
                worker = threading.Thread(
                    target=self._worker_loop,
                    args=(stop, process["pid"], process.get("create_time")),
                    name="pbz-health-regen",
                    daemon=True,
                )
                self._worker = worker
                worker.start()
        return self.status()

    def disable(self) -> dict:
        with self._lock:
            self._enabled = False
            stop = self._stop_event
            worker = self._worker
        if stop is not None:
            stop.set()
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=1.0)
        return self.status()

    def shutdown(self) -> None:
        with self._lock:
            self._enabled = False
            stop = self._stop_event
        if stop is not None:
            stop.set()

    def _sync_process(self, process: dict | None) -> None:
        stop_event: threading.Event | None = None
        with self._lock:
            worker_pid = self._worker_pid
            if worker_pid is None:
                return
            if process is None:
                self._enabled = False
                self._last_error = "游戏已退出，已停止生命回复"
                stop_event = self._stop_event
            elif int(process["pid"]) != int(worker_pid):
                self._enabled = False
                self._last_error = "游戏进程已变化，已停止生命回复"
                stop_event = self._stop_event
        if stop_event is not None:
            stop_event.set()

    def _fail(self, stop: threading.Event, message: str) -> None:
        with self._lock:
            if self._stop_event is stop:
                self._enabled = False
                self._last_error = message
        stop.set()

    def _worker_loop(
        self,
        stop: threading.Event,
        pid: int,
        create_time: float | None,
    ) -> None:
        mem: ProcessMemory | None = None
        invalid = 0
        try:
            while not stop.is_set():
                with self._lock:
                    if not self._enabled or self._stop_event is not stop:
                        break
                    address = self._target_address
                    percent = self._percent
                    interval = max(0.01, self._interval_ms / 1000.0)
                if address is None:
                    self._fail(stop, "未找到主角属性")
                    break
                if not process_is_alive(pid, create_time):
                    self._fail(stop, "游戏已退出")
                    break
                if mem is None:
                    try:
                        mem = ProcessMemory(pid, writable=True)
                    except MemoryAccessError as error:
                        self._fail(stop, f"无法打开游戏进程：{error}")
                        break
                    if not mem.writable:
                        self._fail(stop, "无法写入游戏进程，请检查权限")
                        break
                parsed = read_object(mem, address)
                if parsed is None:
                    invalid += 1
                    if invalid >= MAX_CONSECUTIVE_INVALID:
                        self._fail(stop, "角色属性对象已失效，请重新扫描")
                        break
                else:
                    invalid = 0
                    state, snapshot = parsed
                    target = compute_regen_health(
                        state.health, state.health_max, percent
                    )
                    wrote = False
                    if target > state.health:
                        if stop.is_set():
                            break
                        if not write_health_current(mem, address, target):
                            self._fail(stop, "写入生命值失败，请重新扫描目标")
                            break
                        wrote = True
                    with self._lock:
                        if self._stop_event is stop and self._target_address == address:
                            self._last_tick_at = time.time()
                            if wrote:
                                self._ticks += 1
                                updated = dict(snapshot)
                                updated["health"] = round(target, 2)
                                self._target_snapshot = updated
                            else:
                                self._target_snapshot = snapshot
                            self._last_error = None
                if stop.wait(interval):
                    break
        except Exception as error:  # noqa: BLE001 - keep the UI informed instead of dying silently
            self._fail(stop, f"生命回复线程异常：{error}")
        finally:
            if mem is not None:
                mem.close()
            with self._lock:
                if self._stop_event is stop:
                    self._enabled = False
                    self._stop_event = None
                    self._worker = None
                    self._worker_pid = None
                    self._worker_create_time = None

    def _payload_locked(self, process: dict | None) -> dict[str, Any]:
        return {
            "process": {
                "running": process is not None,
                "pid": process["pid"] if process is not None else None,
                "name": process.get("name") if process is not None else None,
                "exe": process.get("exe") if process is not None else None,
                "memory_mb": process.get("memory_mb") if process is not None else None,
            },
            "enabled": self._enabled,
            "target": (
                f"0x{self._target_address:x}"
                if self._target_address is not None
                else None
            ),
            "target_snapshot": self._target_snapshot,
            "percent": self._percent,
            "interval_ms": self._interval_ms,
            "ticks": self._ticks,
            "last_tick_at": self._last_tick_at,
            "last_error": self._last_error,
            "candidates": self._candidates,
            "last_scan_at": self._last_scan_at,
            "checked_at": time.time(),
        }


service = PbzService()
atexit.register(service.shutdown)
