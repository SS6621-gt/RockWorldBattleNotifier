from __future__ import annotations

import tkinter as tk


class ToastManager:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self._active_toasts: list[tk.Toplevel] = []

    def show(self, title: str, message: str, accent: str = "#1f6feb", duration_ms: int = 3500) -> None:
        toast = tk.Toplevel(self.root)
        toast.overrideredirect(True)
        toast.attributes("-topmost", True)
        toast.configure(bg="#111827")

        container = tk.Frame(toast, bg="#111827", padx=1, pady=1)
        container.pack(fill="both", expand=True)

        body = tk.Frame(container, bg="#1f2937", padx=16, pady=14)
        body.pack(fill="both", expand=True)

        accent_bar = tk.Frame(body, bg=accent, width=5)
        accent_bar.pack(side="left", fill="y", padx=(0, 12))

        text_frame = tk.Frame(body, bg="#1f2937")
        text_frame.pack(side="left", fill="both", expand=True)

        title_label = tk.Label(
            text_frame,
            text=title,
            bg="#1f2937",
            fg="white",
            anchor="w",
            font=("Microsoft YaHei UI", 11, "bold"),
        )
        title_label.pack(fill="x")

        message_label = tk.Label(
            text_frame,
            text=message,
            bg="#1f2937",
            fg="#d1d5db",
            anchor="w",
            justify="left",
            font=("Microsoft YaHei UI", 10),
            wraplength=280,
        )
        message_label.pack(fill="x", pady=(6, 0))

        toast.update_idletasks()
        width = 340
        height = max(92, toast.winfo_reqheight())
        screen_width = toast.winfo_screenwidth()
        screen_height = toast.winfo_screenheight()
        x = screen_width - width - 24
        y = screen_height - height - 48 - len(self._active_toasts) * (height + 12)
        toast.geometry(f"{width}x{height}+{x}+{y}")

        self._active_toasts.append(toast)
        toast.after(duration_ms, lambda: self._dismiss(toast))

    def _dismiss(self, toast: tk.Toplevel) -> None:
        if toast in self._active_toasts:
            self._active_toasts.remove(toast)
        if toast.winfo_exists():
            toast.destroy()
        self._reposition()

    def _reposition(self) -> None:
        for index, toast in enumerate(self._active_toasts):
            toast.update_idletasks()
            width = toast.winfo_width()
            height = toast.winfo_height()
            screen_width = toast.winfo_screenwidth()
            screen_height = toast.winfo_screenheight()
            x = screen_width - width - 24
            y = screen_height - height - 48 - index * (height + 12)
            toast.geometry(f"{width}x{height}+{x}+{y}")

