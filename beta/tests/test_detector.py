from pathlib import Path

import cv2
import numpy as np
import pytest

from battle_notifier.config import load_config
from battle_notifier.detection import TemplateDetector
from battle_notifier.models import GameState
from battle_notifier.resolution import scale_relative_region


SAMPLES = Path(__file__).resolve().parent.parent / "samples"
FEATURE_SAMPLES = Path(__file__).resolve().parent.parent / "特征文件"


def read_image(path: Path):
    data = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def test_world_samples_classify_as_world() -> None:
    detector = TemplateDetector(load_config())
    for name in ("world_1.png", "world_2.png", "world_3.png"):
        frame = cv2.imread(str(SAMPLES / name))
        result = detector.classify_frame(frame)
        assert result.suggested_state == GameState.WORLD
        assert result.world_minimap_visible


def test_fast_detection_config_is_faster_than_default_scan() -> None:
    config = load_config()
    assert config.monitor.fast_scan_interval_sec < config.monitor.scan_interval_sec
    assert config.monitor.fast_video_frame_interval_sec < config.monitor.video_frame_interval_sec


def test_world_minimap_is_visible_on_hang_samples() -> None:
    detector = TemplateDetector(load_config())
    for name in (
        "挂机移动中1.png",
        "挂机移动中2.png",
        "挂机移动中3.png",
    ):
        frame = read_image(FEATURE_SAMPLES / name)
        visible, score = detector.world_minimap_visible(frame)
        assert visible, (name, score)


def test_handhold_samples_are_detected() -> None:
    detector = TemplateDetector(load_config())
    for path in (
        SAMPLES / "handhold_1600.png",
        SAMPLES / "handhold_1080.png",
        SAMPLES / "handhold_feature_1600.png",
        FEATURE_SAMPLES / "牵手.png",
        FEATURE_SAMPLES / "牵手1080p.png",
    ):
        frame = read_image(path)
        result = detector.classify_frame(frame)
        assert result.handhold_visible, (path.name, result.handhold_score)


def test_handhold_is_not_detected_on_non_handhold_samples() -> None:
    detector = TemplateDetector(load_config())
    for name in (
        "world_1.png",
        "world_2.png",
        "world_3.png",
        "battle_1.png",
        "battle_pending_1.png",
        "normal_1600.png",
        "abnormal_1600.png",
        "confirm_exit_1.png",
    ):
        frame = cv2.imread(str(SAMPLES / name))
        result = detector.classify_frame(frame)
        assert not result.handhold_visible, (name, result.handhold_score)


def test_world_minimap_is_not_visible_on_battle_samples() -> None:
    detector = TemplateDetector(load_config())
    for name in (
        "battle_1.png",
        "battle_pending_1.png",
        "battle_pending_2.png",
        "battle_pending_3.png",
        "normal_1600.png",
        "abnormal_1600.png",
        "charge_1600.png",
        "confirm_exit_1.png",
    ):
        frame = cv2.imread(str(SAMPLES / name))
        visible, score = detector.world_minimap_visible(frame)
        assert not visible, (name, score)


def test_visible_world_minimap_is_strong_world_anchor() -> None:
    detector = TemplateDetector(load_config())
    result = detector.classify_scores(
        {},
        extra_world_hits=1,
        strong_world_visible=True,
        world_minimap_visible=True,
        world_minimap_score=1.0,
    )
    assert result.suggested_state == GameState.WORLD


def test_battle_pending_samples_classify_as_pending() -> None:
    detector = TemplateDetector(load_config())
    for name in ("battle_pending_1.png", "battle_pending_2.png", "battle_pending_3.png"):
        frame = cv2.imread(str(SAMPLES / name))
        result = detector.classify_frame(frame)
        assert result.suggested_state == GameState.BATTLE_PENDING


def test_battle_samples_classify_as_battle() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "battle_1.png"))
    result = detector.classify_frame(frame)
    assert result.suggested_state == GameState.BATTLE


def test_video_frame_fusion_can_catch_battle_in_short_burst() -> None:
    detector = TemplateDetector(load_config())
    frames = [
        cv2.imread(str(SAMPLES / "world_1.png")),
        cv2.imread(str(SAMPLES / "battle_pending_1.png")),
        cv2.imread(str(SAMPLES / "battle_1.png")),
    ]
    result = detector.classify_frames(frames)
    assert result.suggested_state == GameState.BATTLE
    assert result.scores["video_battle_votes"] == 1.0


def test_video_frame_fusion_keeps_world_with_world_majority() -> None:
    detector = TemplateDetector(load_config())
    frames = [
        cv2.imread(str(SAMPLES / "world_1.png")),
        cv2.imread(str(SAMPLES / "world_2.png")),
        cv2.imread(str(SAMPLES / "battle_pending_1.png")),
    ]
    result = detector.classify_frames(frames)
    assert result.suggested_state == GameState.WORLD
    assert result.scores["video_world_votes"] == 2.0


def test_confirm_exit_samples_still_classify_as_battle() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "confirm_exit_1.png"))
    result = detector.classify_frame(frame)
    assert result.suggested_state == GameState.BATTLE
    assert detector.confirm_exit_visible(result.scores)


def test_confirm_exit_visibility_can_fall_back_to_yes_button_match() -> None:
    detector = TemplateDetector(load_config())
    scores = {
        "confirm_exit_dialog": 0.40,
        "confirm_yes_button": 0.56,
    }
    assert detector.confirm_exit_visible(scores)


def test_confirm_exit_visibility_requires_dialog_or_yes_button() -> None:
    detector = TemplateDetector(load_config())
    scores = {
        "confirm_exit_dialog": 0.40,
        "confirm_yes_button": 0.30,
    }
    assert not detector.confirm_exit_visible(scores)


@pytest.mark.parametrize("size", [(1280, 720), (1600, 900), (1920, 1080)])
def test_confirm_yes_button_can_be_located_at_common_16_9_resolutions(size: tuple[int, int]) -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "confirm_exit_1.png"))
    scaled = cv2.resize(frame, size, interpolation=cv2.INTER_LINEAR)
    center, score = detector.locate_template_center(scaled, "confirm_yes_button")
    assert center is not None, score


@pytest.mark.parametrize("size", [(1280, 720), (1600, 900), (1920, 1080)])
def test_confirm_dialog_can_be_located_at_common_16_9_resolutions(size: tuple[int, int]) -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "confirm_exit_1.png"))
    scaled = cv2.resize(frame, size, interpolation=cv2.INTER_LINEAR)
    region, score = detector.locate_template_region(scaled, "confirm_exit_dialog", search_padding=0.15)
    assert region is not None, score


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_world_samples_scale_to_common_16_9_resolutions(size: tuple[int, int]) -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "world_1.png"))
    scaled = cv2.resize(frame, size, interpolation=cv2.INTER_LINEAR)
    result = detector.classify_frame(scaled)
    assert result.suggested_state == GameState.WORLD


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_battle_samples_scale_to_common_16_9_resolutions(size: tuple[int, int]) -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "battle_1.png"))
    scaled = cv2.resize(frame, size, interpolation=cv2.INTER_LINEAR)
    result = detector.classify_frame(scaled)
    assert result.suggested_state == GameState.BATTLE


def test_exit_button_can_be_located_on_1600_battle_sample() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "battle_1.png"))
    center, score = detector.locate_template_center(frame, "battle_exit_button", search_padding=0.5)
    assert center is not None, score


def test_exit_button_can_be_located_on_1080p_battle_sample() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "confirm_exit_1080p.png"))
    center, score = detector.locate_template_center(frame, "battle_exit_button", search_padding=0.5)
    assert center is not None, score


def test_charge_button_can_be_located_on_1600_sample() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "charge_1600.png"))
    center, score = detector.locate_template_center(frame, "charge_button", search_padding=0.7)
    assert center is not None, score


def test_charge_button_can_be_located_on_1080_sample() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "charge_1080.png"))
    center, score = detector.locate_template_center(frame, "charge_button", search_padding=0.7)
    assert center is not None, score


def test_charge_button_not_detected_on_world_sample() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "world_1.png"))
    scores = detector.score_frame(frame)
    assert not detector.template_matches("charge_button", scores)


def test_abnormal_sample_classifies_as_battle() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "abnormal_1600.png"))
    result = detector.classify_frame(frame)
    assert result.suggested_state == GameState.BATTLE


def test_abnormal_capture_locked_uses_red_slash_ratio() -> None:
    config = load_config()
    detector = TemplateDetector(config)
    abnormal_frame = cv2.imread(str(SAMPLES / "abnormal_1600.png"))
    normal_frame = cv2.imread(str(SAMPLES / "charge_1600.png"))
    defeated_frame = cv2.imread(str(SAMPLES / "abnormal_defeated_1600.png"))

    assert detector.red_pixel_ratio(abnormal_frame, "abnormal_capture_locked") >= config.detector.abnormal_red_ratio_threshold
    assert detector.red_pixel_ratio(normal_frame, "abnormal_capture_locked") < config.detector.abnormal_red_ratio_threshold
    assert detector.red_pixel_ratio(defeated_frame, "abnormal_capture_locked") < config.detector.abnormal_red_ratio_threshold


def test_abnormal_battle_requires_capture_lock_and_purple_avatar() -> None:
    detector = TemplateDetector(load_config())
    abnormal_frame = cv2.imread(str(SAMPLES / "abnormal_1600.png"))
    normal_frame = cv2.imread(str(SAMPLES / "charge_1600.png"))
    defeated_frame = cv2.imread(str(SAMPLES / "abnormal_defeated_1600.png"))

    abnormal = detector.assess_abnormal_battle(abnormal_frame)
    normal = detector.assess_abnormal_battle(normal_frame)
    defeated = detector.assess_abnormal_battle(defeated_frame)

    assert abnormal.capture_locked
    assert abnormal.avatar_abnormal
    assert abnormal.is_abnormal
    assert not normal.is_abnormal
    assert not defeated.capture_locked
    assert not defeated.is_abnormal


def test_abnormal_video_fusion_does_not_mix_split_frame_features() -> None:
    config = load_config()
    detector = TemplateDetector(config)
    base_frame = cv2.imread(str(SAMPLES / "charge_1600.png"))
    red_only_frame = base_frame.copy()
    purple_only_frame = base_frame.copy()

    frame_height, frame_width = base_frame.shape[:2]
    red_region = scale_relative_region(
        config.templates["abnormal_capture_locked"].relative_region,
        frame_width,
        frame_height,
    )
    purple_region = scale_relative_region(
        config.templates["abnormal_enemy_avatar"].relative_region,
        frame_width,
        frame_height,
    )
    red_only_frame[red_region.y : red_region.bottom, red_region.x : red_region.right] = (0, 0, 255)
    purple_only_frame[purple_region.y : purple_region.bottom, purple_region.x : purple_region.right] = (255, 0, 255)

    assessment = detector.assess_abnormal_battle_frames([red_only_frame, purple_only_frame])

    assert not assessment.is_abnormal


def test_abnormal_feature_samples_still_detect_as_abnormal() -> None:
    detector = TemplateDetector(load_config())
    for name in (
        "异常怪.png",
        "异常怪识别成普通怪2.png",
        "异常怪识别成普通怪3.png",
        "异常怪识别错成普通怪.png",
    ):
        frame = read_image(FEATURE_SAMPLES / name)
        assert detector.assess_abnormal_battle(frame).is_abnormal, name


def test_normal_feature_samples_do_not_detect_as_abnormal() -> None:
    detector = TemplateDetector(load_config())
    for name in (
        "普通怪识别成异常怪.png",
        "普通怪识别成异常怪2.png",
        "普通怪识别成异常怪3.png",
        "普通怪识别成异常怪4.png",
        "普通识别成异常怪5.png",
    ):
        frame = read_image(FEATURE_SAMPLES / name)
        assert not detector.assess_abnormal_battle(frame).is_abnormal, name


def test_abnormal_defeated_phase_detects_recovery_prompt() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "abnormal_defeated_1600.png"))
    assessment = detector.assess_abnormal_battle(frame)

    assert assessment.recovery_prompt_visible
    assert assessment.is_recovered


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_abnormal_capture_locked_scales_to_common_16_9_resolutions(size: tuple[int, int]) -> None:
    config = load_config()
    detector = TemplateDetector(config)
    frame = cv2.imread(str(SAMPLES / "abnormal_1600.png"))
    scaled = cv2.resize(frame, size, interpolation=cv2.INTER_LINEAR)
    assert detector.red_pixel_ratio(scaled, "abnormal_capture_locked") >= config.detector.abnormal_red_ratio_threshold
