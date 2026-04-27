from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .models import AppConfig, FrameAssessment, GameState, Region, TemplateSpec


@dataclass(frozen=True)
class LoadedTemplate:
    spec: TemplateSpec
    image: np.ndarray


class TemplateDetector:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.templates = {
            name: LoadedTemplate(spec=spec, image=self._load_template(spec))
            for name, spec in config.templates.items()
        }
        self.template_groups: dict[str, list[str]] = {}
        for name, spec in config.templates.items():
            self.template_groups.setdefault(spec.group, []).append(name)

    def _load_template(self, spec: TemplateSpec) -> np.ndarray:
        source = cv2.imread(str(spec.source))
        if source is None:
            raise FileNotFoundError(f"无法读取模板图：{spec.source}")
        roi = self._crop(source, spec.region)
        return self._preprocess(roi)

    def _crop(self, image: np.ndarray, region: Region) -> np.ndarray:
        return image[region.y : region.bottom, region.x : region.right]

    def _preprocess(self, image: np.ndarray) -> np.ndarray:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        blur = cv2.GaussianBlur(gray, (3, 3), 0)
        return cv2.Canny(blur, 60, 180)

    def score_frame(self, frame: np.ndarray) -> dict[str, float]:
        scores: dict[str, float] = {}
        for name, template in self.templates.items():
            roi = self._crop(frame, template.spec.region)
            if roi.shape[:2] != template.image.shape[:2]:
                scores[name] = -1.0
                continue
            processed = self._preprocess(roi)
            score = cv2.matchTemplate(processed, template.image, cv2.TM_CCOEFF_NORMED)[0][0]
            scores[name] = float(score)
        return scores

    def count_group_hits(self, scores: dict[str, float], group: str) -> int:
        return sum(
            1
            for name in self.template_groups.get(group, [])
            if scores.get(name, -1.0) >= self.config.templates[name].threshold
        )

    def template_matches(self, name: str, scores: dict[str, float]) -> bool:
        if name not in self.config.templates:
            return False
        return scores.get(name, -1.0) >= self.config.templates[name].threshold

    def classify_scores(self, scores: dict[str, float]) -> FrameAssessment:
        world_hits = self.count_group_hits(scores, "world")
        battle_hits = self.count_group_hits(scores, "battle")
        confirm_hits = self.count_group_hits(scores, "confirm")

        if battle_hits >= self.config.detector.min_battle_hits:
            suggested = GameState.BATTLE
        elif world_hits >= self.config.detector.min_world_hits:
            suggested = GameState.WORLD
        elif world_hits == 0:
            suggested = GameState.BATTLE_PENDING
        else:
            suggested = GameState.UNKNOWN

        return FrameAssessment(
            suggested_state=suggested,
            scores=scores,
            world_hits=world_hits,
            battle_hits=battle_hits,
            confirm_hits=confirm_hits,
        )

    def classify_frame(self, frame: np.ndarray) -> FrameAssessment:
        return self.classify_scores(self.score_frame(frame))
