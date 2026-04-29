from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .models import AppConfig, FrameAssessment, GameState, Region, TemplateSpec
from .resolution import BASE_HEIGHT, BASE_WIDTH, scale_relative_region


@dataclass(frozen=True)
class LoadedTemplate:
    spec: TemplateSpec
    raw_image: np.ndarray
    image: np.ndarray


@dataclass(frozen=True)
class AbnormalBattleAssessment:
    capture_locked: bool
    avatar_abnormal: bool
    recovery_prompt_visible: bool
    capture_red_ratio: float
    avatar_purple_ratio: float

    @property
    def is_abnormal(self) -> bool:
        return self.capture_locked and self.avatar_abnormal

    @property
    def is_recovered(self) -> bool:
        return self.recovery_prompt_visible or (not self.capture_locked and not self.avatar_abnormal)


class TemplateDetector:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.templates: dict[str, LoadedTemplate] = {}
        for name, spec in config.templates.items():
            raw_image, processed_image = self._load_template(spec)
            self.templates[name] = LoadedTemplate(
                spec=spec,
                raw_image=raw_image,
                image=processed_image,
            )
        self.template_groups: dict[str, list[str]] = {}
        for name, spec in config.templates.items():
            self.template_groups.setdefault(spec.group, []).append(name)

    def _load_template(self, spec: TemplateSpec) -> tuple[np.ndarray, np.ndarray]:
        source = cv2.imread(str(spec.source))
        if source is None:
            raise FileNotFoundError(f"无法读取模板图：{spec.source}")
        roi = self._crop(source, scale_relative_region(spec.relative_region, BASE_WIDTH, BASE_HEIGHT))
        return roi, self._preprocess(roi)

    def _crop(self, image: np.ndarray, region: Region) -> np.ndarray:
        return image[region.y : region.bottom, region.x : region.right]

    def _preprocess(self, image: np.ndarray) -> np.ndarray:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        blur = cv2.GaussianBlur(gray, (3, 3), 0)
        return cv2.Canny(blur, 60, 180)

    def score_frame(self, frame: np.ndarray) -> dict[str, float]:
        scores: dict[str, float] = {}
        frame_height, frame_width = frame.shape[:2]
        for name, template in self.templates.items():
            region = scale_relative_region(template.spec.relative_region, frame_width, frame_height)
            roi = self._crop(frame, region)
            if roi.shape[:2] != template.image.shape[:2]:
                roi = cv2.resize(roi, (template.image.shape[1], template.image.shape[0]), interpolation=cv2.INTER_LINEAR)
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

    def confirm_exit_visible(self, scores: dict[str, float]) -> bool:
        return (
            self.template_matches("confirm_exit_dialog", scores)
            or self.template_matches("confirm_yes_button", scores)
        )

    def red_pixel_ratio(self, frame: np.ndarray, template_name: str) -> float:
        if template_name not in self.config.templates:
            return 0.0
        frame_height, frame_width = frame.shape[:2]
        region = scale_relative_region(self.config.templates[template_name].relative_region, frame_width, frame_height)
        roi = self._crop(frame, region)
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        red_mask = (
            ((hsv[:, :, 0] < 10) | (hsv[:, :, 0] > 170))
            & (hsv[:, :, 1] > 80)
            & (hsv[:, :, 2] > 80)
        )
        return float(red_mask.mean())

    def purple_pixel_ratio(self, frame: np.ndarray, template_name: str) -> float:
        if template_name not in self.config.templates:
            return 0.0
        frame_height, frame_width = frame.shape[:2]
        region = scale_relative_region(self.config.templates[template_name].relative_region, frame_width, frame_height)
        roi = self._crop(frame, region)
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        purple_mask = (
            (hsv[:, :, 0] >= 135)
            & (hsv[:, :, 0] <= 170)
            & (hsv[:, :, 1] > 70)
            & (hsv[:, :, 2] > 70)
        )
        return float(purple_mask.mean())

    def assess_abnormal_battle(self, frame: np.ndarray, scores: dict[str, float] | None = None) -> AbnormalBattleAssessment:
        current_scores = scores if scores is not None else self.score_frame(frame)
        capture_red_ratio = self.red_pixel_ratio(frame, "abnormal_capture_locked")
        avatar_purple_ratio = self.purple_pixel_ratio(frame, "abnormal_enemy_avatar")
        return AbnormalBattleAssessment(
            capture_locked=capture_red_ratio >= self.config.detector.abnormal_red_ratio_threshold,
            avatar_abnormal=avatar_purple_ratio >= self.config.detector.abnormal_avatar_purple_ratio_threshold,
            recovery_prompt_visible=self.template_matches("abnormal_recovery_prompt", current_scores),
            capture_red_ratio=capture_red_ratio,
            avatar_purple_ratio=avatar_purple_ratio,
        )

    def locate_template_center(
        self,
        frame: np.ndarray,
        template_name: str,
        search_padding: float = 0.3,
    ) -> tuple[tuple[int, int] | None, float]:
        region, score = self.locate_template_region(frame, template_name, search_padding=search_padding)
        if region is None:
            return None, score
        center_x = region.x + region.width // 2
        center_y = region.y + region.height // 2
        return (center_x, center_y), score

    def locate_template_region(
        self,
        frame: np.ndarray,
        template_name: str,
        search_padding: float = 0.3,
    ) -> tuple[Region | None, float]:
        if template_name not in self.templates:
            return None, -1.0

        loaded = self.templates[template_name]
        frame_height, frame_width = frame.shape[:2]
        target_region = scale_relative_region(loaded.spec.relative_region, frame_width, frame_height)

        expand_x = int(round(target_region.width * search_padding))
        expand_y = int(round(target_region.height * search_padding))
        search_region = Region(
            x=max(0, target_region.x - expand_x),
            y=max(0, target_region.y - expand_y),
            width=min(frame_width, target_region.right + expand_x) - max(0, target_region.x - expand_x),
            height=min(frame_height, target_region.bottom + expand_y) - max(0, target_region.y - expand_y),
        )

        search_roi = self._crop(frame, search_region)
        resized_raw = cv2.resize(
            loaded.raw_image,
            (target_region.width, target_region.height),
            interpolation=cv2.INTER_LINEAR,
        )
        resized_template = self._preprocess(resized_raw)
        processed_search = self._preprocess(search_roi)

        if (
            processed_search.shape[0] < resized_template.shape[0]
            or processed_search.shape[1] < resized_template.shape[1]
        ):
            return None, -1.0

        match = cv2.matchTemplate(processed_search, resized_template, cv2.TM_CCOEFF_NORMED)
        _, max_score, _, max_loc = cv2.minMaxLoc(match)
        if max_score < loaded.spec.threshold:
            return None, float(max_score)

        found_region = Region(
            x=search_region.x + max_loc[0],
            y=search_region.y + max_loc[1],
            width=target_region.width,
            height=target_region.height,
        )
        return found_region, float(max_score)

    def classify_scores(self, scores: dict[str, float]) -> FrameAssessment:
        world_hits = self.count_group_hits(scores, "world")
        battle_hits = self.count_group_hits(scores, "battle")
        confirm_hits = self.count_group_hits(scores, "confirm")

        if world_hits >= self.config.detector.min_world_hits and battle_hits < 2 and confirm_hits == 0:
            suggested = GameState.WORLD
        elif battle_hits >= self.config.detector.min_battle_hits:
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
