from __future__ import annotations

from datetime import datetime
from pathlib import Path
import os
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from battle_notifier.direct_capture import (
    analyze_frame,
    capture_window_printwindow,
    get_probe_window_info,
    list_probe_windows,
    save_capture,
)
from battle_notifier.paths import get_app_paths
from battle_notifier.runtime import bootstrap_runtime, enable_dpi_awareness


OUTPUT_DIR = get_app_paths().writable_root / "probe_outputs"


class WindowCaptureProbeApp:
    def __init__(self) -> None:
        self.windows = []
        self.selected_hwnd: int | None = None
        self.preview_image: ImageTk.PhotoImage | None = None

        self.root = tk.Tk()
        self.root.title("窗口直抓验证版")
        self.root.geometry("1040x760")
        self.root.minsize(980, 700)
        self.root.configure(bg="#0b1220")

        self._build_styles()
        self._build_layout()
        self.refresh_windows(initial=True)

    def _build_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Panel.TFrame", background="#111827")
        style.configure("Card.TFrame", background="#1f2937")
        style.configure("Header.TLabel", background="#111827", foreground="white", font=("Microsoft YaHei UI", 16, "bold"))
        style.configure("Subtle.TLabel", background="#1f2937", foreground="#d1d5db", font=("Microsoft YaHei UI", 10))
        style.configure("Value.TLabel", background="#1f2937", foreground="white", font=("Consolas", 10))

    def _build_layout(self) -> None:
        root_frame = ttk.Frame(self.root, style="Panel.TFrame", padding=18)
        root_frame.pack(fill="both", expand=True)

        header = ttk.Frame(root_frame, style="Panel.TFrame")
        header.pack(fill="x")
        ttk.Label(header, text="窗口直抓验证版", style="Header.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="用于验证游戏窗口在可见、被遮挡、最小化三种状态下，是否还能直接抓到有效画面。",
            style="Subtle.TLabel",
        ).pack(anchor="w", pady=(6, 0))

        controls = ttk.Frame(root_frame, style="Card.TFrame", padding=16)
        controls.pack(fill="x", pady=(16, 12))

        ttk.Label(controls, text="目标窗口", style="Subtle.TLabel").grid(row=0, column=0, sticky="w")
        self.window_combo = ttk.Combobox(controls, state="readonly", width=78)
        self.window_combo.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        self.window_combo.bind("<<ComboboxSelected>>", self._on_window_selected)

        ttk.Button(controls, text="刷新窗口", command=self.refresh_windows).grid(row=1, column=3, sticky="ew", padx=(10, 0))

        ttk.Button(controls, text="抓取一帧（直抓）", command=self.capture_once).grid(row=2, column=0, sticky="ew", pady=(14, 0))
        ttk.Button(controls, text="打开输出目录", command=self._open_output_dir).grid(row=2, column=1, sticky="ew", padx=(10, 0), pady=(14, 0))

        ttk.Label(
            controls,
            text="测试方法：先窗口可见抓一次，再遮挡抓一次，再最小化抓一次，观察结果图片和下方分析。",
            style="Subtle.TLabel",
        ).grid(row=2, column=2, columnspan=2, sticky="w", padx=(12, 0), pady=(14, 0))

        for index in range(4):
            controls.columnconfigure(index, weight=1)

        summary = ttk.Frame(root_frame, style="Card.TFrame", padding=16)
        summary.pack(fill="x", pady=(0, 12))

        self.info_vars = {
            "state": tk.StringVar(value="-"),
            "size": tk.StringVar(value="-"),
            "path": tk.StringVar(value="-"),
            "analysis": tk.StringVar(value="-"),
        }

        rows = [
            ("窗口状态", "state"),
            ("客户端尺寸", "size"),
            ("最近输出", "path"),
            ("分析结论", "analysis"),
        ]
        for row_index, (label, key) in enumerate(rows):
            ttk.Label(summary, text=label, style="Subtle.TLabel").grid(row=row_index, column=0, sticky="nw", pady=(0, 8))
            ttk.Label(summary, textvariable=self.info_vars[key], style="Value.TLabel").grid(
                row=row_index, column=1, sticky="nw", padx=(18, 0), pady=(0, 8)
            )
        summary.columnconfigure(1, weight=1)

        content = ttk.Frame(root_frame, style="Panel.TFrame")
        content.pack(fill="both", expand=True)
        content.columnconfigure(0, weight=3)
        content.columnconfigure(1, weight=2)
        content.rowconfigure(0, weight=1)

        preview_card = ttk.Frame(content, style="Card.TFrame", padding=16)
        preview_card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        ttk.Label(preview_card, text="最近截图预览", style="Subtle.TLabel").pack(anchor="w")
        self.preview_label = tk.Label(preview_card, bg="#0b1220", relief="flat")
        self.preview_label.pack(fill="both", expand=True, pady=(10, 0))

        log_card = ttk.Frame(content, style="Card.TFrame", padding=16)
        log_card.grid(row=0, column=1, sticky="nsew")
        ttk.Label(log_card, text="验证日志", style="Subtle.TLabel").pack(anchor="w")
        self.log_text = tk.Text(
            log_card,
            bg="#0b1220",
            fg="#d1d5db",
            insertbackground="white",
            font=("Consolas", 10),
            relief="flat",
        )
        self.log_text.pack(fill="both", expand=True, pady=(10, 0))
        self.log_text.configure(state="disabled")
        self._append_log("建议按顺序测试：可见 -> 被遮挡 -> 最小化。")

    def refresh_windows(self, initial: bool = False) -> None:
        previous = self.selected_hwnd
        self.windows = list_probe_windows()
        labels = [window.display_name for window in self.windows]
        self.window_combo["values"] = labels

        if not self.windows:
            self.window_combo.set("")
            self.selected_hwnd = None
            self._append_log("未找到可测试窗口。")
            return

        index = 0
        if previous is not None:
            for idx, window in enumerate(self.windows):
                if window.hwnd == previous:
                    index = idx
                    break
        elif initial:
            for idx, window in enumerate(self.windows):
                if "洛克王国" in window.title:
                    index = idx
                    break

        self.window_combo.current(index)
        self.selected_hwnd = self.windows[index].hwnd
        self._update_window_info()
        self._append_log(f"窗口列表已刷新，共 {len(self.windows)} 个。")

    def _on_window_selected(self, _: object) -> None:
        index = self.window_combo.current()
        if index < 0 or index >= len(self.windows):
            return
        self.selected_hwnd = self.windows[index].hwnd
        self._update_window_info()
        self._append_log(f"已选择窗口：{self.windows[index].display_name}")

    def _update_window_info(self) -> None:
        if self.selected_hwnd is None:
            self.info_vars["state"].set("-")
            self.info_vars["size"].set("-")
            return
        try:
            info = get_probe_window_info(self.selected_hwnd)
        except Exception as exc:
            self.info_vars["state"].set(f"读取失败：{exc}")
            self.info_vars["size"].set("-")
            return
        self.info_vars["state"].set(info.state_text)
        self.info_vars["size"].set(f"{info.client_width}x{info.client_height}")

    def capture_once(self) -> None:
        if self.selected_hwnd is None:
            self._append_log("请先选择一个窗口。")
            return

        try:
            info = get_probe_window_info(self.selected_hwnd)
            ok, frame = capture_window_printwindow(self.selected_hwnd, client_only=True)
            analysis = analyze_frame(frame)
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"probe_{timestamp}_{info.process_name}_{info.state_text}.png"
            output_path = save_capture(frame, OUTPUT_DIR / filename)
        except Exception as exc:
            self._append_log(f"抓图失败：{exc}")
            self.info_vars["analysis"].set(f"失败：{exc}")
            return

        self.info_vars["state"].set(info.state_text)
        self.info_vars["size"].set(f"{info.client_width}x{info.client_height}")
        self.info_vars["path"].set(str(output_path))
        self.info_vars["analysis"].set(
            f"PrintWindow={'成功' if ok else '失败'} / {analysis.summary} / "
            f"mean={analysis.mean_luma:.1f}, std={analysis.std_luma:.1f}, edge={analysis.edge_ratio:.4f}"
        )
        self._update_preview(output_path)
        self._append_log(
            f"[{info.state_text}] PrintWindow={'成功' if ok else '失败'} "
            f"size={analysis.width}x{analysis.height} "
            f"mean={analysis.mean_luma:.1f} std={analysis.std_luma:.1f} "
            f"edge={analysis.edge_ratio:.4f} -> {analysis.summary}"
        )

    def _update_preview(self, image_path: Path) -> None:
        image = Image.open(image_path)
        image.thumbnail((620, 420))
        self.preview_image = ImageTk.PhotoImage(image)
        self.preview_label.configure(image=self.preview_image)

    def _open_output_dir(self) -> None:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(OUTPUT_DIR)

    def _append_log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{timestamp}] {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    enable_dpi_awareness()
    WindowCaptureProbeApp().run()


if __name__ == "__main__":
    if bootstrap_runtime():
        main()

