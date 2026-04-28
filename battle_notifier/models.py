from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path


class GameState(StrEnum):
    IDLE = "IDLE"
    WORLD = "WORLD"
    BATTLE_PENDING = "BATTLE_PENDING"
    BATTLE = "BATTLE"
    UNKNOWN = "UNKNOWN"


class EventKind(StrEnum):
    LOG = "log"
    STATE = "state"
    NOTIFY = "notify"
    ERROR = "error"


@dataclass(frozen=True)
class Region:
    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.height


@dataclass(frozen=True)
class RelativeRegion:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class TemplateSpec:
    name: str
    group: str
    source: Path
    relative_region: RelativeRegion
    threshold: float


@dataclass(frozen=True)
class MonitorSettings:
    scan_interval_sec: float
    repeat_notify_sec: float
    battle_confirm_frames: int
    world_confirm_frames: int
    pending_timeout_sec: float


@dataclass(frozen=True)
class WindowSettings:
    required_width: int
    required_height: int


@dataclass(frozen=True)
class CaptureSettings:
    mode: str


@dataclass(frozen=True)
class DetectorSettings:
    min_world_hits: int
    min_battle_hits: int
    abnormal_red_ratio_threshold: float
    abnormal_avatar_purple_ratio_threshold: float


@dataclass(frozen=True)
class ActionSettings:
    auto_exit_retry_sec: float
    post_confirm_grace_sec: float
    charge_retry_sec: float
    focus_delay_ms: int
    post_click_delay_ms: int
    restore_cursor: bool
    exit_button_point: tuple[float, float]
    confirm_button_point: tuple[float, float]
    charge_button_point: tuple[float, float]


@dataclass(frozen=True)
class AppConfig:
    root_dir: Path
    window: WindowSettings
    capture: CaptureSettings
    monitor: MonitorSettings
    actions: ActionSettings
    detector: DetectorSettings
    templates: dict[str, TemplateSpec]


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    process_name: str
    client_rect: tuple[int, int, int, int]

    @property
    def width(self) -> int:
        return self.client_rect[2] - self.client_rect[0]

    @property
    def height(self) -> int:
        return self.client_rect[3] - self.client_rect[1]

    @property
    def display_name(self) -> str:
        return f"{self.title} [{self.process_name}] ({self.width}x{self.height})"


@dataclass
class FrameAssessment:
    suggested_state: GameState
    scores: dict[str, float]
    world_hits: int
    battle_hits: int
    confirm_hits: int


@dataclass
class MonitorSnapshot:
    window_title: str = ""
    window_size: str = ""
    state: GameState = GameState.IDLE
    suggested_state: GameState = GameState.UNKNOWN
    auto_exit_enabled: bool = False
    charge_enabled: bool = False
    charge_selected: bool | None = None
    abnormal_enabled: bool = False
    abnormal_battle_active: bool | None = None
    abnormal_recovered: bool = False
    handhold_detection_enabled: bool = False
    handhold_active: bool | None = None
    scan_count: int = 0
    last_scan_at: str = "-"
    last_notification_at: str = "-"
    last_action_at: str = "-"
    scores: dict[str, float] = field(default_factory=dict)
    last_error: str = ""


@dataclass
class AppEvent:
    kind: EventKind
    message: str
    title: str = ""
    state: GameState | None = None
    scores: dict[str, float] = field(default_factory=dict)
