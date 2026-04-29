from __future__ import annotations

import logging
import queue
import threading
import time
from datetime import datetime

from .actions import WindowActionExecutor
from .abnormal_logic import resolve_abnormal_battle_state
from .detection import TemplateDetector
from .models import AppConfig, AppEvent, EventKind, GameState, MonitorSnapshot, WindowInfo
from .resolution import is_supported_16_9
from .window_capture import WindowCapture, is_window_minimized


LOGGER = logging.getLogger(__name__)
CONFIRM_YES_WITHIN_DIALOG = (548 / 840, 452 / 470)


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
        self._charge_enabled = False
        self._abnormal_enabled = False

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(
        self,
        window_info: WindowInfo,
        auto_exit_enabled: bool = False,
        charge_enabled: bool = False,
        abnormal_enabled: bool = False,
    ) -> None:
        if self.is_running():
            raise RuntimeError("监控已在运行中。")
        self._window_info = window_info
        self._abnormal_enabled = abnormal_enabled
        self._charge_enabled = charge_enabled and not abnormal_enabled
        self._auto_exit_enabled = auto_exit_enabled and not charge_enabled and not abnormal_enabled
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
                charge_enabled=self.snapshot.charge_enabled,
                charge_selected=self.snapshot.charge_selected,
                abnormal_enabled=self.snapshot.abnormal_enabled,
                abnormal_battle_active=self.snapshot.abnormal_battle_active,
                abnormal_recovered=self.snapshot.abnormal_recovered,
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

    def _attempt_auto_exit(
        self,
        action_executor: WindowActionExecutor,
        hwnd: int,
        confirm_visible: bool,
        override_point: tuple[float, float] | None = None,
    ) -> None:
        point = override_point or (
            self.config.actions.confirm_button_point if confirm_visible else self.config.actions.exit_button_point
        )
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

    def _attempt_charge(
        self,
        detector: TemplateDetector,
        frame,
        action_executor: WindowActionExecutor,
        hwnd: int,
    ) -> None:
        frame_height, frame_width = frame.shape[:2]
        located_center, score = detector.locate_template_center(frame, "charge_button", search_padding=0.7)
        if located_center is not None:
            point = (located_center[0] / frame_width, located_center[1] / frame_height)
            self._push_event(AppEvent(kind=EventKind.LOG, message=f"已定位聚能按钮。score={score:.3f}"))
        else:
            point = self.config.actions.charge_button_point
            self._push_event(AppEvent(kind=EventKind.LOG, message=f"聚能按钮定位失败，回退到默认点击点。score={score:.3f}"))

        screen_x, screen_y = action_executor.click_client_point(hwnd, point)
        now_text = _timestamp()
        self._set_snapshot(last_action_at=now_text, charge_selected=True)
        self._push_event(
            AppEvent(
                kind=EventKind.LOG,
                message=f"已点击聚能按钮，屏幕坐标=({screen_x}, {screen_y})。",
            )
        )

    def _is_abnormal_battle(self, detector: TemplateDetector, frame, scores: dict[str, float]):
        return detector.assess_abnormal_battle(frame, scores)

    def _run(self) -> None:
        assert self._window_info is not None
        detector = TemplateDetector(self.config)
        tracker = StateTracker(self.config)
        capture = WindowCapture(self.config)
        action_executor = WindowActionExecutor(
            focus_delay_ms=self.config.actions.focus_delay_ms,
            post_click_delay_ms=self.config.actions.post_click_delay_ms,
            restore_cursor=self.config.actions.restore_cursor,
        )
        last_repeat_at = 0.0
        last_auto_exit_at = 0.0
        confirm_grace_until = 0.0
        post_exit_recovery_until = 0.0
        pending_confirm_until = 0.0
        pending_confirm_click_at = 0.0
        pending_confirm_clicked = False
        charge_selected = False
        abnormal_battle_active: bool | None = None
        abnormal_decision_deadline = 0.0
        abnormal_hit_count = 0
        abnormal_recovery_logged = False
        last_charge_at = 0.0
        scan_count = 0
        minimized_warned = False

        self._set_snapshot(
            window_title=self._window_info.display_name,
            window_size=f"{self._window_info.width}x{self._window_info.height}",
            state=GameState.IDLE,
            suggested_state=GameState.UNKNOWN,
            auto_exit_enabled=self._auto_exit_enabled,
            charge_enabled=self._charge_enabled,
            charge_selected=None,
            abnormal_enabled=self._abnormal_enabled,
            abnormal_battle_active=None,
            abnormal_recovered=False,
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
        if self._charge_enabled:
            self._push_event(AppEvent(kind=EventKind.LOG, message="聚能功能已开启：战斗中会持续尝试点击左下角聚能，直到战斗结束。"))
        if self._abnormal_enabled:
            self._push_event(AppEvent(kind=EventKind.LOG, message="异常怪实验已开启：异常怪持续聚能，普通战斗自动退出。"))

        if not is_supported_16_9(self._window_info.width, self._window_info.height):
            self._push_event(
                AppEvent(
                    kind=EventKind.ERROR,
                    message=(
                        "当前窗口不是支持的 16:9 比例，识别与点击准确率无法保证。"
                    ),
                )
            )

        try:
            while not self._stop_event.is_set():
                started_at = time.monotonic()
                try:
                    if is_window_minimized(self._window_info.hwnd):
                        self._set_snapshot(
                            suggested_state=GameState.UNKNOWN,
                            last_scan_at=_timestamp(),
                            last_error="窗口已最小化，当前版本不支持最小化识别；请恢复窗口。",
                        )
                        if not minimized_warned:
                            minimized_warned = True
                            self._push_event(
                                AppEvent(
                                    kind=EventKind.LOG,
                                    message="检测到目标窗口已最小化，已暂停识别和自动退出。",
                                )
                            )
                            self._notify("窗口已最小化", "当前版本不支持最小化识别，请恢复游戏窗口。")
                        self._stop_event.wait(timeout=self.config.monitor.scan_interval_sec)
                        continue

                    if minimized_warned:
                        minimized_warned = False
                        self._set_snapshot(last_error="")
                        self._push_event(AppEvent(kind=EventKind.LOG, message="目标窗口已恢复可见，继续监控。"))

                    frame = capture.capture(self._window_info.hwnd)
                    assessment = detector.classify_frame(frame)
                    confirm_visible = detector.confirm_exit_visible(assessment.scores)
                    confirm_point: tuple[float, float] | None = None
                    frame_height, frame_width = frame.shape[:2]

                    if confirm_visible:
                        dialog_region, dialog_score = detector.locate_template_region(frame, "confirm_exit_dialog", search_padding=0.15)
                        if dialog_region is not None:
                            confirm_pixel = (
                                dialog_region.x + int(round(dialog_region.width * CONFIRM_YES_WITHIN_DIALOG[0])),
                                dialog_region.y + int(round(dialog_region.height * CONFIRM_YES_WITHIN_DIALOG[1])),
                            )
                            confirm_point = (confirm_pixel[0] / frame_width, confirm_pixel[1] / frame_height)
                            self._push_event(
                                AppEvent(
                                    kind=EventKind.LOG,
                                    message=f"已定位确认弹窗。score={dialog_score:.3f}",
                                )
                            )
                            pending_confirm_until = 0.0
                            pending_confirm_clicked = False
                        else:
                            located_center, confirm_score = detector.locate_template_center(frame, "confirm_yes_button")
                            if located_center is not None:
                                confirm_point = (located_center[0] / frame_width, located_center[1] / frame_height)
                                self._push_event(
                                    AppEvent(
                                        kind=EventKind.LOG,
                                        message=f"已定位确认按钮。score={confirm_score:.3f}",
                                    )
                                )
                                pending_confirm_until = 0.0
                                pending_confirm_clicked = False
                            else:
                                self._push_event(
                                    AppEvent(
                                        kind=EventKind.LOG,
                                        message=(
                                            "确认弹窗/按钮定位失败，回退到默认点击点。"
                                            f" dialog_score={dialog_score:.3f}, button_score={confirm_score:.3f}"
                                        ),
                                    )
                                )
                    suggested_state = assessment.suggested_state
                    if (
                        started_at <= post_exit_recovery_until
                        and not confirm_visible
                        and assessment.world_hits >= 1
                        and assessment.battle_hits == 0
                    ):
                        suggested_state = GameState.WORLD

                    stable_state, tracker_event = tracker.advance(suggested_state, started_at)
                    scan_count += 1
                    self._set_snapshot(
                        state=stable_state,
                        suggested_state=suggested_state,
                        scan_count=scan_count,
                        last_scan_at=_timestamp(),
                        scores=assessment.scores,
                        last_error="",
                    )

                    if stable_state == GameState.WORLD:
                        post_exit_recovery_until = 0.0
                        pending_confirm_until = 0.0
                        pending_confirm_clicked = False
                        charge_selected = False
                        abnormal_battle_active = None
                        abnormal_decision_deadline = 0.0
                        abnormal_hit_count = 0
                        abnormal_recovery_logged = False
                        self._set_snapshot(charge_selected=None, abnormal_battle_active=None, abnormal_recovered=False)


                    if tracker_event == "battle_started":
                        self._push_event(AppEvent(kind=EventKind.LOG, message="检测到进入战斗。"))
                        if self._abnormal_enabled:
                            abnormal_decision_deadline = started_at + self.config.monitor.abnormal_decision_timeout_sec
                            abnormal_assessment = self._is_abnormal_battle(detector, frame, assessment.scores)
                            abnormal_hit_count = 1 if abnormal_assessment.is_abnormal else 0
                            abnormal_battle_active = resolve_abnormal_battle_state(
                                None,
                                is_abnormal=abnormal_assessment.is_abnormal,
                                now=started_at,
                                decision_deadline=abnormal_decision_deadline,
                                abnormal_hit_count=abnormal_hit_count,
                                required_abnormal_hits=self.config.monitor.abnormal_confirm_frames,
                            )
                            self._set_snapshot(
                                abnormal_battle_active=abnormal_battle_active,
                                abnormal_recovered=False,
                            )
                            if abnormal_battle_active is True:
                                self._push_event(
                                    AppEvent(
                                        kind=EventKind.LOG,
                                        message=(
                                            "异常怪判定命中，进入持续聚能流程。"
                                            f" capture_red={abnormal_assessment.capture_red_ratio:.3f},"
                                            f" avatar_purple={abnormal_assessment.avatar_purple_ratio:.3f},"
                                            f" hits={abnormal_hit_count}/{self.config.monitor.abnormal_confirm_frames}"
                                        ),
                                    )
                                )
                                last_charge_at = started_at
                                try:
                                    self._attempt_charge(detector, frame, action_executor, self._window_info.hwnd)
                                    charge_selected = True
                                    self._notify("进入异常怪战斗", "已识别为异常怪，开始持续点击聚能直到战斗结束。")
                                except Exception as exc:
                                    charge_selected = False
                                    self._set_snapshot(charge_selected=False)
                                    self._push_event(AppEvent(kind=EventKind.ERROR, message=f"聚能点击失败：{exc}"))
                                    self._notify("进入异常怪战斗", "已识别为异常怪，但聚能点击失败，请及时处理。")
                            else:
                                self._push_event(
                                    AppEvent(
                                        kind=EventKind.LOG,
                                        message=(
                                            "异常怪判定待确认，先短暂复核后再决定是否自动退出。"
                                            f" capture_red={abnormal_assessment.capture_red_ratio:.3f},"
                                            f" avatar_purple={abnormal_assessment.avatar_purple_ratio:.3f},"
                                            f" recovery_prompt={abnormal_assessment.recovery_prompt_visible},"
                                            f" hits={abnormal_hit_count}/{self.config.monitor.abnormal_confirm_frames}"
                                        ),
                                    )
                                )
                        elif self._charge_enabled:
                            last_charge_at = started_at
                            try:
                                self._attempt_charge(detector, frame, action_executor, self._window_info.hwnd)
                                charge_selected = True
                                self._notify("进入战斗", "检测到进入战斗，已开始持续点击聚能，等待战斗结束。")
                            except Exception as exc:
                                charge_selected = False
                                self._set_snapshot(charge_selected=False)
                                self._push_event(AppEvent(kind=EventKind.ERROR, message=f"聚能点击失败：{exc}"))
                                self._notify("进入战斗", "检测到进入战斗，聚能点击失败，请及时处理。")
                        elif self._auto_exit_enabled:
                            last_auto_exit_at = started_at
                            try:
                                self._attempt_auto_exit(
                                    action_executor,
                                    self._window_info.hwnd,
                                    confirm_visible=confirm_visible,
                                    override_point=confirm_point if confirm_visible else None,
                                )
                                if not confirm_visible:
                                    pending_confirm_until = started_at + self.config.actions.confirm_fallback_window_sec
                                    pending_confirm_click_at = started_at + self.config.actions.confirm_fallback_delay_sec
                                    pending_confirm_clicked = False
                                if confirm_visible:
                                    confirm_grace_until = started_at + self.config.actions.post_confirm_grace_sec
                                    post_exit_recovery_until = confirm_grace_until
                                    last_auto_exit_at = confirm_grace_until
                                self._notify("进入战斗", "检测到进入战斗，已尝试自动退出。")
                            except Exception as exc:
                                self._push_event(AppEvent(kind=EventKind.ERROR, message=f"自动退出失败：{exc}"))
                                self._notify("进入战斗", "检测到进入战斗，请及时处理。")
                        else:
                            self._notify("进入战斗", "检测到进入战斗，请及时处理。")
                        last_repeat_at = started_at
                    elif tracker_event == "battle_ended":
                        confirm_grace_until = 0.0
                        post_exit_recovery_until = 0.0
                        pending_confirm_until = 0.0
                        pending_confirm_clicked = False
                        charge_selected = False
                        abnormal_battle_active = None
                        abnormal_hit_count = 0
                        abnormal_recovery_logged = False
                        self._set_snapshot(charge_selected=None, abnormal_battle_active=None, abnormal_recovered=False)
                        last_auto_exit_at = started_at
                        self._push_event(AppEvent(kind=EventKind.LOG, message="检测到战斗结束，已回到大世界。"))
                        self._notify("战斗结束", "战斗已结束，已回到挂机界面。")
                    elif tracker_event == "battle_pending":
                        self._push_event(AppEvent(kind=EventKind.LOG, message="检测到大世界 UI 消失，进入战斗转场判定。"))
                    elif tracker_event == "world_ready":
                        self._push_event(AppEvent(kind=EventKind.LOG, message="当前处于挂机/大世界状态。"))

                    if stable_state == GameState.BATTLE:
                        if self._abnormal_enabled and abnormal_battle_active is None and tracker_event != "battle_started":
                            abnormal_assessment = detector.assess_abnormal_battle(frame, assessment.scores)
                            if abnormal_assessment.is_abnormal:
                                abnormal_hit_count += 1
                            next_abnormal_state = resolve_abnormal_battle_state(
                                abnormal_battle_active,
                                is_abnormal=abnormal_assessment.is_abnormal,
                                now=started_at,
                                decision_deadline=abnormal_decision_deadline,
                                abnormal_hit_count=abnormal_hit_count,
                                required_abnormal_hits=self.config.monitor.abnormal_confirm_frames,
                            )
                            if next_abnormal_state is True:
                                abnormal_battle_active = True
                                self._set_snapshot(abnormal_battle_active=True, abnormal_recovered=False)
                                self._push_event(
                                    AppEvent(
                                        kind=EventKind.LOG,
                                        message=(
                                            "异常怪复核命中，进入持续聚能流程。"
                                            f" capture_red={abnormal_assessment.capture_red_ratio:.3f},"
                                            f" avatar_purple={abnormal_assessment.avatar_purple_ratio:.3f},"
                                            f" hits={abnormal_hit_count}/{self.config.monitor.abnormal_confirm_frames}"
                                        ),
                                    )
                                )
                                last_charge_at = started_at
                                try:
                                    self._attempt_charge(detector, frame, action_executor, self._window_info.hwnd)
                                    charge_selected = True
                                    self._notify("进入异常怪战斗", "已复核为异常怪，开始持续点击聚能直到战斗结束。")
                                except Exception as exc:
                                    charge_selected = False
                                    self._set_snapshot(charge_selected=False)
                                    self._push_event(AppEvent(kind=EventKind.ERROR, message=f"聚能点击失败：{exc}"))
                                    self._notify("进入异常怪战斗", "已复核为异常怪，但聚能点击失败，请及时处理。")
                            elif next_abnormal_state is False:
                                abnormal_battle_active = False
                                self._set_snapshot(abnormal_battle_active=False, abnormal_recovered=False)
                                self._push_event(
                                    AppEvent(
                                        kind=EventKind.LOG,
                                        message=(
                                            "异常怪复核未命中，按普通战斗自动退出。"
                                            f" capture_red={abnormal_assessment.capture_red_ratio:.3f},"
                                            f" avatar_purple={abnormal_assessment.avatar_purple_ratio:.3f},"
                                            f" recovery_prompt={abnormal_assessment.recovery_prompt_visible},"
                                            f" hits={abnormal_hit_count}/{self.config.monitor.abnormal_confirm_frames}"
                                        ),
                                    )
                                )
                                last_auto_exit_at = started_at
                                try:
                                    self._attempt_auto_exit(
                                        action_executor,
                                        self._window_info.hwnd,
                                        confirm_visible=confirm_visible,
                                        override_point=confirm_point if confirm_visible else None,
                                    )
                                    if not confirm_visible:
                                        pending_confirm_until = started_at + self.config.actions.confirm_fallback_window_sec
                                        pending_confirm_click_at = started_at + self.config.actions.confirm_fallback_delay_sec
                                        pending_confirm_clicked = False
                                    if confirm_visible:
                                        confirm_grace_until = started_at + self.config.actions.post_confirm_grace_sec
                                        post_exit_recovery_until = confirm_grace_until
                                        last_auto_exit_at = confirm_grace_until
                                    self._notify("进入普通战斗", "异常怪实验在短暂复核后判定为普通战斗，已尝试自动退出。")
                                except Exception as exc:
                                    self._push_event(AppEvent(kind=EventKind.ERROR, message=f"自动退出失败：{exc}"))
                                    self._notify("进入普通战斗", "异常怪实验在短暂复核后判定为普通战斗，请及时处理。")

                        should_charge = self._charge_enabled or (
                            self._abnormal_enabled and abnormal_battle_active is True
                        )
                        should_auto_exit = self._auto_exit_enabled or (
                            self._abnormal_enabled and abnormal_battle_active is False
                        )
                        abnormal_decision_pending = self._abnormal_enabled and abnormal_battle_active is None

                        if self._abnormal_enabled and abnormal_battle_active is True and not abnormal_recovery_logged:
                            abnormal_assessment = detector.assess_abnormal_battle(frame, assessment.scores)
                            if abnormal_assessment.is_recovered:
                                abnormal_recovery_logged = True
                                self._set_snapshot(abnormal_recovered=True)
                                self._push_event(
                                    AppEvent(
                                        kind=EventKind.LOG,
                                        message=(
                                            "检测到异常怪保护解除/捕捉恢复，继续聚能等待战斗结束。"
                                            f" capture_red={abnormal_assessment.capture_red_ratio:.3f},"
                                            f" avatar_purple={abnormal_assessment.avatar_purple_ratio:.3f},"
                                            f" recovery_prompt={abnormal_assessment.recovery_prompt_visible}"
                                        ),
                                    )
                                )

                        if (
                            should_charge
                            and started_at - last_charge_at >= self.config.actions.charge_retry_sec
                        ):
                            last_charge_at = started_at
                            try:
                                self._attempt_charge(detector, frame, action_executor, self._window_info.hwnd)
                                charge_selected = True
                            except Exception as exc:
                                if not charge_selected:
                                    self._set_snapshot(charge_selected=False)
                                self._push_event(AppEvent(kind=EventKind.ERROR, message=f"聚能点击失败：{exc}"))

                        if (
                            should_auto_exit
                            and confirm_visible
                            and started_at >= post_exit_recovery_until
                            and started_at >= confirm_grace_until
                        ):
                            try:
                                self._attempt_auto_exit(
                                    action_executor,
                                    self._window_info.hwnd,
                                    confirm_visible=True,
                                    override_point=confirm_point,
                                )
                                pending_confirm_clicked = True
                                pending_confirm_until = 0.0
                                confirm_grace_until = started_at + self.config.actions.post_confirm_grace_sec
                                post_exit_recovery_until = confirm_grace_until
                                last_auto_exit_at = confirm_grace_until
                            except Exception as exc:
                                pending_confirm_clicked = True
                                self._push_event(AppEvent(kind=EventKind.ERROR, message=f"确认退出点击失败：{exc}"))

                        if (
                            should_auto_exit
                            and not confirm_visible
                            and not pending_confirm_clicked
                            and started_at <= pending_confirm_until
                            and started_at >= pending_confirm_click_at
                        ):
                            try:
                                self._attempt_auto_exit(
                                    action_executor,
                                    self._window_info.hwnd,
                                    confirm_visible=True,
                                    override_point=self.config.actions.confirm_button_point,
                                )
                                pending_confirm_clicked = True
                                confirm_grace_until = started_at + self.config.actions.post_confirm_grace_sec
                                post_exit_recovery_until = confirm_grace_until
                                pending_confirm_until = 0.0
                                last_auto_exit_at = confirm_grace_until
                                self._push_event(
                                    AppEvent(
                                        kind=EventKind.LOG,
                                        message="未识别到确认弹窗，已执行一次兜底确认点击。",
                                    )
                                )
                            except Exception as exc:
                                pending_confirm_clicked = True
                                self._push_event(AppEvent(kind=EventKind.ERROR, message=f"兜底确认点击失败：{exc}"))

                        if (
                            should_auto_exit
                            and started_at >= post_exit_recovery_until
                            and started_at >= confirm_grace_until
                            and started_at - last_auto_exit_at >= self.config.actions.auto_exit_retry_sec
                        ):
                            last_auto_exit_at = started_at
                            try:
                                self._attempt_auto_exit(
                                    action_executor,
                                    self._window_info.hwnd,
                                    confirm_visible=confirm_visible,
                                    override_point=confirm_point if confirm_visible else None,
                                )
                                if not confirm_visible:
                                    pending_confirm_until = started_at + self.config.actions.confirm_fallback_window_sec
                                    pending_confirm_click_at = started_at + self.config.actions.confirm_fallback_delay_sec
                                    pending_confirm_clicked = False
                                if confirm_visible:
                                    confirm_grace_until = started_at + self.config.actions.post_confirm_grace_sec
                                    post_exit_recovery_until = confirm_grace_until
                                    pending_confirm_until = 0.0
                                    last_auto_exit_at = confirm_grace_until
                            except Exception as exc:
                                self._push_event(AppEvent(kind=EventKind.ERROR, message=f"自动退出失败：{exc}"))
                        if started_at - last_repeat_at >= self.config.monitor.repeat_notify_sec:
                            if should_charge:
                                if charge_selected:
                                    self._notify("仍在战斗中", "当前仍在战斗中，程序会继续点击聚能。")
                                else:
                                    self._notify("仍在战斗中", "当前仍在战斗中，正在等待聚能按钮可用。")
                            elif abnormal_decision_pending:
                                self._notify("仍在战斗中", "当前仍在战斗中，程序正在短暂复核是否为异常怪。")
                            elif should_auto_exit:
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

