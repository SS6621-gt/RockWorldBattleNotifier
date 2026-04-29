from __future__ import annotations

import json
from pathlib import Path

from .models import ActionSettings, AppConfig, DetectorSettings, MonitorSettings, RelativeRegion, TemplateSpec, WindowSettings
from .paths import get_app_paths


APP_PATHS = get_app_paths()
PROJECT_ROOT = APP_PATHS.bundle_root
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "default_config.json"


def load_config(config_path: Path | None = None) -> AppConfig:
    path = config_path or DEFAULT_CONFIG_PATH
    data = json.loads(path.read_text(encoding="utf-8"))

    templates: dict[str, TemplateSpec] = {}
    for name, raw in data["templates"].items():
        region = RelativeRegion(*raw["region"])
        templates[name] = TemplateSpec(
            name=name,
            group=raw["group"],
            source=PROJECT_ROOT / raw["source"],
            relative_region=region,
            threshold=float(raw["threshold"]),
        )

    return AppConfig(
        root_dir=APP_PATHS.writable_root,
        window=WindowSettings(
            required_width=int(data["window"]["required_width"]),
            required_height=int(data["window"]["required_height"]),
        ),
        monitor=MonitorSettings(
            scan_interval_sec=float(data["monitor"]["scan_interval_sec"]),
            repeat_notify_sec=float(data["monitor"]["repeat_notify_sec"]),
            battle_confirm_frames=int(data["monitor"]["battle_confirm_frames"]),
            world_confirm_frames=int(data["monitor"]["world_confirm_frames"]),
            pending_timeout_sec=float(data["monitor"]["pending_timeout_sec"]),
            abnormal_decision_timeout_sec=float(data["monitor"].get("abnormal_decision_timeout_sec", 2.5)),
            abnormal_confirm_frames=int(data["monitor"].get("abnormal_confirm_frames", 3)),
            video_detection_enabled=bool(data["monitor"].get("video_detection_enabled", False)),
            video_frame_count=max(1, int(data["monitor"].get("video_frame_count", 1))),
            video_frame_interval_sec=max(0.0, float(data["monitor"].get("video_frame_interval_sec", 0.0))),
            video_battle_min_votes=max(1, int(data["monitor"].get("video_battle_min_votes", 1))),
            video_world_min_votes=max(1, int(data["monitor"].get("video_world_min_votes", 1))),
            fast_scan_interval_sec=max(0.05, float(data["monitor"].get("fast_scan_interval_sec", 0.10))),
            fast_video_frame_interval_sec=max(0.0, float(data["monitor"].get("fast_video_frame_interval_sec", 0.02))),
        ),
        actions=ActionSettings(
            auto_exit_retry_sec=float(data["actions"]["auto_exit_retry_sec"]),
            post_confirm_grace_sec=float(data["actions"]["post_confirm_grace_sec"]),
            confirm_fallback_delay_sec=float(data["actions"].get("confirm_fallback_delay_sec", 0.45)),
            confirm_fallback_window_sec=float(data["actions"].get("confirm_fallback_window_sec", 1.5)),
            charge_retry_sec=float(data["actions"].get("charge_retry_sec", 1.0)),
            focus_delay_ms=int(data["actions"]["focus_delay_ms"]),
            post_click_delay_ms=int(data["actions"]["post_click_delay_ms"]),
            restore_cursor=bool(data["actions"]["restore_cursor"]),
            exit_button_point=tuple(float(value) for value in data["actions"]["exit_button_point"]),
            confirm_button_point=tuple(float(value) for value in data["actions"]["confirm_button_point"]),
            charge_button_point=tuple(float(value) for value in data["actions"].get("charge_button_point", (0.0525, 0.8877777778))),
        ),
        detector=DetectorSettings(
            min_world_hits=int(data["detector"]["min_world_hits"]),
            min_battle_hits=int(data["detector"]["min_battle_hits"]),
            world_minimap_bright_ratio_threshold=float(data["detector"].get("world_minimap_bright_ratio_threshold", 0.12)),
            world_minimap_edge_ratio_threshold=float(data["detector"].get("world_minimap_edge_ratio_threshold", 0.08)),
            abnormal_red_ratio_threshold=float(data["detector"].get("abnormal_red_ratio_threshold", 0.06)),
            abnormal_avatar_purple_ratio_threshold=float(data["detector"].get("abnormal_avatar_purple_ratio_threshold", 0.18)),
        ),
        templates=templates,
    )
