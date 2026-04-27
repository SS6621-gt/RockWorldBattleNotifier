from __future__ import annotations

import ctypes
from typing import Callable

import cv2
import mss
import numpy as np
import psutil
import win32con
import win32gui
import win32process

from .models import WindowInfo


def _is_alt_tab_window(hwnd: int) -> bool:
    if not win32gui.IsWindowVisible(hwnd):
        return False
    if win32gui.IsIconic(hwnd):
        return False
    title = win32gui.GetWindowText(hwnd).strip()
    if not title:
        return False
    ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    if ex_style & win32con.WS_EX_TOOLWINDOW:
        return False
    owner = win32gui.GetWindow(hwnd, win32con.GW_OWNER)
    if owner:
        return False
    return True


def get_client_rect(hwnd: int) -> tuple[int, int, int, int]:
    if not win32gui.IsWindow(hwnd):
        raise RuntimeError("目标窗口不存在。")
    if win32gui.IsIconic(hwnd):
        raise RuntimeError("目标窗口已最小化，无法继续截图。")

    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    left_top = win32gui.ClientToScreen(hwnd, (left, top))
    right_bottom = win32gui.ClientToScreen(hwnd, (right, bottom))
    return left_top[0], left_top[1], right_bottom[0], right_bottom[1]


def list_windows() -> list[WindowInfo]:
    windows: list[WindowInfo] = []

    def callback(hwnd: int, _: int) -> bool:
        if not _is_alt_tab_window(hwnd):
            return True
        try:
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            process_name = psutil.Process(pid).name()
            client_rect = get_client_rect(hwnd)
        except Exception:
            return True

        width = client_rect[2] - client_rect[0]
        height = client_rect[3] - client_rect[1]
        if width <= 0 or height <= 0:
            return True

        windows.append(
            WindowInfo(
                hwnd=hwnd,
                title=win32gui.GetWindowText(hwnd).strip(),
                process_name=process_name,
                client_rect=client_rect,
            )
        )
        return True

    win32gui.EnumWindows(callback, 0)
    windows.sort(key=lambda item: item.display_name.lower())
    return windows


class WindowCapture:
    def __init__(self) -> None:
        self._mss = mss.mss()
        self._dwm_flush = ctypes.windll.dwmapi.DwmFlush

    def close(self) -> None:
        self._mss.close()

    def capture(self, hwnd: int) -> np.ndarray:
        rect = get_client_rect(hwnd)
        width = rect[2] - rect[0]
        height = rect[3] - rect[1]
        if width <= 0 or height <= 0:
            raise RuntimeError("目标窗口尺寸异常。")

        self._dwm_flush()
        raw = self._mss.grab(
            {
                "left": rect[0],
                "top": rect[1],
                "width": width,
                "height": height,
            }
        )
        frame = np.array(raw, dtype=np.uint8)
        return cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)

