from __future__ import annotations

import tkinter as tk


class ToastManager:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self._active_toast: tk.Toplevel | None = None

    def show(self, title: str, message: str, accent: str = "#1f6feb", duration_ms: int = 2500) -> None:
        self._dismiss_active()
        toast = tk.Toplevel(self.root)
        toast.overrideredirect(True)
        toast.attributes("-topmost", True)
        toast.configure(bg="#111827")

        container = tk.Frame(toast, bg="#111827", padx=1, pady=1)
        container.pack(fill="both", expand=True)

        body = tk.Frame(container, bg="#1f2937", padx=12, pady=9)
        body.pack(fill="both", expand=True)

        accent_bar = tk.Frame(body, bg=accent, width=4)
        accent_bar.pack(side="left", fill="y", padx=(0, 10))

        text_frame = tk.Frame(body, bg="#1f2937")
        text_frame.pack(side="left", fill="both", expand=True)

        title_label = tk.Label(
            text_frame,
            text=title,
            bg="#1f2937",
            fg="white",
            anchor="w",
            font=("Microsoft YaHei UI", 10, "bold"),
        )
        title_label.pack(fill="x")

        message_label = tk.Label(
            text_frame,
            text=message,
            bg="#1f2937",
            fg="#d1d5db",
            anchor="w",
            justify="left",
            font=("Microsoft YaHei UI", 9),
            wraplength=220,
        )
        message_label.pack(fill="x", pady=(3, 0))

        toast.update_idletasks()
        width = 280
        height = max(70, toast.winfo_reqheight())
        screen_width = toast.winfo_screenwidth()
        screen_height = toast.winfo_screenheight()
        x = screen_width - width - 16
        y = screen_height - height - 36
        toast.geometry(f"{width}x{height}+{x}+{y}")

        self._active_toast = toast
        toast.after(duration_ms, lambda: self._dismiss(toast))

    def _dismiss(self, toast: tk.Toplevel) -> None:
        if self._active_toast is toast:
            self._active_toast = None
        try:
            if toast.winfo_exists():
                toast.destroy()
        except tk.TclError:
            pass

    def _dismiss_active(self) -> None:
        if self._active_toast is None:
            return
        toast = self._active_toast
        self._active_toast = None
        try:
            if toast.winfo_exists():
                toast.destroy()
        except tk.TclError:
            pass
