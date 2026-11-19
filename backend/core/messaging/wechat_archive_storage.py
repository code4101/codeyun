"""Resolve local WeChat/TIM archive providers without importing HTTP routes.

Owns archive-root selection and legacy format compatibility. Default selection
still requires the 4102 bot archive; an explicit device id keeps its existing
semantics. This module does not synchronize, send messages or start a listener.
The underlying pyxllib/storage providers own database access and live sources.
"""
from __future__ import annotations

import os
import re
import sqlite3
from typing import Any
from functools import lru_cache
from pathlib import Path

import psutil
from fastapi import HTTPException

from backend.core.settings import get_settings

# Shared device-id namespace used by HTTP routing and local-only applications.
REMOTE_WECHAT_DEVICE_PREFIX = "entry:"

def _settings_wechat_db_storage_path() -> Path:
    env_path = (os.environ.get("CODEYUN_WECHAT_DB_STORAGE") or "").strip()
    if env_path:
        return Path(env_path).expanduser()
    legacy_codepc_mf_path = Path(r"C:\home\chenkunze\data\d2605微信逆向\decrypted\db_storage")
    if legacy_codepc_mf_path.exists():
        return legacy_codepc_mf_path
    return get_settings().data_dir / "wechat_db" / "decrypted" / "db_storage"

def _settings_wechat_legacy_storage_path() -> Path:
    env_path = (os.environ.get("CODEYUN_WECHAT_LEGACY_STORAGE") or "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return get_settings().data_dir / "wechat_legacy" / "decrypted"

def _settings_tim_legacy_storage_path() -> Path:
    env_path = (os.environ.get("CODEYUN_TIM_LEGACY_STORAGE") or "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return get_settings().data_dir / "tim_legacy" / "decrypted"

def _settings_wechat_db_storage_path_for_device(device_root: Path) -> Path:
    default_path = _settings_wechat_db_storage_path()
    device_root_path = device_root / "wechat_db" / "decrypted" / "db_storage"
    if device_root_path.exists():
        return device_root_path
    if device_root.resolve() == get_settings().data_dir.resolve():
        return default_path
    if (device_root / "wechat_legacy").exists() or (device_root / "tim_legacy").exists() or _is_tim_account_root(device_root):
        return device_root / "wechat_db" / "decrypted" / "db_storage"
    if not default_path.exists():
        return device_root_path
    return default_path

def _settings_wechat_legacy_storage_path_for_device(device_root: Path) -> Path:
    default_path = _settings_wechat_legacy_storage_path()
    device_root_path = device_root / "wechat_legacy" / "decrypted"
    if device_root_path.exists():
        return device_root_path
    if _is_tim_account_root(device_root):
        return device_root / "wechat_legacy" / "decrypted"
    if device_root.resolve() == get_settings().data_dir.resolve():
        return default_path
    if not default_path.exists():
        return device_root_path
    return default_path

def _is_tim_account_root(device_root: Path) -> bool:
    return any((device_root / name).exists() for name in ("Msg3.0.db", "Msg2.0.db"))

def _settings_tim_legacy_storage_path_for_device(device_root: Path) -> Path:
    default_path = _settings_tim_legacy_storage_path()
    if _is_tim_account_root(device_root):
        return device_root
    device_root_path = device_root / "tim_legacy" / "decrypted"
    if device_root_path.exists():
        return device_root_path
    if device_root.resolve() == get_settings().data_dir.resolve():
        return default_path
    if not default_path.exists():
        return device_root_path
    return default_path

def _extra_wechat_device_roots() -> list[Path]:
    raw = (os.environ.get("CODEYUN_WECHAT_DEVICE_ROOTS") or "").strip()
    if not raw:
        return []

    values: list[str] = []
    try:
        import json

        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            values.extend(str(value) for value in parsed.values())
        elif isinstance(parsed, list):
            values.extend(str(value) for value in parsed)
    except Exception:
        for item in raw.replace("\n", ";").split(";"):
            value = item.strip()
            if not value:
                continue
            if "=" in value:
                value = value.split("=", 1)[1].strip()
            values.append(value)

    return [Path(value).expanduser() for value in values if value]

def _wechat_official_device_roots() -> list[Path]:
    home = Path.home()
    candidates = [
        *_wechat_live_process_device_roots(),
        home / "Documents" / "xwechat_files",
        home / "Documents" / "WeChat Files",
        home / "AppData" / "Roaming" / "Tencent" / "xwechat",
        home / "AppData" / "Roaming" / "Tencent" / "WeChat",
    ]
    resolved: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        if not candidate.exists() or not candidate.is_dir():
            continue
        key = os.fspath(candidate.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        resolved.append(candidate)
    return resolved

def _tim_official_device_roots() -> list[Path]:
    try:
        from backend.core.messaging.tim_legacy_db import tim_account_roots

        return tim_account_roots()
    except Exception:
        return []

@lru_cache(maxsize=1)
def _wechat_live_process_device_roots() -> tuple[Path, ...]:
    if os.name != "nt":
        return ()
    command_lines: list[str] = []
    process_names = {"weixin.exe", "wechat.exe", "wechatappex.exe"}
    for proc in psutil.process_iter(["name", "cmdline"]):
        try:
            name = str(proc.info.get("name") or "").lower()
            if name not in process_names:
                continue
            cmdline = proc.info.get("cmdline") or []
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue
        if isinstance(cmdline, list):
            command_lines.append(" ".join(str(part) for part in cmdline))
        elif cmdline:
            command_lines.append(str(cmdline))
    paths: list[Path] = []
    for command_line in command_lines:
        for match in re.finditer(r'--wechat-files-path=(?:"([^"]+)"|(\S+))', command_line, re.IGNORECASE):
            raw = (match.group(1) or match.group(2) or "").strip()
            if raw:
                paths.append(Path(raw).expanduser())
    return tuple(paths)

def _wechat_fallback_device_roots() -> list[Path]:
    settings = get_settings()
    roots: list[Path] = [settings.data_dir]
    parent = settings.data_dir.parent
    if parent.exists():
        roots.extend(path for path in parent.iterdir() if path.is_dir() and path.name.startswith("codepc_"))
    return roots

def _wechat_default_current_device_root(roots: list[Path]) -> Path | None:
    if not roots:
        return None
    from backend.core.messaging.wechat_agent import ATTENDANCE_ACCOUNT
    from pyxllib.autogui.wechat_accounts import account_archive_root

    account_root = account_archive_root(ATTENDANCE_ACCOUNT).resolve()
    for root in roots:
        if root.resolve() == account_root:
            return root
    settings = get_settings()
    # 已配置的微信归档优先于扫描到的官方目录，避免默认落到 TIM 等旁路数据。
    if _settings_wechat_db_storage_path().exists():
        return settings.data_dir
    try:
        if settings.data_dir.exists() and any(
            (
                settings.data_dir / rel
            ).exists()
            for rel in (
                Path("wechat_db/decrypted/db_storage"),
                Path("wechat_legacy/decrypted"),
                Path("tim_legacy/decrypted"),
            )
        ):
            return settings.data_dir
    except OSError:
        pass
    official_roots = _wechat_official_device_roots()
    if official_roots:
        official_resolved: set[str] = set(
            os.fspath(candidate.resolve()) for candidate in official_roots if candidate.exists()
        )
        for root in roots:
            if os.fspath(root.resolve() if root.exists() else root) in official_resolved:
                return root
        return official_roots[0]
    for root in roots:
        if root.resolve() == settings.data_dir.resolve():
            return root
    return roots[0]

def _wechat_device_roots() -> list[Path]:
    from pyxllib.autogui.wechat_accounts import list_account_archive_roots

    official_roots = _wechat_official_device_roots()
    roots = list(_extra_wechat_device_roots())
    roots.extend(_wechat_fallback_device_roots())
    roots.extend(official_roots)
    roots.extend(_tim_official_device_roots())
    roots.extend(list_account_archive_roots())

    current_root = _wechat_default_current_device_root(roots)
    deduped: list[Path] = []
    seen: set[str] = set()
    current_root_key = os.fspath(current_root.resolve() if current_root and current_root.exists() else Path("")).lower()
    for root in roots:
        key = os.fspath(root.resolve() if root.exists() else root).lower()
        if key not in seen:
            seen.add(key)
            deduped.append(root)

    def _sort_key(item: Path) -> tuple[int, str]:
        item_key = os.fspath(item.resolve() if item.exists() else item).lower()
        is_current = int(item_key == current_root_key)
        return (-is_current, item.name.lower())

    return sorted(deduped, key=_sort_key)

def _device_id_for_root(root: Path) -> str:
    return root.name

def _is_current_device_root(root: Path) -> bool:
    try:
        current_root = _wechat_default_current_device_root(_wechat_device_roots())
        if current_root is None:
            return False
        return root.resolve() == current_root.resolve()
    except OSError:
        return False

def _choose_wechat_storage_for_device(device_root: Path):
    from pyxllib.autogui.wechat_db import WeChatDbStorage
    from backend.core.messaging.wechat_legacy_db import WeChatLegacyDbStorage, has_legacy_wechat_live_source
    from backend.core.messaging.tim_legacy_db import TimLegacyDbStorage, has_tim_live_source

    is_current = _is_current_device_root(device_root)
    source = (os.environ.get("CODEYUN_WECHAT_DB_SOURCE") or "auto").strip().lower() if is_current else "auto"
    v4_path = _settings_wechat_db_storage_path_for_device(device_root)
    legacy_path = _settings_wechat_legacy_storage_path_for_device(device_root)
    tim_path = _settings_tim_legacy_storage_path_for_device(device_root)
    if source in {"legacy", "v3", "wechat3", "wechat_3"}:
        return WeChatLegacyDbStorage(legacy_path)
    if source in {"v4", "wechat4", "wechat_4"}:
        return WeChatDbStorage(v4_path)
    if source in {"tim", "tim_legacy", "qq", "qq_legacy"}:
        return TimLegacyDbStorage(tim_path)
    if _is_tim_account_root(device_root):
        return TimLegacyDbStorage(tim_path)

    v4_storage = WeChatDbStorage(v4_path)
    try:
        if v4_storage.status().get("ready"):
            return v4_storage
    except Exception:
        pass

    legacy_storage = WeChatLegacyDbStorage(legacy_path)
    try:
        if legacy_storage.status().get("ready") or (is_current and has_legacy_wechat_live_source()):
            return legacy_storage
    except Exception:
        pass
    tim_storage = TimLegacyDbStorage(tim_path)
    try:
        if tim_storage.status().get("ready") or (is_current and has_tim_live_source()):
            return tim_storage
    except Exception:
        pass
    return v4_storage

def _resolve_wechat_device_root(device_id: str | None = None) -> Path:
    roots = _wechat_device_roots()
    if device_id:
        for root in roots:
            if _device_id_for_root(root) == device_id:
                return root
        raise HTTPException(status_code=404, detail=f"微信数据设备不存在：{device_id}")
    from backend.core.messaging.wechat_agent import ATTENDANCE_ACCOUNT
    from pyxllib.autogui.wechat_accounts import account_archive_root

    account_root = account_archive_root(ATTENDANCE_ACCOUNT).resolve()
    for root in roots:
        if root.resolve() == account_root:
            return root
    raise HTTPException(status_code=503, detail="微信机器人 4102 的本机归档尚未就绪")

def open_wechat_db_storage(device_id: str | None = None):
    """Open the selected archive provider without starting background services.

    Omitted ``device_id`` selects the configured 4102 archive and fails with 503
    if it is unavailable. An unknown explicit device fails with 404. The storage
    provider retains responsibility for its format, data access and live sources.
    """
    return _choose_wechat_storage_for_device(_resolve_wechat_device_root(device_id))

# Preserve old HTTP imports while all callers share this provider's state.
_open_wechat_db_storage = open_wechat_db_storage


# Legacy archive connection and statistics are shared by HTTP and sync tasks.
def _settings_archive_db_path() -> Path:
    settings = get_settings()
    env_path = (os.environ.get("CODEYUN_WECHAT_ARCHIVE_DB") or "").strip()
    if env_path:
        return Path(env_path).expanduser()

    default_path = settings.data_dir / "wechat_archive" / "archive.sqlite"
    legacy_probe = Path(r"C:\home\chenkunze\data\wechat_archive\archive.sqlite")
    if legacy_probe.exists():
        return legacy_probe
    return default_path


def _connect_archive(readonly: bool = True):
    db_path = _settings_archive_db_path()
    if readonly:
        if not db_path.exists():
            raise FileNotFoundError(db_path)
        uri = "{}?mode=ro".format(db_path.resolve().as_uri())
        conn = sqlite3.connect(uri, uri=True)
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _archive_status_payload() -> dict[str, Any]:
    db_path = _settings_archive_db_path()
    payload: dict[str, Any] = {
        "db_path": os.fspath(db_path),
        "exists": db_path.exists(),
        "accounts": 0,
        "chats": 0,
        "messages": 0,
        "latest_collected_at": None,
    }
    if not db_path.exists():
        return payload

    conn = _connect_archive(readonly=True)
    try:
        payload["accounts"] = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
        payload["chats"] = conn.execute("SELECT COUNT(*) FROM chats").fetchone()[0]
        payload["messages"] = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        payload["latest_collected_at"] = conn.execute("SELECT MAX(collected_at) FROM messages").fetchone()[0]
        return payload
    finally:
        conn.close()


def _ensure_archive_schema_if_exists() -> None:
    db_path = _settings_archive_db_path()
    if not db_path.exists():
        return
    from pyxllib.autogui.wechat_archive import WeChatArchive

    WeChatArchive(db_path)
