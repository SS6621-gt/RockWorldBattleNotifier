from __future__ import annotations

import ctypes
import subprocess
import sys
from pathlib import Path


USER32 = ctypes.WinDLL("user32", use_last_error=True)
SHELL32 = ctypes.WinDLL("shell32", use_last_error=True)


def enable_dpi_awareness() -> None:
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        process_per_monitor_dpi_aware = 2
        shcore.SetProcessDpiAwareness(process_per_monitor_dpi_aware)
    except Exception:
        try:
            USER32.SetProcessDPIAware()
        except Exception:
            pass


def is_admin() -> bool:
    try:
        return bool(SHELL32.IsUserAnAdmin())
    except Exception:
        return False


def _build_elevation_command() -> tuple[str, str]:
    if getattr(sys, "frozen", False):
        executable = sys.executable
        arguments = subprocess.list2cmdline(sys.argv[1:])
        return executable, arguments

    script_path = str(Path(sys.argv[0]).resolve())
    executable = sys.executable
    arguments = subprocess.list2cmdline([script_path, *sys.argv[1:]])
    return executable, arguments


def request_admin_and_exit_current() -> bool:
    executable, arguments = _build_elevation_command()
    result = SHELL32.ShellExecuteW(
        None,
        "runas",
        executable,
        arguments,
        str(Path.cwd()),
        1,
    )
    return result > 32


def show_runtime_error(message: str) -> None:
    try:
        USER32.MessageBoxW(None, message, "启动失败", 0x10)
    except Exception:
        pass


def bootstrap_runtime() -> bool:
    enable_dpi_awareness()
    if is_admin():
        return True

    if request_admin_and_exit_current():
        return False

    show_runtime_error("未能获得管理员权限，程序将退出。")
    return False
