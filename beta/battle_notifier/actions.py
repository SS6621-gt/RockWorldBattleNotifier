from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

import win32api
import win32con
import win32gui

from .resolution import scale_relative_point
from .window_capture import get_client_rect


INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

ULONG_PTR = wintypes.WPARAM
USER32 = ctypes.WinDLL("user32", use_last_error=True)


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("union",)
    _fields_ = [("type", wintypes.DWORD), ("union", INPUTUNION)]


def _normalize_axis(value: int, origin: int, span: int) -> int:
    if span <= 1:
        raise RuntimeError("屏幕尺寸异常，无法归一化鼠标坐标。")
    return round((value - origin) * 65535 / (span - 1))


def _virtual_screen_metrics() -> tuple[int, int, int, int]:
    left = USER32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    top = USER32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    width = USER32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    height = USER32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    return left, top, width, height


def _build_mouse_input(flags: int, x: int, y: int) -> INPUT:
    return INPUT(
        type=INPUT_MOUSE,
        mi=MOUSEINPUT(
            dx=x,
            dy=y,
            mouseData=0,
            dwFlags=flags,
            time=0,
            dwExtraInfo=0,
        ),
    )


def _send_inputs(*inputs: INPUT) -> None:
    payload = (INPUT * len(inputs))(*inputs)
    sent = USER32.SendInput(len(payload), payload, ctypes.sizeof(INPUT))
    if sent != len(payload):
        raise ctypes.WinError(ctypes.get_last_error())


class WindowActionExecutor:
    def __init__(
        self,
        focus_delay_ms: int = 120,
        post_click_delay_ms: int = 80,
        restore_cursor: bool = True,
    ) -> None:
        self.focus_delay_ms = focus_delay_ms
        self.post_click_delay_ms = post_click_delay_ms
        self.restore_cursor = restore_cursor

    def click_client_point(self, hwnd: int, point: tuple[float, float]) -> tuple[int, int]:
        if not win32gui.IsWindow(hwnd):
            raise RuntimeError("目标窗口不存在，无法执行自动点击。")

        rect = get_client_rect(hwnd)
        client_width = rect[2] - rect[0]
        client_height = rect[3] - rect[1]
        client_x, client_y = scale_relative_point(point, client_width, client_height)
        screen_x = rect[0] + client_x
        screen_y = rect[1] + client_y
        original_cursor = win32api.GetCursorPos()
        virtual_left, virtual_top, virtual_width, virtual_height = _virtual_screen_metrics()
        target_x = _normalize_axis(screen_x, virtual_left, virtual_width)
        target_y = _normalize_axis(screen_y, virtual_top, virtual_height)
        original_x = _normalize_axis(original_cursor[0], virtual_left, virtual_width)
        original_y = _normalize_axis(original_cursor[1], virtual_top, virtual_height)
        move_flags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK

        try:
            try:
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                win32gui.BringWindowToTop(hwnd)
                win32gui.SetForegroundWindow(hwnd)
            except win32gui.error:
                pass

            time.sleep(max(0.03, self.focus_delay_ms / 1000.0))
            _send_inputs(
                _build_mouse_input(move_flags, target_x, target_y),
                _build_mouse_input(MOUSEEVENTF_LEFTDOWN, 0, 0),
                _build_mouse_input(MOUSEEVENTF_LEFTUP, 0, 0),
            )
            time.sleep(max(0.02, self.post_click_delay_ms / 1000.0))
        finally:
            if self.restore_cursor:
                _send_inputs(_build_mouse_input(move_flags, original_x, original_y))

        return screen_x, screen_y
