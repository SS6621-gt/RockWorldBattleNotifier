from __future__ import annotations

import queue
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

from . import __version__
from .config import load_config
from .logging_utils import configure_logging
from .models import AppEvent, EventKind, GameState, WindowInfo
from .monitor import MonitorService
from .notifications import ToastManager
from .resolution import is_supported_16_9
from .window_capture import list_windows


STATE_LABELS = {
    GameState.IDLE: "未监控",
    GameState.WORLD: "挂机/大世界",
    GameState.BATTLE_PENDING: "疑似进入战斗",
    GameState.BATTLE: "战斗中",
    GameState.UNKNOWN: "未确认",
}


class BattleNotifierApp:
    def __init__(self) -> None:
        self.config = load_config()
        self.log_path = configure_logging(self.config.root_dir)
        self.monitor = MonitorService(self.config)
        self.windows: list[WindowInfo] = []
        self.selected_window: WindowInfo | None = None

        self.root = tk.Tk()
        self.root.title(f"洛克王国世界战斗提醒工具 {__version__}")
        self.root.geometry("900x820")
        self.root.minsize(860, 760)
        self.root.configure(bg="#0f172a")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._syncing_action_options = False
        self.auto_exit_var = tk.BooleanVar(master=self.root, value=False)
        self.fast_detection_var = tk.BooleanVar(master=self.root, value=False)
        self.charge_var = tk.BooleanVar(master=self.root, value=False)
        self.abnormal_var = tk.BooleanVar(master=self.root, value=False)
        self.auto_exit_var.trace_add("write", self._on_auto_exit_toggle)
        self.fast_detection_var.trace_add("write", self._on_fast_detection_toggle)
        self.charge_var.trace_add("write", self._on_charge_toggle)
        self.abnormal_var.trace_add("write", self._on_abnormal_toggle)

        self.toast_manager = ToastManager(self.root)
        self._build_styles()
        self._build_layout()
        self.refresh_windows(initial=True)
        self._poll_events()
        self._refresh_status()

    def _build_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Panel.TFrame", background="#111827")
        style.configure("Card.TFrame", background="#1f2937")
        style.configure("Header.TLabel", background="#111827", foreground="white", font=("Microsoft YaHei UI", 16, "bold"))
        style.configure("Subtle.TLabel", background="#1f2937", foreground="#d1d5db", font=("Microsoft YaHei UI", 10))
        style.configure("Value.TLabel", background="#1f2937", foreground="white", font=("Consolas", 11))
        style.configure("Primary.TButton", font=("Microsoft YaHei UI", 10, "bold"))

    def _build_layout(self) -> None:
        root_frame = ttk.Frame(self.root, style="Panel.TFrame", padding=18)
        root_frame.pack(fill="both", expand=True)

        header = ttk.Frame(root_frame, style="Panel.TFrame")
        header.pack(fill="x")
        ttk.Label(header, text=f"洛克王国世界战斗提醒 {__version__}", style="Header.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="β实验版：支持常见 16:9 分辨率，默认启用录像式连续帧直检；最小化状态不支持识别。",
            style="Subtle.TLabel",
        ).pack(anchor="w", pady=(6, 0))

        controls = ttk.Frame(root_frame, style="Card.TFrame", padding=16)
        controls.pack(fill="x", pady=(16, 12))

        ttk.Label(controls, text="目标窗口", style="Subtle.TLabel").grid(row=0, column=0, sticky="w")
        self.window_combo = ttk.Combobox(controls, state="readonly", width=70)
        self.window_combo.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        self.window_combo.bind("<<ComboboxSelected>>", self._on_window_selected)

        refresh_btn = ttk.Button(controls, text="刷新窗口", command=self.refresh_windows)
        refresh_btn.grid(row=1, column=3, padx=(10, 0), sticky="ew")

        auto_exit_check = ttk.Checkbutton(
            controls,
            text="自动退出（点击逃跑）",
            variable=self.auto_exit_var,
        )
        auto_exit_check.grid(row=2, column=0, columnspan=2, sticky="w", pady=(12, 0))

        auto_exit_hint = ttk.Label(
            controls,
            text="勾选后，检测到战斗会自动点击战斗界面的逃跑按钮，并持续重试。",
            style="Subtle.TLabel",
        )
        auto_exit_hint.grid(row=2, column=2, columnspan=2, sticky="w", padx=(10, 0), pady=(12, 0))


        charge_check = ttk.Checkbutton(
            controls,
            text="自动聚能",
            variable=self.charge_var,
        )
        charge_check.grid(row=3, column=0, columnspan=2, sticky="w", pady=(10, 0))

        charge_hint = ttk.Label(
            controls,
            text="与自动退出互斥；进入战斗后点击左下角聚能，然后等待战斗结束。",
            style="Subtle.TLabel",
        )
        charge_hint.grid(row=3, column=2, columnspan=2, sticky="w", padx=(10, 0), pady=(10, 0))

        abnormal_check = ttk.Checkbutton(
            controls,
            text="异常怪实验",
            variable=self.abnormal_var,
        )
        abnormal_check.grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))

        abnormal_hint = ttk.Label(
            controls,
            text="与自动退出/自动聚能互斥；异常怪持续聚能，普通战斗自动退出。",
            style="Subtle.TLabel",
        )
        abnormal_hint.grid(row=4, column=2, columnspan=2, sticky="w", padx=(10, 0), pady=(10, 0))

        fast_detection_check = ttk.Checkbutton(
            controls,
            text="极速检测",
            variable=self.fast_detection_var,
        )
        fast_detection_check.grid(row=5, column=0, columnspan=2, sticky="w", pady=(10, 0))

        fast_detection_hint = ttk.Label(
            controls,
            text="开启后缩短扫描间隔和连续帧间隔；CPU 占用会增加，可运行中切换。",
            style="Subtle.TLabel",
        )
        fast_detection_hint.grid(row=5, column=2, columnspan=2, sticky="w", padx=(10, 0), pady=(10, 0))

        start_btn = ttk.Button(controls, text="开始监控", command=self.start_monitoring, style="Primary.TButton")
        start_btn.grid(row=6, column=0, pady=(14, 0), sticky="ew")

        stop_btn = ttk.Button(controls, text="停止监控", command=self.stop_monitoring)
        stop_btn.grid(row=6, column=1, padx=(10, 0), pady=(14, 0), sticky="ew")

        open_log_btn = ttk.Button(controls, text="打开日志目录", command=self._open_log_dir)
        open_log_btn.grid(row=6, column=2, padx=(10, 0), pady=(14, 0), sticky="ew")

        controls.columnconfigure(0, weight=1)
        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(2, weight=1)

        status_card = ttk.Frame(root_frame, style="Card.TFrame", padding=16)
        status_card.pack(fill="x", pady=(0, 12))

        self.status_vars = {
            "state": tk.StringVar(value="未监控"),
            "suggested": tk.StringVar(value="-"),
            "auto_exit": tk.StringVar(value="关闭"),
            "fast_detection": tk.StringVar(value="关闭"),
            "charge": tk.StringVar(value="关闭"),
            "abnormal": tk.StringVar(value="关闭"),
            "handhold": tk.StringVar(value="未检测到"),
            "window": tk.StringVar(value="-"),
            "scan": tk.StringVar(value="-"),
            "notify": tk.StringVar(value="-"),
            "action": tk.StringVar(value="-"),
            "scores": tk.StringVar(value="-"),
            "error": tk.StringVar(value="-"),
        }

        labels = [
            ("当前状态", "state"),
            ("本帧判断", "suggested"),
            ("自动退出", "auto_exit"),
            ("极速检测", "fast_detection"),
            ("自动聚能", "charge"),
            ("异常怪实验", "abnormal"),
            ("牵手检测", "handhold"),
            ("绑定窗口", "window"),
            ("最近扫描", "scan"),
            ("最近提醒", "notify"),
            ("最近动作", "action"),
            ("匹配分数", "scores"),
            ("最近错误", "error"),
        ]

        for row_index, (label, key) in enumerate(labels):
            ttk.Label(status_card, text=label, style="Subtle.TLabel").grid(row=row_index, column=0, sticky="nw", pady=(0, 8))
            ttk.Label(status_card, textvariable=self.status_vars[key], style="Value.TLabel").grid(
                row=row_index, column=1, sticky="nw", pady=(0, 8), padx=(18, 0)
            )

        status_card.columnconfigure(1, weight=1)

        log_card = ttk.Frame(root_frame, style="Card.TFrame", padding=16)
        log_card.pack(fill="both", expand=True)
        ttk.Label(log_card, text="运行日志", style="Subtle.TLabel").pack(anchor="w")

        self.log_text = tk.Text(
            log_card,
            bg="#0b1220",
            fg="#d1d5db",
            insertbackground="white",
            font=("Consolas", 10),
            relief="flat",
            height=18,
        )
        self.log_text.pack(fill="both", expand=True, pady=(10, 0))
        self.log_text.configure(state="disabled")
        self._append_log(f"日志文件：{self.log_path}")

    def _on_auto_exit_toggle(self, *_: object) -> None:
        if self._syncing_action_options or not self.auto_exit_var.get():
            return
        self._syncing_action_options = True
        try:
            self.charge_var.set(False)
            self.abnormal_var.set(False)
        finally:
            self._syncing_action_options = False

    def _on_fast_detection_toggle(self, *_: object) -> None:
        self.monitor.set_fast_detection_enabled(self.fast_detection_var.get())

    def _on_charge_toggle(self, *_: object) -> None:
        if self._syncing_action_options or not self.charge_var.get():
            return
        self._syncing_action_options = True
        try:
            self.auto_exit_var.set(False)
            self.abnormal_var.set(False)
        finally:
            self._syncing_action_options = False

    def _on_abnormal_toggle(self, *_: object) -> None:
        if self._syncing_action_options or not self.abnormal_var.get():
            return
        self._syncing_action_options = True
        try:
            self.auto_exit_var.set(False)
            self.charge_var.set(False)
        finally:
            self._syncing_action_options = False

    def refresh_windows(self, initial: bool = False) -> None:
        previous_hwnd = self.selected_window.hwnd if self.selected_window else None
        self.windows = list_windows()
        labels = [window.display_name for window in self.windows]
        self.window_combo["values"] = labels

        if not self.windows:
            self.window_combo.set("")
            self.selected_window = None
            if not initial:
                self._append_log("未找到可监控窗口。")
            return

        selected_index = 0
        if previous_hwnd is not None:
            for index, window in enumerate(self.windows):
                if window.hwnd == previous_hwnd:
                    selected_index = index
                    break

        if initial:
            for index, window in enumerate(self.windows):
                if "洛克王国" in window.title:
                    selected_index = index
                    break

        self.window_combo.current(selected_index)
        self.selected_window = self.windows[selected_index]
        self._append_log(f"窗口列表已刷新，共 {len(self.windows)} 个。")

    def start_monitoring(self) -> None:
        if self.selected_window is None:
            messagebox.showerror("无法开始", "请先选择一个游戏窗口。")
            return
        if self.monitor.is_running():
            messagebox.showinfo("监控中", "监控已经在运行。")
            return

        if (
            not is_supported_16_9(self.selected_window.width, self.selected_window.height)
        ):
            messagebox.showwarning(
                "比例提示",
                "当前窗口不是支持的 16:9 比例。\n当前版本只保证常见 16:9 分辨率可用。",
            )

        auto_exit_enabled = self.auto_exit_var.get()
        fast_detection_enabled = self.fast_detection_var.get()
        charge_enabled = self.charge_var.get()
        abnormal_enabled = self.abnormal_var.get()
        if auto_exit_enabled and charge_enabled:
            auto_exit_enabled = False
            self.auto_exit_var.set(False)
            messagebox.showwarning("功能冲突", "自动聚能和自动退出不能同时开启，已保留自动聚能。")
        if abnormal_enabled and (auto_exit_enabled or charge_enabled):
            auto_exit_enabled = False
            charge_enabled = False
            self.auto_exit_var.set(False)
            self.charge_var.set(False)
            messagebox.showwarning("功能冲突", "异常怪实验和自动退出/自动聚能不能同时开启，已保留异常怪实验。")
        self.monitor.start(
            self.selected_window,
            auto_exit_enabled=auto_exit_enabled,
            charge_enabled=charge_enabled,
            abnormal_enabled=abnormal_enabled,
            fast_detection_enabled=fast_detection_enabled,
        )
        mode_text = "自动退出：开" if auto_exit_enabled else "自动退出：关"
        fast_text = "极速检测：开" if fast_detection_enabled else "极速检测：关"
        charge_text = "自动聚能：开" if charge_enabled else "自动聚能：关"
        abnormal_text = "异常怪实验：开" if abnormal_enabled else "异常怪实验：关"
        self._append_log(
            f"已启动监控：{self.selected_window.display_name}，{mode_text}，{fast_text}，{charge_text}，{abnormal_text}"
        )

    def stop_monitoring(self) -> None:
        if not self.monitor.is_running():
            self._append_log("监控当前未运行。")
            return
        self.monitor.stop()
        self._append_log("已手动停止监控。")

    def _on_window_selected(self, _: object) -> None:
        index = self.window_combo.current()
        if index < 0 or index >= len(self.windows):
            return
        self.selected_window = self.windows[index]
        self._append_log(f"已选择窗口：{self.selected_window.display_name}")

    def _refresh_status(self) -> None:
        snapshot = self.monitor.get_snapshot()
        self.status_vars["state"].set(STATE_LABELS.get(snapshot.state, snapshot.state))
        self.status_vars["suggested"].set(STATE_LABELS.get(snapshot.suggested_state, snapshot.suggested_state))
        self.status_vars["auto_exit"].set("开启" if snapshot.auto_exit_enabled else "关闭")
        self.status_vars["fast_detection"].set("开启" if snapshot.fast_detection_enabled else "关闭")
        if not snapshot.charge_enabled:
            charge_text = "关闭"
        elif snapshot.charge_selected is True:
            charge_text = "持续点击中"
        elif snapshot.charge_selected is False:
            charge_text = "等待点击"
        else:
            charge_text = "等待战斗"
        self.status_vars["charge"].set(charge_text)
        if not snapshot.abnormal_enabled:
            abnormal_text = "关闭"
        elif snapshot.abnormal_recovered:
            abnormal_text = "保护解除：继续聚能"
        elif snapshot.abnormal_battle_active is True:
            abnormal_text = "异常怪：持续聚能"
        elif snapshot.abnormal_battle_active is False:
            abnormal_text = "普通怪：自动退出"
        elif snapshot.state == GameState.BATTLE:
            abnormal_text = "判定中"
        else:
            abnormal_text = "等待战斗"
        self.status_vars["abnormal"].set(abnormal_text)
        self.status_vars["handhold"].set("检测到" if snapshot.handhold_visible else "未检测到")

        self.status_vars["window"].set(snapshot.window_title or "-")
        self.status_vars["scan"].set(f"{snapshot.last_scan_at} / 第 {snapshot.scan_count} 次")
        self.status_vars["notify"].set(snapshot.last_notification_at)
        self.status_vars["action"].set(snapshot.last_action_at)
        self.status_vars["scores"].set(self._format_scores(snapshot.scores))
        self.status_vars["error"].set(snapshot.last_error or "-")
        self.root.after(400, self._refresh_status)

    def _poll_events(self) -> None:
        while True:
            try:
                event = self.monitor.events.get_nowait()
            except queue.Empty:
                break
            self._handle_event(event)
        self.root.after(150, self._poll_events)

    def _handle_event(self, event: AppEvent) -> None:
        if event.kind == EventKind.NOTIFY:
            accent = "#dc2626" if "战斗" in event.title and "结束" not in event.title else "#16a34a"
            if event.title == "仍在战斗中":
                accent = "#f59e0b"
            if event.title == "牵手检测":
                accent = "#2563eb"
            self.toast_manager.show(event.title, event.message, accent=accent)
            self._append_log(f"{event.title}：{event.message}")
            return
        self._append_log(event.message)

    def _format_scores(self, scores: dict[str, float]) -> str:
        if not scores:
            return "-"
        parts = [f"{name}={value:.2f}" for name, value in scores.items()]
        return " | ".join(parts)

    def _append_log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.insert("end", f"[{timestamp}] {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _open_log_dir(self) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        import os

        os.startfile(self.log_path.parent)

    def _on_close(self) -> None:
        if self.monitor.is_running():
            self.monitor.stop()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def launch_app() -> None:
    BattleNotifierApp().run()

