from pathlib import Path

import cv2
import pytest

from battle_notifier.config import load_config
from battle_notifier.detection import TemplateDetector
from battle_notifier.models import GameState


SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def test_world_samples_classify_as_world() -> None:
    detector = TemplateDetector(load_config())
    for name in ("world_1.png", "world_2.png", "world_3.png"):
        frame = cv2.imread(str(SAMPLES / name))
        result = detector.classify_frame(frame)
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


def test_confirm_exit_samples_still_classify_as_battle() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "confirm_exit_1.png"))
    result = detector.classify_frame(frame)
    assert result.suggested_state == GameState.BATTLE
    assert detector.template_matches("confirm_exit_dialog", result.scores)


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


def test_handhold_icon_detects_on_1600_sample() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "handhold_1600.png"))
    scores = detector.score_frame(frame)
    assert detector.template_matches("handhold_icon", scores)


def test_handhold_icon_detects_on_1080_sample() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "handhold_1080.png"))
    scores = detector.score_frame(frame)
    assert detector.template_matches("handhold_icon", scores)


def test_handhold_icon_not_detected_on_normal_1600_sample() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "world_1.png"))
    scores = detector.score_frame(frame)
    assert not detector.template_matches("handhold_icon", scores)


def test_handhold_icon_ignores_shortcut_key_text() -> None:
    detector = TemplateDetector(load_config())
    frame = cv2.imread(str(SAMPLES / "handhold_1600.png"))
    frame[858:889, 1345:1398] = 0
    scores = detector.score_frame(frame)
    assert detector.template_matches("handhold_icon", scores)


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
