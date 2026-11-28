"""Locate files and request opening them on this host's desktop.

HTTP/device adapters own authorization and remote-device routing. Paths and the
response contract come from the existing filesystem providers; process launches
use services.launcher. No cache, task state or import-time desktop action exists.
The original supported/launched flags describe dispatch results, not evidence of
an interactive user session or completed rendering. GUI leases and platform
fallback behavior are not changed by this extraction.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Optional
from fastapi import HTTPException
from backend.core.resources.filesystem_paths import resolve_request_path
from backend.core.resources.filesystem_contracts import RevealEntryResponse
from backend.core.services.launcher import popen_service


def _has_desktop_session() -> bool:
    if sys.platform in {"win32", "darwin"}:
        return True
    return bool(
        os.environ.get("DISPLAY")
        or os.environ.get("WAYLAND_DISPLAY")
        or os.environ.get("DESKTOP_SESSION")
        or os.environ.get("XDG_CURRENT_DESKTOP")
    )


def _launch_path_in_file_manager(target_path: Path, *, select_directory: bool = False) -> tuple[bool, bool, str, str]:
    normalized_target_path = target_path.resolve(strict=False)

    try:
        if sys.platform == "win32":
            command = (
                ["explorer", os.fspath(normalized_target_path)]
                if normalized_target_path.is_dir() and not select_directory
                else ["explorer", "/select,", os.fspath(normalized_target_path)]
            )
            popen_service(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, True, "explorer", ""

        if sys.platform == "darwin":
            command = (
                ["open", os.fspath(normalized_target_path)]
                if normalized_target_path.is_dir() and not select_directory
                else ["open", "-R", os.fspath(normalized_target_path)]
            )
            popen_service(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, True, "open", ""

        if not _has_desktop_session():
            return False, False, "", "当前设备没有可用的桌面文件管理器"

        opener = shutil.which("xdg-open")
        if not opener:
            return False, False, "", "当前设备没有可用的桌面文件管理器"

        open_path = normalized_target_path if normalized_target_path.is_dir() else normalized_target_path.parent
        popen_service([opener, os.fspath(open_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True, True, "xdg-open", ""
    except OSError as exc:
        return False, False, "", str(exc)


def reveal_local_path(target_path: Path) -> bool:
    """Dispatch an already authorized path while holding the local desktop lease."""
    from backend.core.runtime.resource_leases import DESKTOP_GUI_RESOURCE, hold_resource

    with hold_resource(DESKTOP_GUI_RESOURCE, 'lingnet2-file-manager', wait_seconds=0) as lease:
        info = target_path.lstat()
        if (not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))
                or target_path.resolve(strict=True) != target_path
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise FileNotFoundError('文件路径已改变')
        lease.check()
        if sys.platform == 'win32':
            return _select_windows_item(target_path)
        launched, _, _, _ = _launch_path_in_file_manager(target_path, select_directory=True)
        return launched


def _select_windows_item(target_path: Path) -> bool:
    try:
        import pythoncom
        from win32com.shell import shell
    except ImportError:
        return _launch_path_in_file_manager(target_path, select_directory=True)[0]
    pythoncom.CoInitialize()
    try:
        item, _ = shell.SHParseDisplayName(os.fspath(target_path), 0)
        shell.SHOpenFolderAndSelectItems(item, [])
        return True
    except pythoncom.com_error:
        return False
    finally:
        pythoncom.CoUninitialize()


def _launch_file_in_local_browser(target_path: Path) -> tuple[bool, bool, str, str]:
    normalized_target_path = target_path.resolve(strict=False)
    if not normalized_target_path.is_file():
        return False, False, "", "目标不是文件"

    if not _has_desktop_session():
        return False, False, "", "当前设备没有可用的桌面浏览器"

    file_url = normalized_target_path.as_uri()
    try:
        if sys.platform == "win32":
            try:
                os.startfile(file_url)  # type: ignore[attr-defined]
                return True, True, "startfile", ""
            except OSError as exc:
                try:
                    popen_service(
                        ["rundll32.exe", "url.dll,FileProtocolHandler", file_url],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    return True, True, "rundll32", ""
                except OSError:
                    pass
                opened = webbrowser.open_new_tab(file_url)
                return bool(opened), True, "webbrowser", "" if opened else str(exc)

        if sys.platform == "darwin":
            popen_service(["open", file_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, True, "open", ""

        opener = shutil.which("xdg-open")
        if opener:
            popen_service([opener, file_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, True, "xdg-open", ""

        opened = webbrowser.open_new_tab(file_url)
        return bool(opened), True, "webbrowser", "" if opened else "浏览器未接受打开请求"
    except OSError as exc:
        return False, True, "", str(exc)


def reveal_scoped_entry(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
) -> dict:
    target_path, resolved = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")

    directory_path = target_path if target_path.is_dir() else target_path.parent
    launched, supported, method, detail = _launch_path_in_file_manager(target_path)
    return RevealEntryResponse(
        ok=launched,
        supported=supported,
        launched=launched,
        method=method,
        detail=detail,
        root=resolved["root"],
        path=resolved["path"],
        absolute_path=resolved["absolute_path"],
        target_path=os.fspath(target_path.resolve(strict=False)),
        directory_path=os.fspath(directory_path.resolve(strict=False)),
    ).model_dump()


def open_scoped_file_in_local_browser(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
) -> dict:
    target_path, resolved = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target_path.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")

    launched, supported, method, detail = _launch_file_in_local_browser(target_path)
    return RevealEntryResponse(
        ok=launched,
        supported=supported,
        launched=launched,
        method=method,
        detail=detail,
        root=resolved["root"],
        path=resolved["path"],
        absolute_path=resolved["absolute_path"],
        target_path=os.fspath(target_path.resolve(strict=False)),
        directory_path=os.fspath(target_path.parent.resolve(strict=False)),
    ).model_dump()
