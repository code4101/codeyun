"""Phantom Blade Zero process/memory helpers for the local health-regen tool.

Only the running game process is inspected/written; no installation or save file
is touched. Offsets come from reflection metadata in the shipped executable:

* ``/Script/CharacterBasics.BasicAttributeSet`` stores each attribute as a
  0x10-byte ``FGameplayAttributeData`` slot: float ``BaseValue`` at slot +0x08,
  float ``CurrentValue`` at slot +0x0c.
* ``BasicAttributeSet.Health`` starts at object +0x58, ``Health_Max`` at +0x68.
"""
from __future__ import annotations

import ctypes
import math
import os
import struct
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import numpy as np
import psutil

GAME_APP_ID = 4115450
GAME_EXE = Path(r"D:\SteamLibrary\steamapps\common\PBZ\platform\steam\PBZ.exe")
STEAM_EXE_CANDIDATES = (
    Path(r"C:\Program Files (x86)\Steam\steam.exe"),
    Path(r"C:\Program Files\Steam\steam.exe"),
)

IMAGE_BASE = 0x140000000
IMAGE_LIMIT = 0x160000000

ATTR_BASE_DELTA = 0x08
ATTR_CURRENT_DELTA = 0x0C

LEVEL_SLOT = 0x48
HEALTH_SLOT = 0x58
HEALTH_MAX_SLOT = 0x68
HEALTH_MAX_LV1_SLOT = 0x78
SHIELD_SLOT = 0x88
SHIELD_MAX_SLOT = 0x98
ATTACK_SLOT = 0xC8
ATTACK_LV1_SLOT = 0xD8

HEALTH_BASE_OFFSET = HEALTH_SLOT + ATTR_BASE_DELTA
HEALTH_CURRENT_OFFSET = HEALTH_SLOT + ATTR_CURRENT_DELTA
HEALTH_MAX_BASE_OFFSET = HEALTH_MAX_SLOT + ATTR_BASE_DELTA
HEALTH_MAX_CURRENT_OFFSET = HEALTH_MAX_SLOT + ATTR_CURRENT_DELTA

SNAPSHOT_SIZE = 0x100

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_ACCESS_RW = (
    PROCESS_QUERY_INFORMATION | PROCESS_VM_OPERATION | PROCESS_VM_READ | PROCESS_VM_WRITE
)
PROCESS_ACCESS_READ = PROCESS_QUERY_INFORMATION | PROCESS_VM_READ

MEM_COMMIT = 0x1000
MEM_PRIVATE = 0x20000
WRITABLE_PROTECTS = {0x04, 0x08, 0x40, 0x80}

SCAN_CHUNK = 8 * 1024 * 1024
SCAN_FALLBACK_BLOCK = 256 * 1024


class GameNotRunningError(RuntimeError):
    """Raised when the game process cannot be found."""


class MemoryAccessError(RuntimeError):
    """Raised when the game process cannot be opened or read."""


@dataclass(frozen=True)
class HealthState:
    health: float
    health_max: float


class _MemoryBasicInformation(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_ulonglong),
        ("AllocationBase", ctypes.c_ulonglong),
        ("AllocationProtect", ctypes.c_ulong),
        ("PartitionId", ctypes.c_ushort),
        ("Padding1", ctypes.c_ushort),
        ("RegionSize", ctypes.c_size_t),
        ("State", ctypes.c_ulong),
        ("Protect", ctypes.c_ulong),
        ("Type", ctypes.c_ulong),
        ("Padding2", ctypes.c_ulong),
    ]


def _load_kernel32():
    if os.name != "nt":
        raise MemoryAccessError("影之刃零内存工具仅支持 Windows")
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.ReadProcessMemory.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    kernel32.ReadProcessMemory.restype = wintypes.BOOL
    kernel32.WriteProcessMemory.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    kernel32.WriteProcessMemory.restype = wintypes.BOOL
    kernel32.VirtualQueryEx.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.POINTER(_MemoryBasicInformation),
        ctypes.c_size_t,
    ]
    kernel32.VirtualQueryEx.restype = ctypes.c_size_t
    return kernel32


_kernel32 = None


def _kernel():
    global _kernel32
    if _kernel32 is None:
        _kernel32 = _load_kernel32()
    return _kernel32


class ProcessMemory:
    """Minimal RAII wrapper around a game process handle."""

    def __init__(self, pid: int, *, writable: bool = True) -> None:
        self.pid = int(pid)
        kernel = _kernel()
        handle = kernel.OpenProcess(
            PROCESS_ACCESS_RW if writable else PROCESS_ACCESS_READ,
            False,
            self.pid,
        )
        if not handle:
            error = ctypes.get_last_error()
            if writable:
                # The target may be readable but not writable (e.g. protected/protected dump).
                handle = kernel.OpenProcess(PROCESS_ACCESS_READ, False, self.pid)
                if handle:
                    writable = False
                else:
                    raise MemoryAccessError(f"无法打开游戏进程（错误码 {error}）")
            else:
                raise MemoryAccessError(f"无法打开游戏进程（错误码 {error}）")
        self._handle = handle
        self.writable = writable

    def close(self) -> None:
        handle = getattr(self, "_handle", None)
        if handle:
            _kernel().CloseHandle(handle)
            self._handle = None

    def __enter__(self) -> "ProcessMemory":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def read(self, address: int, size: int) -> bytes | None:
        if size <= 0:
            return b""
        buffer = (ctypes.c_char * size)()
        read = ctypes.c_size_t(0)
        ok = _kernel().ReadProcessMemory(
            self._handle,
            ctypes.c_void_p(int(address)),
            ctypes.cast(buffer, ctypes.c_void_p),
            size,
            ctypes.byref(read),
        )
        if not ok or read.value != size:
            return None
        return bytes(buffer)

    def write(self, address: int, data: bytes) -> bool:
        if not self.writable:
            return False
        buffer = (ctypes.c_char * len(data)).from_buffer_copy(data)
        written = ctypes.c_size_t(0)
        ok = _kernel().WriteProcessMemory(
            self._handle,
            ctypes.c_void_p(int(address)),
            ctypes.cast(buffer, ctypes.c_void_p),
            len(data),
            ctypes.byref(written),
        )
        return bool(ok) and written.value == len(data)


def find_game_process() -> dict | None:
    """Return the running Phantom Blade Zero game process (not the launcher)."""
    best: tuple[tuple[int, int], dict] | None = None
    for proc in psutil.process_iter(["pid", "name", "exe", "create_time", "memory_info"]):
        try:
            info = proc.info
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        name = (info.get("name") or "").strip().lower()
        exe = (info.get("exe") or "").strip()
        exe_lower = exe.lower().replace("/", "\\")
        if not exe_lower.endswith("pbz.exe") and name != "pbz.exe":
            continue
        rss = int(info["memory_info"].rss) if info.get("memory_info") else 0
        is_game_exe = exe_lower.endswith("\\platform\\steam\\pbz.exe")
        if not is_game_exe and rss < 300 * 1024 * 1024:
            # Skip the tiny launcher (D:\\...\\PBZ\\steam\\PBZ.exe).
            continue
        candidate = {
            "pid": int(proc.pid),
            "name": info.get("name") or "PBZ.exe",
            "exe": exe or None,
            "memory_mb": round(rss / (1024 * 1024), 1),
            "create_time": info.get("create_time"),
        }
        score = (2 if is_game_exe else 1, rss)
        if best is None or score > best[0]:
            best = (score, candidate)
    return best[1] if best else None


def process_is_alive(pid: int, create_time: float | None = None) -> bool:
    try:
        proc = psutil.Process(int(pid))
        if not proc.is_running():
            return False
        if create_time is not None and abs(proc.create_time() - float(create_time)) > 1.0:
            return False
        return True
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        return False


def launch_game() -> dict:
    """Ask Steam to launch the game; game files are never modified."""
    existing = find_game_process()
    if existing is not None:
        return {"launched": False, "message": "游戏已在运行", "process": existing}
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    steam_exe = next((path for path in STEAM_EXE_CANDIDATES if path.is_file()), None)
    if steam_exe is not None:
        subprocess.Popen(
            [str(steam_exe), "-applaunch", str(GAME_APP_ID)],
            creationflags=creationflags,
            close_fds=True,
        )
        return {
            "launched": True,
            "message": "已通过 Steam 请求启动游戏，请稍候",
            "process": None,
        }
    if GAME_EXE.is_file():
        subprocess.Popen(
            [str(GAME_EXE)],
            cwd=str(GAME_EXE.parent),
            creationflags=creationflags,
            close_fds=True,
        )
        return {
            "launched": True,
            "message": "已请求启动游戏，请稍候",
            "process": None,
        }
    raise MemoryAccessError("未找到 Steam 或影之刃零的可执行文件")


def iter_memory_regions(mem: ProcessMemory) -> Iterator[tuple[int, int]]:
    kernel = _kernel()
    address = 0
    limit = 0x00007FFFFFFF0000
    mbi = _MemoryBasicInformation()
    while address < limit:
        result = kernel.VirtualQueryEx(
            mem._handle,
            ctypes.c_void_p(address),
            ctypes.byref(mbi),
            ctypes.sizeof(mbi),
        )
        if not result:
            break
        base = int(mbi.BaseAddress)
        size = int(mbi.RegionSize)
        if size <= 0:
            break
        if (
            mbi.State == MEM_COMMIT
            and mbi.Type == MEM_PRIVATE
            and mbi.Protect in WRITABLE_PROTECTS
        ):
            yield base, size
        next_address = base + size
        if next_address <= address:
            break
        address = next_address


def _iter_blocks(mem: ProcessMemory, base: int, size: int) -> Iterator[tuple[int, bytes]]:
    position = base
    end = base + size
    while position < end:
        length = min(SCAN_CHUNK, end - position)
        data = mem.read(position, length)
        if data is not None:
            yield position, data
        elif length > SCAN_FALLBACK_BLOCK:
            sub = position
            while sub < position + length:
                sub_length = min(SCAN_FALLBACK_BLOCK, position + length - sub)
                block = mem.read(sub, sub_length)
                if block is not None:
                    yield sub, block
                sub += sub_length
        position += length


def _float_at(raw: bytes, offset: int) -> float:
    return struct.unpack_from("<f", raw, offset)[0]


def _all_finite(*values: float) -> bool:
    return all(math.isfinite(value) for value in values)


def parse_object(address: int, raw: bytes) -> tuple[HealthState, dict] | None:
    """Validate a candidate object's header/attributes and return live state + UI snapshot."""
    if len(raw) < SNAPSHOT_SIZE:
        return None
    vtable = struct.unpack_from("<Q", raw, 0)[0]
    class_pointer = struct.unpack_from("<Q", raw, 0x10)[0]
    outer_pointer = struct.unpack_from("<Q", raw, 0x20)[0]
    if not (IMAGE_BASE <= vtable < IMAGE_LIMIT):
        return None
    if class_pointer < 0x10000 or class_pointer >= 0x800000000000 or (class_pointer & 7):
        return None
    if outer_pointer != 0 and (
        outer_pointer < 0x10000 or outer_pointer >= 0x800000000000
    ):
        return None

    level_base = _float_at(raw, LEVEL_SLOT + ATTR_BASE_DELTA)
    level_current = _float_at(raw, LEVEL_SLOT + ATTR_CURRENT_DELTA)
    health_base = _float_at(raw, HEALTH_BASE_OFFSET)
    health_current = _float_at(raw, HEALTH_CURRENT_OFFSET)
    health_max_base = _float_at(raw, HEALTH_MAX_BASE_OFFSET)
    health_max_current = _float_at(raw, HEALTH_MAX_CURRENT_OFFSET)
    health_max_lv1_base = _float_at(raw, HEALTH_MAX_LV1_SLOT + ATTR_BASE_DELTA)
    health_max_lv1_current = _float_at(raw, HEALTH_MAX_LV1_SLOT + ATTR_CURRENT_DELTA)
    shield_base = _float_at(raw, SHIELD_SLOT + ATTR_BASE_DELTA)
    shield_current = _float_at(raw, SHIELD_SLOT + ATTR_CURRENT_DELTA)
    shield_max_base = _float_at(raw, SHIELD_MAX_SLOT + ATTR_BASE_DELTA)
    shield_max_current = _float_at(raw, SHIELD_MAX_SLOT + ATTR_CURRENT_DELTA)
    attack_base = _float_at(raw, ATTACK_SLOT + ATTR_BASE_DELTA)
    attack_current = _float_at(raw, ATTACK_SLOT + ATTR_CURRENT_DELTA)
    attack_lv1_base = _float_at(raw, ATTACK_LV1_SLOT + ATTR_BASE_DELTA)
    attack_lv1_current = _float_at(raw, ATTACK_LV1_SLOT + ATTR_CURRENT_DELTA)

    floats = (
        level_base,
        level_current,
        health_base,
        health_current,
        health_max_base,
        health_max_current,
        health_max_lv1_base,
        health_max_lv1_current,
        shield_base,
        shield_current,
        shield_max_base,
        shield_max_current,
        attack_base,
        attack_current,
        attack_lv1_base,
        attack_lv1_current,
    )
    if not _all_finite(*floats):
        return None
    if not (0.0 <= level_base < 1e5 and 0.0 <= level_current < 1e5):
        return None
    if not (0.5 < health_max_base < 1e8 and 0.5 < health_max_current < 1e8):
        return None
    if not (health_base > 0.0 and health_base < 1e8):
        return None
    if not (0.0 <= health_current <= health_max_current * 1.5 + 1.0):
        return None
    if not (
        0.0 <= health_max_lv1_base < 1e8
        and 0.0 <= health_max_lv1_current < 1e8
        and 0.0 <= shield_base < 1e8
        and 0.0 <= shield_current < 1e8
        and 0.0 <= shield_max_base < 1e8
        and 0.0 <= shield_max_current < 1e8
        and 0.0 <= attack_base < 1e8
        and 0.0 <= attack_current < 1e8
        and 0.0 <= attack_lv1_base < 1e8
        and 0.0 <= attack_lv1_current < 1e8
    ):
        return None

    snapshot = {
        "address": f"0x{address:x}",
        "level": round(level_current, 2),
        "health": round(health_current, 2),
        "health_base": round(health_base, 2),
        "health_max": round(health_max_current, 2),
        "health_max_base": round(health_max_base, 2),
        "health_max_lv1": round(health_max_lv1_current, 2),
        "shield": round(shield_current, 2),
        "shield_max": round(shield_max_current, 2),
        "attack": round(attack_current, 2),
        "attack_lv1": round(attack_lv1_current, 2),
        "vtable": f"0x{vtable:x}",
        "class_pointer": f"0x{class_pointer:x}",
    }
    state = HealthState(health=health_current, health_max=health_max_current)
    return state, snapshot


def read_object(mem: ProcessMemory, address: int) -> tuple[HealthState, dict] | None:
    raw = mem.read(address, SNAPSHOT_SIZE)
    if raw is None:
        return None
    return parse_object(address, raw)


def read_snapshot(mem: ProcessMemory, address: int) -> dict | None:
    parsed = read_object(mem, address)
    return parsed[1] if parsed else None


def compute_regen_health(current: float, maximum: float, percent: float) -> float:
    """Health after one tick; never decreases the current value."""
    if not _all_finite(current, maximum, percent):
        return current
    if maximum <= 0.0 or current >= maximum:
        return current
    step = maximum * max(0.0, percent) / 100.0
    if step <= 0.0:
        return current
    return min(maximum, current + step)


def write_health_current(mem: ProcessMemory, address: int, value: float) -> bool:
    return mem.write(address + HEALTH_CURRENT_OFFSET, struct.pack("<f", float(value)))


def _field_view(f: np.ndarray, byte_offset: int, count: int) -> np.ndarray:
    offset = byte_offset // 4
    return f[offset : offset + 2 * count : 2]


def _scan_block(block_address: int, data: bytes) -> list[int]:
    usable = len(data) - (len(data) % 8)
    if usable < SNAPSHOT_SIZE:
        return []
    buf = np.frombuffer(data, dtype=np.uint8, count=usable)
    floats = buf.view(np.float32)
    words = buf.view(np.uint64)
    count = (usable - SNAPSHOT_SIZE) // 8 + 1
    if count <= 0:
        return []

    with np.errstate(invalid="ignore", over="ignore"):
        mask = (words[0:count] >= IMAGE_BASE) & (words[0:count] < IMAGE_LIMIT)
        class_pointer = words[2 : 2 + count]
        mask &= (
            (class_pointer >= 0x10000)
            & (class_pointer < 0x800000000000)
            & ((class_pointer & 7) == 0)
        )
        outer_pointer = words[4 : 4 + count]
        mask &= (outer_pointer == 0) | (
            (outer_pointer >= 0x10000) & (outer_pointer < 0x800000000000)
        )

        level_base = _field_view(floats, LEVEL_SLOT + ATTR_BASE_DELTA, count)
        level_current = _field_view(floats, LEVEL_SLOT + ATTR_CURRENT_DELTA, count)
        health_base = _field_view(floats, HEALTH_BASE_OFFSET, count)
        health_current = _field_view(floats, HEALTH_CURRENT_OFFSET, count)
        health_max_base = _field_view(floats, HEALTH_MAX_BASE_OFFSET, count)
        health_max_current = _field_view(floats, HEALTH_MAX_CURRENT_OFFSET, count)
        health_max_lv1_base = _field_view(
            floats, HEALTH_MAX_LV1_SLOT + ATTR_BASE_DELTA, count
        )
        health_max_lv1_current = _field_view(
            floats, HEALTH_MAX_LV1_SLOT + ATTR_CURRENT_DELTA, count
        )
        shield_base = _field_view(floats, SHIELD_SLOT + ATTR_BASE_DELTA, count)
        shield_current = _field_view(floats, SHIELD_SLOT + ATTR_CURRENT_DELTA, count)
        shield_max_base = _field_view(floats, SHIELD_MAX_SLOT + ATTR_BASE_DELTA, count)
        shield_max_current = _field_view(
            floats, SHIELD_MAX_SLOT + ATTR_CURRENT_DELTA, count
        )
        attack_base = _field_view(floats, ATTACK_SLOT + ATTR_BASE_DELTA, count)
        attack_current = _field_view(floats, ATTACK_SLOT + ATTR_CURRENT_DELTA, count)
        attack_lv1_base = _field_view(floats, ATTACK_LV1_SLOT + ATTR_BASE_DELTA, count)
        attack_lv1_current = _field_view(
            floats, ATTACK_LV1_SLOT + ATTR_CURRENT_DELTA, count
        )

        mask &= (level_base >= 0) & (level_base < 1e5)
        mask &= (level_current >= 0) & (level_current < 1e5)
        mask &= (health_max_base > 0.5) & (health_max_base < 1e8)
        mask &= (health_max_current > 0.5) & (health_max_current < 1e8)
        mask &= (health_base > 0) & (health_base < 1e8)
        mask &= (health_current >= 0) & (
            health_current <= health_max_current * 1.5 + 1
        )
        mask &= (health_max_lv1_base >= 0) & (health_max_lv1_base < 1e8)
        mask &= (health_max_lv1_current >= 0) & (health_max_lv1_current < 1e8)
        mask &= (shield_base >= 0) & (shield_base < 1e8)
        mask &= (shield_current >= 0) & (shield_current < 1e8)
        mask &= (shield_max_base >= 0) & (shield_max_base < 1e8)
        mask &= (shield_max_current >= 0) & (shield_max_current < 1e8)
        mask &= (attack_base >= 0) & (attack_base < 1e8)
        mask &= (attack_current >= 0) & (attack_current < 1e8)
        mask &= (attack_lv1_base >= 0) & (attack_lv1_base < 1e8)
        mask &= (attack_lv1_current >= 0) & (attack_lv1_current < 1e8)

    indices = np.flatnonzero(mask)
    return [block_address + 8 * int(index) for index in indices]


def pick_protagonist(candidates: list[dict]) -> dict | None:
    """Pick the player character among scanned BasicAttributeSet objects.

    The game has no character naming/selection, so the protagonist is chosen
    automatically: the player has the highest maximum health and level in the
    active scene; address breaks ties deterministically.
    """
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda item: (
            float(item.get("health_max", 0.0)),
            float(item.get("level", 0.0)),
            -int(str(item.get("address", "0")), 16),
        ),
    )


def scan_candidates(mem: ProcessMemory) -> list[dict]:
    """Scan committed private RW memory for BasicAttributeSet-like objects."""
    found: dict[int, dict] = {}
    for base, size in iter_memory_regions(mem):
        if size < SNAPSHOT_SIZE:
            continue
        for block_address, data in _iter_blocks(mem, base, size):
            for address in _scan_block(block_address, data):
                if address in found:
                    continue
                snapshot = read_snapshot(mem, address)
                if snapshot is not None:
                    found[address] = snapshot
    return sorted(
        found.values(),
        key=lambda item: (-item["health_max"], -item["level"], item["address"]),
    )
