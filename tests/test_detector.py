from pathlib import Path

import cv2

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
