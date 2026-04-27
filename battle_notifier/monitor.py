from __future__ import annotations

import logging
import queue
import threading
import time
from datetime import datetime

from .actions import WindowActionExecutor
from .detection import TemplateDetector
from .models import AppConfig, AppEvent, EventKind, GameState, MonitorSnapshot, WindowInfo
from .window_capture import WindowCapture


LOGGER = logging.getLogger(__name__)


def _timestamp() -> str:
    return datetime.now().strftime("%H:%M:%S")


class StateTracker:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.state = GameState.IDLE
        self.world_streak = 0
        self.battle_streak = 0
        self.pending_since: float | None = None
        self.pending_origin = GameState.IDLE

    def advance(self, suggested_state: GameState, now: float) -> tuple[GameState, str | None]:
        event: str | None = None

        if suggested_state == GameState.BATTLE:
            self.battle_streak += 1
            self.world_streak = 0
            if self.battle_streak >= self.config.monitor.battle_confirm_frames and self.state != GameState.BATTLE:
                previous = self.state
                self.state = GameState.BATTLE
                self.pending_since = None
                self.pending_origin = GameState.IDLE
                if previous != GameState.BATTLE:
                    event = "battle_started"
            return self.state, event

        if suggested_state == GameState.WORLD:
            self.world_streak += 1
            self.battle_streak = 0
            if self.world_streak >= self.config.monitor.world_confirm_frames and self.state != GameState.WORLD:
                previous = self.state
                self.state = GameState.WORLD
                self.pending_since = None
                self.pending_origin = GameState.IDLE
                if previous == GameState.BATTLE:
                    event = "battle_ended"
                elif previous in {GameState.IDLE, GameState.BATTLE_PENDING}:
                    event = "world_ready"
            return self.state, event

        if suggested_state == GameState.BATTLE_PENDING:
            self.world_streak = 0
            self.battle_streak = 0
            if self.state in {GameState.IDLE, GameState.WORLD}:
                self.pending_origin = self.state
                self.state = GameState.BATTLE_PENDING
                if self.pending_since is None:
                    self.pending_since = now
                    event = "battle_pending"
            return self.state, event

        self.world_streak = 0
        self.battle_streak = 0
        if self.state == GameState.BATTLE_PENDING and self.pending_since is not None:
            if now - self.pending_since >= self.config.monitor.pending_timeout_sec:
                self.state = self.pending_origin
                self.pending_since = None
                self.pending_origin = GameState.IDLE
        return self.state, event


class MonitorService:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.events: queue.Queue[AppEvent] = queue.Queue()
        self.snapshot = MonitorSnapshot()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._window_info: WindowInfo | None = None
        self._auto_exit_enabled = False

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, window_info: WindowInfo, auto_exit_enabled: bool = False) -> None:
        if self.is_running():
            raise RuntimeError("监控已在运行中。")
        self._window_info = window_info
        self._auto_exit_enabled = auto_exit_enabled
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="battle-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self._thread = None
        with self._lock:
            self.snapshot.state = GameState.IDLE

    def get_snapshot(self) -> MonitorSnapshot:
        with self._lock:
            return MonitorSnapshot(
                window_title=self.snapshot.window_title,
                window_size=self.snapshot.window_size,
                state=self.snapshot.state,
                suggested_state=self.snapshot.suggested_state,
                auto_exit_enabled=self.snapshot.auto_exit_enabled,
                scan_count=self.snapshot.scan_count,
                last_scan_at=self.snapshot.last_scan_at,
                last_notification_at=self.snapshot.last_notification_at,
                last_action_at=self.snapshot.last_action_at,
                scores=dict(self.snapshot.scores),
                last_error=self.snapshot.last_error,
            )

    def _push_event(self, event: AppEvent) -> None:
        self.events.put(event)
        if event.kind in {EventKind.LOG, EventKind.ERROR}:
            level = logging.ERROR if event.kind == EventKind.ERROR else logging.INFO
            LOGGER.log(level, event.message)

    def _set_snapshot(self, **kwargs: object) -> None:
        with self._lock:
            for key, value in kwargs.items():
                setattr(self.snapshot, key, value)

    def _notify(self, title: str, message: str, kind: EventKind = EventKind.NOTIFY) -> None:
        now_text = _timestamp()
        self._set_snapshot(last_notification_at=now_text)
        self._push_event(AppEvent(kind=kind, title=title, message=message))

    def _attempt_auto_exit(self, action_executor: WindowActionExecutor, hwnd: int, confirm_visible: bool) -> None:
        point = self.config.actions.confirm_button_point if confirm_visible else self.config.actions.exit_button_point
        action_name = "确认退出" if confirm_visible else "退出按钮"
        screen_x, screen_y = action_executor.click_client_point(hwnd, point)
        now_text = _timestamp()
        self._set_snapshot(last_action_at=now_text)
        self._push_event(
            AppEvent(
                kind=EventKind.LOG,
                message=f"已点击{action_name}，屏幕坐标=({screen_x}, {screen_y})。",
            )
        )

    def _run(self) -> None:
        assert self._window_info is not None
        detector = TemplateDetector(self.config)
        tracker = StateTracker(self.config)
        capture = WindowCapture()
        action_executor = WindowActionExecutor(
            focus_delay_ms=self.config.actions.focus_delay_ms,
            post_click_delay_ms=self.config.actions.post_click_delay_ms,
            restore_cursor=self.config.actions.restore_cursor,
        )
        last_repeat_at = 0.0
        last_auto_exit_at = 0.0
        confirm_grace_until = 0.0
        scan_count = 0

        self._set_snapshot(
            window_title=self._window_info.display_name,
            window_size=f"{self._window_info.width}x{self._window_info.height}",
            state=GameState.IDLE,
            suggested_state=GameState.UNKNOWN,
            auto_exit_enabled=self._auto_exit_enabled,
            scan_count=0,
            last_scan_at="-",
            last_notification_at="-",
            last_action_at="-",
            scores={},
            last_error="",
        )
        self._push_event(AppEvent(kind=EventKind.LOG, message=f"开始监控：{self._window_info.display_name}"))
        if self._auto_exit_enabled:
            self._push_event(AppEvent(kind=EventKind.LOG, message="自动退出已开启：检测到战斗后会尝试点击逃跑按钮。"))

        if (
            self._window_info.width != self.config.window.required_width
            or self._window_info.height != self.config.window.required_height
        ):
            self._push_event(
                AppEvent(
                    kind=EventKind.ERROR,
                    message=(
                        "当前窗口分辨率不是 1600x900，检测仍会继续，但识别准确率可能下降。"
                    ),
                )
            )

        try:
            while not self._stop_event.is_set():
                started_at = time.monotonic()
                try:
                    frame = capture.capture(self._window_info.hwnd)
                    assessment = detector.classify_frame(frame)
                    confirm_visible = detector.template_matches("confirm_exit_dialog", assessment.scores)
                    stable_state, tracker_event = tracker.advance(assessment.suggested_state, started_at)
                    scan_count += 1
                    self._set_snapshot(
                        state=stable_state,
                        suggested_state=assessment.suggested_state,
                        scan_count=scan_count,
                        last_scan_at=_timestamp(),
                        scores=assessment.scores,
                        last_error="",
                    )

                    if tracker_event == "battle_started":
                        self._push_event(AppEvent(kind=EventKind.LOG, message="检测到进入战斗。"))
                        if self._auto_exit_enabled:
                            last_auto_exit_at = started_at
                            try:
                                self._attempt_auto_exit(action_executor, self._window_info.hwnd, confirm_visible=confirm_visible)
                                if confirm_visible:
                                    confirm_grace_until = started_at + self.config.actions.post_confirm_grace_sec
                                self._notify("进入战斗", "检测到进入战斗，已尝试自动退出。")
                            except Exception as exc:
                                self._push_event(AppEvent(kind=EventKind.ERROR, message=f"自动退出失败：{exc}"))
                                self._notify("进入战斗", "检测到进入战斗，请及时处理。")
                        else:
                            self._notify("进入战斗", "检测到进入战斗，请及时处理。")
                        last_repeat_at = started_at
                    elif tracker_event == "battle_ended":
                        confirm_grace_until = 0.0
                        self._push_event(AppEvent(kind=EventKind.LOG, message="检测到战斗结束，已回到大世界。"))
                        self._notify("战斗结束", "战斗已结束，已回到挂机界面。")
                    elif tracker_event == "battle_pending":
                        self._push_event(AppEvent(kind=EventKind.LOG, message="检测到大世界 UI 消失，进入战斗转场判定。"))
                    elif tracker_event == "world_ready":
                        self._push_event(AppEvent(kind=EventKind.LOG, message="当前处于挂机/大世界状态。"))

                    if stable_state == GameState.BATTLE:
                        if (
                            self._auto_exit_enabled
                            and started_at >= confirm_grace_until
                            and started_at - last_auto_exit_at >= self.config.actions.auto_exit_retry_sec
                        ):
                            last_auto_exit_at = started_at
                            try:
                                self._attempt_auto_exit(action_executor, self._window_info.hwnd, confirm_visible=confirm_visible)
                                if confirm_visible:
                                    confirm_grace_until = started_at + self.config.actions.post_confirm_grace_sec
                            except Exception as exc:
                                self._push_event(AppEvent(kind=EventKind.ERROR, message=f"自动退出失败：{exc}"))
                        if started_at - last_repeat_at >= self.config.monitor.repeat_notify_sec:
                            if self._auto_exit_enabled:
                                self._notify("仍在战斗中", "当前仍在战斗中，程序会继续尝试自动退出。")
                            else:
                                self._notify("仍在战斗中", "当前仍在战斗中，请及时处理。")
                            last_repeat_at = started_at

                except Exception as exc:  # pragma: no cover - runtime safety path
                    message = f"监控轮询失败：{exc}"
                    self._set_snapshot(last_error=message, last_scan_at=_timestamp())
                    self._push_event(AppEvent(kind=EventKind.ERROR, message=message))

                elapsed = time.monotonic() - started_at
                sleep_for = max(0.05, self.config.monitor.scan_interval_sec - elapsed)
                self._stop_event.wait(timeout=sleep_for)
        finally:
            capture.close()
            self._push_event(AppEvent(kind=EventKind.LOG, message="监控已停止。"))
