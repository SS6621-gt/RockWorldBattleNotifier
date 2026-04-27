from __future__ import annotations

import ctypes
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import psutil
import win32con
import win32gui
import win32process
import win32ui


PW_CLIENTONLY = 0x00000001
PW_RENDERFULLCONTENT = 0x00000002
USER32 = ctypes.WinDLL("user32", use_last_error=True)


@dataclass(frozen=True)
class ProbeWindowInfo:
    hwnd: int
    title: str
    process_name: str
    is_visible: bool
    is_minimized: bool
    client_width: int
    client_height: int

    @property
    def state_text(self) -> str:
        if self.is_minimized:
            return "最小化"
        if self.is_visible:
            return "可见"
        return "隐藏"

    @property
    def display_name(self) -> str:
        return f"{self.title} [{self.process_name}] ({self.client_width}x{self.client_height}, {self.state_text})"


@dataclass(frozen=True)
class CaptureAnalysis:
    width: int
    height: int
    mean_luma: float
    std_luma: float
    min_luma: int
    max_luma: int
    edge_ratio: float
    is_probably_blank: bool
    summary: str


def _is_candidate_window(hwnd: int) -> bool:
    title = win32gui.GetWindowText(hwnd).strip()
    if not title:
        return False
    ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    if ex_style & win32con.WS_EX_TOOLWINDOW:
        return False
    owner = win32gui.GetWindow(hwnd, win32con.GW_OWNER)
    if owner:
        return False
    if not win32gui.IsWindow(hwnd):
        return False
    return True


def get_probe_window_info(hwnd: int) -> ProbeWindowInfo:
    if not win32gui.IsWindow(hwnd):
        raise RuntimeError("目标窗口不存在。")

    title = win32gui.GetWindowText(hwnd).strip()
    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    process_name = psutil.Process(pid).name()
    client_left, client_top, client_right, client_bottom = win32gui.GetClientRect(hwnd)
    client_width = max(0, client_right - client_left)
    client_height = max(0, client_bottom - client_top)

    return ProbeWindowInfo(
        hwnd=hwnd,
        title=title,
        process_name=process_name,
        is_visible=bool(win32gui.IsWindowVisible(hwnd)),
        is_minimized=bool(win32gui.IsIconic(hwnd)),
        client_width=client_width,
        client_height=client_height,
    )


def list_probe_windows() -> list[ProbeWindowInfo]:
    windows: list[ProbeWindowInfo] = []

    def callback(hwnd: int, _: int) -> bool:
        if not _is_candidate_window(hwnd):
            return True
        try:
            info = get_probe_window_info(hwnd)
        except Exception:
            return True
        if info.client_width <= 0 or info.client_height <= 0:
            return True
        windows.append(info)
        return True

    win32gui.EnumWindows(callback, 0)
    windows.sort(key=lambda item: item.display_name.lower())
    return windows


def _bitmap_to_bgr(bitmap: win32ui.CBitmap, width: int, height: int) -> np.ndarray:
    raw = bitmap.GetBitmapBits(True)
    frame = np.frombuffer(raw, dtype=np.uint8).reshape((height, width, 4))
    return cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)


def capture_window_printwindow(hwnd: int, client_only: bool = True) -> tuple[bool, np.ndarray]:
    info = get_probe_window_info(hwnd)
    width = info.client_width
    height = info.client_height
    if width <= 0 or height <= 0:
        raise RuntimeError("窗口客户端尺寸异常，无法直抓。")

    hwnd_dc = win32gui.GetWindowDC(hwnd)
    if not hwnd_dc:
        raise RuntimeError("无法获取窗口 DC。")

    mfc_dc = None
    save_dc = None
    bitmap = None
    try:
        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
        save_dc.SelectObject(bitmap)

        flags = PW_RENDERFULLCONTENT
        if client_only:
            flags |= PW_CLIENTONLY

        result = bool(USER32.PrintWindow(hwnd, save_dc.GetSafeHdc(), flags))
        frame = _bitmap_to_bgr(bitmap, width, height)
        return result, frame
    finally:
        if bitmap is not None:
            win32gui.DeleteObject(bitmap.GetHandle())
        if save_dc is not None:
            save_dc.DeleteDC()
        if mfc_dc is not None:
            mfc_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hwnd_dc)


def analyze_frame(frame: np.ndarray) -> CaptureAnalysis:
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 60, 180)
    mean_luma = float(gray.mean())
    std_luma = float(gray.std())
    min_luma = int(gray.min())
    max_luma = int(gray.max())
    edge_ratio = float((edges > 0).mean())

    is_probably_blank = std_luma < 6.0 and edge_ratio < 0.004
    if is_probably_blank:
        summary = "疑似空白/黑屏/无效帧"
    else:
        summary = "看起来像有效画面"

    return CaptureAnalysis(
        width=int(frame.shape[1]),
        height=int(frame.shape[0]),
        mean_luma=mean_luma,
        std_luma=std_luma,
        min_luma=min_luma,
        max_luma=max_luma,
        edge_ratio=edge_ratio,
        is_probably_blank=is_probably_blank,
        summary=summary,
    )


def save_capture(frame: np.ndarray, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), frame):
        raise RuntimeError(f"保存截图失败：{path}")
    return path

